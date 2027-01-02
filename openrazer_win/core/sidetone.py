"""Keeps the BlackShark V2 HyperSpeed's microphone capture stream open.

On firmware v1.6.11.0 the headset outputs sidetone only while its USB
microphone capture stream is active: toggling the HID sidetone registers
alone stays silent.  Upstream OpenRazer's pull request #3047 found the same
and keeps a quiet capture stream open (`parec`) while sidetone is on.  On
Windows the equivalent is a silent waveIn recording from the headset's own
capture device, through winmm and the standard library's ctypes, so nothing
is recorded or saved and no dependency is added.

The microphone is found by the headset's USB ids in the device interface
behind it, which a waveIn driver tells with DRV_QUERYDEVICEINTERFACE (mmddk.h;
Microsoft Learn, "Obtaining a Device Interface Name").  Its name is the second
choice: waveIn cuts names to 31 characters, and "Headset Microphone (Razer
BlackShark ..." loses the part that says which headset it is.

The stream is skipped on emulated devices and when the headset has no capture
device (the microphone disabled in Windows Sound settings, say): sidetone then
behaves as it did before, and the log says so.  Windows shows its microphone
indicator for as long as the stream is open.
"""
from __future__ import annotations

import ctypes
import logging
import sys
import threading
import time
from typing import Optional

from ..protocol.report import VENDOR_ID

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
DRV_QUERYDEVICEINTERFACE = 0x080C
DRV_QUERYDEVICEINTERFACESIZE = 0x080D

#: The longest name waveIn gives: 32 characters with the closing zero.
_NAME_MAX = 31
#: How a BlackShark's microphone is called inside the brackets of its name, and
#: how much of that has to be left for a name cut short to be taken for it.
_HEADSET_NAME = 'razer blackshark'
_HEADSET_NAME_MIN = len('razer bl')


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
    lib.waveInMessage.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t,
                                  ctypes.c_size_t]
    lib.waveInMessage.restype = ctypes.c_uint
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


def _interface(winmm, index: int) -> str:
    """The device interface behind a capture device, or '' if it does not say:
    ``\\\\?\\usb#vid_1532&pid_0577&mi_01#...`` for a USB microphone."""
    size = ctypes.c_ulong()
    if winmm.waveInMessage(index, DRV_QUERYDEVICEINTERFACESIZE,
                           ctypes.addressof(size), 0) != MMSYSERR_NOERROR or not size.value:
        return ''
    path = ctypes.create_unicode_buffer(size.value // ctypes.sizeof(ctypes.c_wchar) + 1)
    if winmm.waveInMessage(index, DRV_QUERYDEVICEINTERFACE,
                           ctypes.addressof(path), size.value) != MMSYSERR_NOERROR:
        return ''
    return path.value


def capture_devices(winmm) -> list:
    """Every waveIn capture device as ``{'id', 'name', 'interface'}``."""
    found = []
    for index in range(winmm.waveInGetNumDevs()):
        caps = WAVEINCAPSW()
        if winmm.waveInGetDevCapsW(index, ctypes.byref(caps), ctypes.sizeof(caps)) == 0:
            found.append({'id': index, 'name': caps.szPname,
                          'interface': _interface(winmm, index)})
    return found


def _named_blackshark(name: str) -> bool:
    """Whether `name` is a BlackShark's microphone, even with its end cut off."""
    name = name.lower()
    if 'blackshark' in name:
        return True
    inside = name.partition('(')[2]
    return (len(name) == _NAME_MAX and len(inside) >= _HEADSET_NAME_MIN
            and _HEADSET_NAME.startswith(inside))


def headset_microphone(devices: list, product_id: Optional[int] = None) -> Optional[dict]:
    """The one of `devices` that is the headset's own microphone."""
    if product_id is not None:
        ids = 'vid_{0:04x}&pid_{1:04x}'.format(VENDOR_ID, product_id)
        for device in devices:
            if ids in str(device.get('interface') or '').lower():
                return device
    return next((d for d in devices if _named_blackshark(str(d.get('name') or ''))), None)


class SidetoneCapture:
    """A quiet, looping waveIn capture from the headset's microphone."""

    def __init__(self, finder=None, product_id: Optional[int] = None):
        self._finder = finder or capture_devices
        self._product_id = product_id
        #: What the log was last told: the daemon tries again every few seconds.
        self._said: Optional[str] = None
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
            device = headset_microphone(devices, self._product_id)
            if device is None:
                self._say("sidetone may stay silent: the headset's microphone is not among the "
                          'recording devices of Windows ({0})'.format(
                              ', '.join(repr(d.get('name')) for d in devices) or 'there are none'))
                return False
            if not self._open(winmm, device['id']):
                self._say('sidetone may stay silent: Windows would not open the microphone '
                          '{0!r}'.format(device.get('name')))
                return False
            self._say('keeping the microphone {0!r} open for sidetone; nothing is '
                      'recorded'.format(device.get('name')))
            self._winmm = winmm
            self._running = True
            self._stop.clear()
            self._thread = threading.Thread(target=self._service,
                                            name='openrazer-sidetone', daemon=True)
            self._thread.start()
        time.sleep(START_SETTLE_SECONDS)
        return True

    def _say(self, text: str) -> None:
        if text != self._said:
            self._said = text
            logger.info('%s', text)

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
