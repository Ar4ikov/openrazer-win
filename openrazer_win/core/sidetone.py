"""Keeps the BlackShark V2 HyperSpeed's microphone capture stream open.

On firmware v1.6.11.0 the headset outputs sidetone only while its USB
microphone capture stream is active: toggling the HID sidetone registers
alone stays silent.  Upstream OpenRazer's pull request #3047 found the same
and keeps a quiet capture stream open (`parec`) while sidetone is on.  On
Windows the equivalent is a silent waveIn recording from the headset's own
capture device, through winmm and the standard library's ctypes, so nothing
is recorded or saved and no dependency is added.

The stream is skipped on emulated devices and when no capture device with
"blackshark" in its name is present (the microphone disabled in Windows
Sound settings, say): sidetone then behaves as it did before.
"""
from __future__ import annotations

import ctypes
import logging
import sys
import threading
import time

logger = logging.getLogger(__name__)

#: How long the stream is given to start before sidetone is switched on;
#: enabling it before the stream runs can leave the headset on static.
START_SETTLE_SECONDS = 0.08

#: Buffers kept queued on the capture stream.
_BUFFERS = 4
#: Seconds of audio in each buffer.
_BUFFER_SECONDS = 0.1
#: Formats tried in order until the device takes one.
_FORMATS = ((48000, 1), (48000, 2), (44100, 1), (44100, 2), (16000, 1))

WAVE_FORMAT_PCM = 1
CALLBACK_NULL = 0x00000000
WHDR_DONE = 0x00000001
MMSYSERR_NOERROR = 0


class WAVEFORMATEX(ctypes.Structure):
    _fields_ = [
        ('wFormatTag', ctypes.c_ushort),
        ('nChannels', ctypes.c_ushort),
        ('nSamplesPerSec', ctypes.c_uint),
        ('nAvgBytesPerSec', ctypes.c_uint),
        ('nBlockAlign', ctypes.c_ushort),
        ('wBitsPerSample', ctypes.c_ushort),
        ('cbSize', ctypes.c_ushort),
    ]


class WAVEINCAPSW(ctypes.Structure):
    _fields_ = [
        ('wMid', ctypes.c_ushort),
        ('wPid', ctypes.c_ushort),
        ('vDriverVersion', ctypes.c_uint),
        ('szPname', ctypes.c_wchar * 32),
        ('dwFormats', ctypes.c_uint),
        ('wChannels', ctypes.c_ushort),
        ('wReserved1', ctypes.c_ushort),
    ]


class WAVEHDR(ctypes.Structure):
    _fields_ = [
        ('lpData', ctypes.c_void_p),
        ('dwBufferLength', ctypes.c_uint),
        ('dwBytesRecorded', ctypes.c_uint),
        ('dwUser', ctypes.c_size_t),
        ('dwFlags', ctypes.c_uint),
        ('dwLoops', ctypes.c_uint),
        ('lpNext', ctypes.c_void_p),
        ('reserved', ctypes.c_size_t),
    ]


_WINMM = None
_WINMM_TRIED = False


def _load_winmm():
    if sys.platform != 'win32':
        return None
    try:
        lib = ctypes.WinDLL('winmm')
    except OSError:
        return None
    lib.waveInGetNumDevs.restype = ctypes.c_uint
    lib.waveInGetDevCapsW.argtypes = [ctypes.c_size_t, ctypes.POINTER(WAVEINCAPSW),
                                      ctypes.c_uint]
    lib.waveInGetDevCapsW.restype = ctypes.c_uint
    lib.waveInOpen.argtypes = [ctypes.POINTER(ctypes.c_void_p), ctypes.c_uint,
                               ctypes.POINTER(WAVEFORMATEX), ctypes.c_void_p,
                               ctypes.c_void_p, ctypes.c_uint]
    lib.waveInOpen.restype = ctypes.c_uint
    lib.waveInPrepareHeader.argtypes = [ctypes.c_void_p, ctypes.POINTER(WAVEHDR),
                                        ctypes.c_uint]
    lib.waveInPrepareHeader.restype = ctypes.c_uint
    lib.waveInUnprepareHeader.argtypes = [ctypes.c_void_p, ctypes.POINTER(WAVEHDR),
                                          ctypes.c_uint]
    lib.waveInUnprepareHeader.restype = ctypes.c_uint
    lib.waveInAddBuffer.argtypes = [ctypes.c_void_p, ctypes.POINTER(WAVEHDR),
                                    ctypes.c_uint]
    lib.waveInAddBuffer.restype = ctypes.c_uint
    for name in ('waveInStart', 'waveInStop', 'waveInReset', 'waveInClose'):
        function = getattr(lib, name)
        function.argtypes = [ctypes.c_void_p]
        function.restype = ctypes.c_uint
    return lib


def _winmm():
    global _WINMM, _WINMM_TRIED
    if not _WINMM_TRIED:
        _WINMM_TRIED = True
        _WINMM = _load_winmm()
    return _WINMM


