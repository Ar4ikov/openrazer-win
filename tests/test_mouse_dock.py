"""Mouse Dock Pro: slot one and the shared feature report (openrazer/openrazer#2817)."""
import pytest

from openrazer_win.core import transport
from openrazer_win.core.device import DeviceError
from openrazer_win.core.manager import DeviceManager
from openrazer_win.daemon.server import DaemonService
from openrazer_win.hid.fake import FakeHidBackend, FakeRazerDevice
from openrazer_win.protocol.mouse_dock import paired_slots
from openrazer_win.protocol.report import RazerReport, RazerReportError, Status


class FakeDock(FakeRazerDevice):
    """Only the dock enumerates. Its radio has a separate serial and mouse state."""

    def __init__(self):
        super().__init__(0x00A4, interface=0, serial='DOCK')
        self.mouse = FakeRazerDevice(0x00AB, serial='MOUSE')
        self.slots = bytes.fromhex('02 01 00 ab 00 ff ff')
        self.busy_reads = 0

    def _respond(self, request):
        if (request.command_class, request.command_id) == (0x00, 0xBF):
            assert (request.transaction_id, request.data_size) == (0x3F, 0x1F)
            assert not any(request.arguments)
            reply = super()._respond(request)
            reply.set_arguments(0, self.slots)
            return reply
        if request.transaction_id == 0x1F:
            assert self.slots[1] == 1
            return self.mouse._respond(request)
        return super()._respond(request)

    def handle_get_feature(self, length, report_id=0):
        if self.busy_reads:
            self.busy_reads -= 1
            reply = RazerReport.unpack(self.sent_reports[-1].pack())
            reply.status = Status.BUSY  # the echoed arguments are not the answer
            return b'\x00' + reply.pack()
        return super().handle_get_feature(length, report_id)


@pytest.fixture
def dock(monkeypatch):
    monkeypatch.setattr(transport.DockedMouseTransport, 'wait', 0)
    monkeypatch.setattr(transport, 'RETRY_DELAY', 0)
    monkeypatch.setattr(transport, 'MIN_WAIT', 0)
    return FakeDock()


def test_slots_keep_their_positions_and_ignore_partial_records():
    # Captured on a real Mouse Dock Pro with the Basilisk asleep.
    assert paired_slots(bytes.fromhex('02 00 00 ab 00 ff ff')) == [(False, 0x00AB), (False, None)]
    assert paired_slots(bytes.fromhex('04 00 00 00 01 12 34 02 00 ab 01 00')) == [
        (False, None), (True, 0x1234), (False, 0x00AB)]
    assert paired_slots(b'') == []
    assert paired_slots(bytes.fromhex('00 01 00 ab')) == []


def test_mouse_follows_the_link_and_the_dock(dock, persistence):
    backend = FakeHidBackend([dock])
    with DeviceManager(backend, persistence, bluetooth=False) as manager:
        receiver = manager.by_pid(0x00A4)
        mouse = manager.by_pid(0x00AB)
        assert receiver.serial == 'DOCK'
        assert mouse.serial == 'MOUSE'
        assert mouse.name == 'Razer Basilisk V3 Pro (Wireless) (Docked)'
        assert manager.scan() == [receiver, mouse]
        dock.slots = bytes.fromhex('02 00 00 ab 01 00 ab')
        assert manager.scan() == [receiver]  # never promote slot two
        with pytest.raises(DeviceError, match='disconnected'):
            mouse.get_dpi()
        assert receiver.firmware_version
        dock.slots = bytes.fromhex('02 01 00 ab 00 ff ff')
        assert len(manager.scan()) == 2
        assert manager.by_pid(0x00AB).serial == 'MOUSE'
        backend.remove(dock)
        assert manager.scan() == []
        backend.add(dock)
        assert [d.serial for d in manager.scan()] == ['DOCK', 'MOUSE']


@pytest.mark.parametrize('slot', ['01 ff ff', '01 00 00', '01 00 a4', '01 fe ed', '01 02 90'])
def test_only_a_known_mouse_in_slot_one_is_routed(dock, persistence, slot):
    dock.slots = bytes.fromhex('02 ' + slot + ' 01 00 ab')
    with DeviceManager(FakeHidBackend([dock]), persistence, bluetooth=False) as manager:
        assert [d.pid for d in manager.devices] == [0x00A4]


def test_direct_mouse_takes_precedence_and_query_failure_is_local(dock, persistence):
    backend = FakeHidBackend([dock, FakeRazerDevice(0x022B)])
    with DeviceManager(backend, persistence, bluetooth=False) as manager:
        direct = backend.add(FakeRazerDevice(0x00AB, serial='USB'))
        assert sorted(d.pid for d in manager.scan()) == [0x00A4, 0x00AB, 0x022B]
        assert manager.by_pid(0x00AB).serial == 'USB'
        backend.remove(direct)
        dock.force_status = Status.NOT_SUPPORTED
        assert [d.pid for d in manager.scan()] == [0x00A4, 0x022B]


def test_daemon_uses_mouse_recipes_over_the_dock(dock, persistence):
    dock.mouse.state.battery = 0.8
    dock.mouse.state.charging = True
    service = DaemonService(FakeHidBackend([dock]), persistence, enable_effects=False,
                            chroma_port=0, openrgb_port=0)
    with service.manager:
        assert [d['serial'] for d in service.rpc_list_devices()] == ['DOCK', 'MOUSE']
        caps = service.rpc_capabilities('MOUSE')
        assert caps['battery'] and caps['dpi'] and 'static' in caps['zones']['backlight']['effects']
        dock.sent_reports.clear()
        assert service.rpc_call('MOUSE', 'get_battery_level') == 80.0
        assert service.rpc_call('MOUSE', 'is_charging') is True
        service.rpc_call('MOUSE', 'set_dpi', [1600, 1200])
        assert service.rpc_call('MOUSE', 'get_dpi') == (1600, 1200)
        service.rpc_call('MOUSE', 'set_static', [10, 20, 30])
        assert all(r.transaction_id == 0x1F for r in dock.sent_reports)
        led = dock.sent_reports[-1]
        assert (led.command_class, led.command_id, led.payload) == (
            0x0F, 0x02, bytes.fromhex('01 00 01 00 00 01 0a 14 1e'))


def test_busy_polls_the_same_report_and_never_returns_echoes(dock, persistence):
    with DeviceManager(FakeHidBackend([dock]), persistence, bluetooth=False) as manager:
        mouse = manager.by_pid(0x00AB)
        dock.mouse.state.dpi = (900, 1200)
        dock.busy_reads = 2
        dock.sent_reports.clear()
        assert mouse.get_dpi() == (900, 1200)
        assert len(dock.sent_reports) == 1
        for read in (mouse.get_dpi, mouse.get_battery_level):
            dock.busy_reads = transport.MAX_ATTEMPTS
            with pytest.raises(DeviceError, match='busy'):
                read()
            assert dock.busy_reads == 0
        # A recipe that asks for no result must still wait for completion.
        dock.busy_reads = transport.MAX_ATTEMPTS
        with pytest.raises(RazerReportError, match='busy'):
            mouse.transport.send_payload(RazerReport(0x07, 0x80, 2), want_response=False)
        assert dock.sent_reports[-1].transaction_id == 0x1F
