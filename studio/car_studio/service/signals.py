"""Signal catalog: turn one cycle's raw replies into named numeric values.

Raw replies are the payloads tools/renault_snapshot.payload() returns ('410C0C80'), keyed by
request ('010C'). OBD mode-01 PIDs are decoded here (J1979, except PID 0E, see below). The V42
manufacturer DIDs are decoded only through the DDT definition (service/ddt_decoder.py): their
scaling is the definition's, never guessed here, so without the database they stay raw.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class Signal:
    key: str
    label: str
    unit: str
    request: str            # request whose reply carries it ('ATRV' for the adapter voltage)
    decode: Callable[[bytes], float | None]
    digits: int = 0


def _a(d: bytes) -> float | None:
    return float(d[0]) if d else None


def _ab(d: bytes) -> float | None:
    return float(d[0] * 256 + d[1]) if len(d) >= 2 else None


def _pct(d: bytes) -> float | None:
    return d[0] * 100 / 255 if d else None


def _trim(d: bytes) -> float | None:
    return (d[0] - 128) * 100 / 128 if d else None


def _o2_v(d: bytes) -> float | None:
    return d[0] * 5 / 1000 if d else None        # PID 14/15 byte A: 5 mV per bit -> volts


OBD = [
    Signal("speed", "Speed", "km/h", "010D", _a),
    Signal("rpm", "Engine speed", "rpm", "010C", lambda d: v / 4 if (v := _ab(d)) is not None else None),
    Signal("load", "Engine load", "%", "0104", _pct),
    Signal("throttle", "Throttle", "%", "0111", _pct),
    Signal("map", "Manifold pressure", "kPa", "010B", _a),
    Signal("coolant", "Coolant", "°C", "0105", lambda d: d[0] - 40.0 if d else None),
    Signal("iat", "Intake air", "°C", "010F", lambda d: d[0] - 40.0 if d else None),
    Signal("stft", "Short-term trim", "%", "0106", _trim, 1),
    Signal("ltft", "Long-term trim", "%", "0107", _trim, 1),
    Signal("o2_up_v", "O2 upstream", "V", "0114", _o2_v, 3),
    Signal("o2_down_v", "O2 downstream", "V", "0115", _o2_v, 3),
    # V42 sends PID 0E with Renault's formula, not J1979's A/2-64 (data_dictionary.md, F8)
    Signal("advance", "Ignition advance", "°", "010E", lambda d: (d[0] - 63) / 2.666 if d else None, 1),
    Signal("fuel_status", "Fuel system", "", "0103", _a),
]
BATTERY = Signal("battery", "Battery", "V", "ATRV", lambda d: None, 1)
BY_KEY = {s.key: s for s in OBD + [BATTERY]}
BY_REQUEST = {s.request: s for s in OBD}

FUEL_STATUS = {1: "Open loop (cold)", 2: "Closed loop", 4: "Open loop (driving)",
               8: "Open loop (fault)", 16: "Closed loop (sensor fault)"}

_VOLTS = re.compile(r"(\d{1,2}(?:\.\d+)?)\s*V", re.I)


def battery_volts(reply: str | None) -> float | None:
    """ATRV reply ('12.6V') -> 12.6; None when absent or unreadable."""
    m = _VOLTS.search(reply or "")
    return float(m.group(1)) if m else None


def obd_data(request: str, payload: str | None) -> bytes | None:
    """Data bytes of a mode-01 reply ('410C0C80' for '010C' -> b'\\x0c\\x80'); None if not that PID."""
    if not payload or len(request) != 4 or not request.startswith("01"):
        return None
    head = "41" + request[2:]
    if not payload.upper().startswith(head):
        return None
    try:
        return bytes.fromhex(payload[4:])
    except ValueError:
        return None


def decode_obd(raw: dict[str, str]) -> dict[str, float]:
    """Every OBD signal present in a cycle's raw replies -> {key: value}."""
    out: dict[str, float] = {}
    for req, sig in BY_REQUEST.items():
        d = obd_data(req, raw.get(req))
        if d:
            v = sig.decode(d)
            if v is not None:
                out[sig.key] = v
    return out


def freeze_frame_to_mode01(request: str, payload: str | None) -> tuple[str, str] | None:
    """Mode-02 reply ('420C00' + data for request '020C00') -> ('010C', '410C' + data).

    The freeze frame uses the mode-01 layouts, so the same decoders apply."""
    if not payload or len(request) != 6 or not request.startswith("02"):
        return None
    pid = request[2:4]
    if not payload.upper().startswith("42" + pid):
        return None
    return "01" + pid, "41" + pid + payload[6:]


def o2_upstream_mv(values: dict[str, float]) -> float | None:
    """Upstream O2 in mV: the V42 DID when decoded (finer), else OBD PID 14."""
    if "222449" in values:
        return values["222449"]
    v = values.get("o2_up_v")
    return v * 1000 if v is not None else None


def o2_downstream_mv(values: dict[str, float]) -> float | None:
    if "22244A" in values:
        return values["22244A"]
    v = values.get("o2_down_v")
    return v * 1000 if v is not None else None


def fmt(value: float | None, digits: int = 0) -> str:
    if value is None:
        return "—"
    return f"{value:.{digits}f}"