def capture_devices(winmm) -> list:
    """Every waveIn capture device as ``{'id', 'name'}``."""
    found = []
    for index in range(winmm.waveInGetNumDevs()):
        caps = WAVEINCAPSW()
        if winmm.waveInGetDevCapsW(index, ctypes.byref(caps), ctypes.sizeof(caps)) == 0:
            found.append({'id': index, 'name': caps.szPname})
    return found


class SidetoneCapture:
    """A quiet, looping waveIn capture from the headset's microphone."""

    def __init__(self, finder=None, device_name: str = 'blackshark'):
        self._finder = finder or capture_devices
        self._device_name = device_name.lower()
        self._lock = threading.RLock()
        self._winmm = None
        self._handle = None
        self._headers: list = []
        self._buffers: list = []
        self._thread = None
        self._stop = threading.Event()
        self._running = False

    @property
    def running(self) -> bool:
        return self._running

    def start(self) -> bool:
        """Start the stream if it is not running; True when it was started now."""
        with self._lock:
            if self._running:
                return False
            winmm = _winmm()
            if winmm is None:
                return False
            try:
                devices = self._finder(winmm)
            except Exception:  # noqa: BLE001 - audio is best effort
                logger.debug('could not list capture devices', exc_info=True)
                return False
            device = next((d for d in devices
                           if self._device_name in str(d.get('name', '')).lower()), None)
            if device is None or not self._open(winmm, device['id']):
                return False
            self._winmm = winmm
            self._running = True
            self._stop.clear()
            self._thread = threading.Thread(target=self._service,
                                            name='openrazer-sidetone', daemon=True)
            self._thread.start()
        time.sleep(START_SETTLE_SECONDS)
        return True

    def _open(self, winmm, device_id: int) -> bool:
        for rate, channels in _FORMATS:
            handle = ctypes.c_void_p()
            fmt = WAVEFORMATEX()
            fmt.wFormatTag = WAVE_FORMAT_PCM
            fmt.nChannels = channels
            fmt.nSamplesPerSec = rate
            fmt.wBitsPerSample = 16
            fmt.nBlockAlign = channels * 2
            fmt.nAvgBytesPerSec = rate * fmt.nBlockAlign
            fmt.cbSize = 0
            if winmm.waveInOpen(ctypes.byref(handle), device_id, ctypes.byref(fmt),
                                None, None, CALLBACK_NULL) != MMSYSERR_NOERROR:
                continue
            if self._queue_buffers(winmm, handle, rate, channels):
                if winmm.waveInStart(handle) == MMSYSERR_NOERROR:
                    self._handle = handle
                    return True
            self._close_handle(winmm, handle)
        return False

    def _queue_buffers(self, winmm, handle, rate: int, channels: int) -> bool:
        size = max(int(rate * _BUFFER_SECONDS), 160) * channels * 2
        headers, buffers = [], []
        for _ in range(_BUFFERS):
            buffer = (ctypes.c_char * size)()
            header = WAVEHDR()
            header.lpData = ctypes.cast(buffer, ctypes.c_void_p)
            header.dwBufferLength = size
            if (winmm.waveInPrepareHeader(handle, ctypes.byref(header), ctypes.sizeof(header))
                    != MMSYSERR_NOERROR):
                self._headers, self._buffers = headers, buffers
                return False
            headers.append(header)
            buffers.append(buffer)
            if (winmm.waveInAddBuffer(handle, ctypes.byref(header), ctypes.sizeof(header))
                    != MMSYSERR_NOERROR):
                self._headers, self._buffers = headers, buffers
                return False
        self._headers, self._buffers = headers, buffers
        return True

    def _service(self) -> None:
        winmm = self._winmm
        while not self._stop.wait(0.02):
            with self._lock:
                handle = self._handle
                headers = list(self._headers)
            if handle is None:
                return
            size = ctypes.sizeof(WAVEHDR)
            for header in headers:
                if header.dwFlags & WHDR_DONE:
                    winmm.waveInUnprepareHeader(handle, ctypes.byref(header), size)
                    header.dwFlags = 0
                    header.dwBytesRecorded = 0
                    if (winmm.waveInPrepareHeader(handle, ctypes.byref(header), size)
                            == MMSYSERR_NOERROR):
                        winmm.waveInAddBuffer(handle, ctypes.byref(header), size)

    def _close_handle(self, winmm, handle) -> None:
        size = ctypes.sizeof(WAVEHDR)
        winmm.waveInStop(handle)
        winmm.waveInReset(handle)
        for header in self._headers:
            winmm.waveInUnprepareHeader(handle, ctypes.byref(header), size)
        winmm.waveInClose(handle)
        self._headers = []
        self._buffers = []
        self._handle = None
        self._winmm = None

    def stop(self) -> None:
        with self._lock:
            if not self._running:
                return
            self._stop.set()
            thread = self._thread
            self._thread = None
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=1.0)
        with self._lock:
            if self._handle is not None and self._winmm is not None:
                self._close_handle(self._winmm, self._handle)
            self._running = False

    def close(self) -> None:
        self.stop()
