"""Mouse Dock Pro wireless slots (openrazer/openrazer#2817)."""
from .report import RazerReport

PRODUCT_ID = 0x00A4


def wireless_connections() -> RazerReport:
    """Ask the dock itself, not the mouse, for its cached radio state."""
    request = RazerReport(0x00, 0xBF, 0x1F)
    request.transaction_id = 0x3F
    return request


def paired_slots(payload: bytes) -> list:
    """Return (available, PID) for each complete slot, in wire order.

    A sleeping mouse keeps its PID.  Keep empty slots too: dropping one
    would make the next mouse appear to be on the first slot's route.
    """
    if not payload:
        return []
    count = min(payload[0], (len(payload) - 1) // 3)
    slots = []
    for index in range(count):
        start = 1 + 3 * index
        available, high, low = payload[start:start + 3]
        pid = (high << 8) | low
        slots.append((available == 1, None if pid in (0, 0xFFFF) else pid))
    return slots
