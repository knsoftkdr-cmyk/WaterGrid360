"""Which signal tells that a pump is running.

At the pump houses Mirrant's "Pump n Status" series stays at 0 even while the pump runs. The digital inputs D45-D48
follow pumps 1-4 instead: over 19 Nov - 19 Dec 2026 they match each pump's own run hours (correlation 0.83 to 0.95).
Pn_STATUS is therefore read from D(44+n) wherever the device has that input.
"""

from __future__ import annotations

import re

# Status stays at 0 while the pump runs, and there is no digital input to use instead: the state is unknown.
DEAD_STATUS = {"DEV-MA264FM_VM_N2"}


def signal_code(code: str) -> str | None:
    """P1_STATUS -> D45 ... P4_STATUS -> D48; None for any other tag."""
    m = re.fullmatch(r"P([1-4])_STATUS", code)
    return f"D{44 + int(m.group(1))}" if m else None


def apply_pump_signals(rows: list[dict]) -> list[dict]:
    """Give every Pn_STATUS row the reading of its digital input; a dead status becomes 'no signal'."""
    by_code = {(r["device_code"], r["tag_code"]): r for r in rows}
    for r in rows:
        want = signal_code(r["tag_code"])
        if not want:
            continue
        if digital := by_code.get((r["device_code"], want)):
            r.update(ts=digital["ts"], value=digital["value"], quality=digital["quality"], signal=want)
        elif r["device_code"] in DEAD_STATUS:
            r.update(ts=None, value=None, quality=None)
    return rows
