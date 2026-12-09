"""Standard OBD information: trouble-code text, readiness monitors, identification (mode 09) and
the mode-01 distance/warm-up counters. Pure functions over reply payloads."""
from __future__ import annotations

from dataclasses import dataclass

SYSTEMS = {"P": "Powertrain", "C": "Chassis", "B": "Body", "U": "Network"}

# SAE J2012 subgroups of generic powertrain codes (third character)
P_GROUPS = {
    "0": "Fuel and air metering, auxiliary emission controls",
    "1": "Fuel and air metering",
    "2": "Fuel and air metering (injector circuit)",
    "3": "Ignition system or misfire",
    "4": "Auxiliary emission controls",
    "5": "Vehicle speed, idle control and auxiliary inputs",
    "6": "Computer and auxiliary outputs",
    "7": "Transmission", "8": "Transmission", "9": "Transmission",
    "A": "Hybrid propulsion",
}

# Generic (SAE) descriptions; the manufacturer's own text can differ
DESCRIPTIONS = {
    "P0100": "Mass or volume air flow circuit malfunction",
    "P0105": "Manifold absolute pressure / barometric pressure circuit malfunction",
    "P0106": "Manifold absolute pressure / barometric pressure circuit range/performance",
    "P0107": "Manifold absolute pressure / barometric pressure circuit low input",
    "P0108": "Manifold absolute pressure / barometric pressure circuit high input",
    "P0110": "Intake air temperature circuit malfunction",
    "P0112": "Intake air temperature circuit low input",
    "P0113": "Intake air temperature circuit high input",
    "P0115": "Engine coolant temperature circuit malfunction",
    "P0117": "Engine coolant temperature circuit low input",
    "P0118": "Engine coolant temperature circuit high input",
    "P0120": "Throttle position sensor A circuit malfunction",
    "P0122": "Throttle position sensor A circuit low input",
    "P0123": "Throttle position sensor A circuit high input",
    "P0125": "Insufficient coolant temperature for closed loop fuel control",
    "P0128": "Coolant thermostat (coolant temperature below thermostat regulating temperature)",
    "P0130": "O2 sensor circuit malfunction (bank 1 sensor 1)",
    "P0131": "O2 sensor circuit low voltage (bank 1 sensor 1)",
    "P0132": "O2 sensor circuit high voltage (bank 1 sensor 1)",
    "P0133": "O2 sensor circuit slow response (bank 1 sensor 1)",
    "P0134": "O2 sensor circuit no activity detected (bank 1 sensor 1)",
    "P0135": "O2 sensor heater circuit malfunction (bank 1 sensor 1)",
    "P0136": "O2 sensor circuit malfunction (bank 1 sensor 2)",
    "P0137": "O2 sensor circuit low voltage (bank 1 sensor 2)",
    "P0138": "O2 sensor circuit high voltage (bank 1 sensor 2)",
    "P0140": "O2 sensor circuit no activity detected (bank 1 sensor 2)",
    "P0141": "O2 sensor heater circuit malfunction (bank 1 sensor 2)",
    "P0170": "Fuel trim malfunction (bank 1)",
    "P0171": "System too lean (bank 1)",
    "P0172": "System too rich (bank 1)",
    "P0201": "Injector circuit malfunction, cylinder 1",
    "P0202": "Injector circuit malfunction, cylinder 2",
    "P0203": "Injector circuit malfunction, cylinder 3",
    "P0204": "Injector circuit malfunction, cylinder 4",
    "P0217": "Engine coolant over temperature condition",
    "P0300": "Random/multiple cylinder misfire detected",
    "P0301": "Cylinder 1 misfire detected",
    "P0302": "Cylinder 2 misfire detected",
    "P0303": "Cylinder 3 misfire detected",
    "P0304": "Cylinder 4 misfire detected",
    "P0325": "Knock sensor 1 circuit malfunction",
    "P0335": "Crankshaft position sensor A circuit malfunction",
    "P0340": "Camshaft position sensor circuit malfunction",
    "P0420": "Catalyst system efficiency below threshold (bank 1)",
    "P0443": "Evaporative emission purge control valve circuit malfunction",
    "P0480": "Cooling fan 1 control circuit malfunction",
    "P0500": "Vehicle speed sensor malfunction",
    "P0505": "Idle control system malfunction",
    "P0506": "Idle control system RPM lower than expected",
    "P0507": "Idle control system RPM higher than expected",
    "P0530": "A/C refrigerant pressure sensor circuit malfunction",
    "P0560": "System voltage malfunction",
    "P0562": "System voltage low",
    "P0563": "System voltage high",
    "P0605": "Internal control module read-only memory (ROM) error",
    "P0645": "A/C clutch relay control circuit malfunction",
}


def describe(code: str) -> tuple[str, str]:
    """(description, group) for a code like 'P0130'."""
    code = code.upper()
    desc = DESCRIPTIONS.get(code, "")
    if code.startswith("P0") and len(code) == 5:
        group = P_GROUPS.get(code[2], "Powertrain")
    elif code.startswith("P"):
        group = "Powertrain, manufacturer specific" if code[1] in "13" else "Powertrain"
    else:
        group = SYSTEMS.get(code[:1], "")
    return desc or "No generic description (manufacturer specific)", group


def decode_codes(p: str | None) -> list[str]:
    """Mode 03 / 07 / 0A reply on CAN ('43 NN codes...') -> ['P0130', ...]."""
    if not p or len(p) < 4 or p[:2].upper() not in ("43", "47", "4A"):
        return []
    out = []
    for i in range(4, len(p) - 3, 4):
        v = int(p[i:i + 4], 16)
        if v:
            out.append("PCBU"[v >> 14] + f"{(v >> 12) & 3}{v & 0xFFF:03X}")
    return out


# ---- readiness (mode 01 PID 01) ----
CONTINUOUS = ["Misfire", "Fuel system", "Comprehensive components"]
SPARK = ["Catalyst", "Heated catalyst", "Evaporative system", "Secondary air", "A/C refrigerant",
         "O2 sensor", "O2 sensor heater", "EGR system"]
COMPRESSION = ["NMHC catalyst", "NOx/SCR aftertreatment", "", "Boost pressure", "",
               "Exhaust gas sensor", "PM filter", "EGR/VVT system"]


@dataclass(frozen=True)
class Monitor:
    name: str
    supported: bool
    complete: bool


@dataclass(frozen=True)
class Readiness:
    mil_on: bool
    dtc_count: int
    spark_ignition: bool
    monitors: tuple


def readiness(p: str | None) -> Readiness | None:
    """Mode 01 PID 01: MIL, number of emission codes, monitor support/completion (SAE J1979)."""
    if not p or not p.upper().startswith("4101") or len(p) < 12:
        return None
    a, b, c, d = (int(p[i:i + 2], 16) for i in (4, 6, 8, 10))
    mons = [Monitor(n, bool(b >> i & 1), not (b >> (i + 4) & 1)) for i, n in enumerate(CONTINUOUS)]
    spark = not (b >> 3 & 1)
    for i, n in enumerate(SPARK if spark else COMPRESSION):
        if n:
            mons.append(Monitor(n, bool(c >> i & 1), not (d >> i & 1)))
    return Readiness(bool(a & 0x80), a & 0x7F, spark, tuple(mons))


# ---- identification ----
OBD_STANDARDS = {1: "OBD-II (CARB)", 2: "OBD (EPA)", 3: "OBD and OBD-II", 4: "OBD-I", 5: "Not OBD compliant",
                 6: "EOBD (Europe)", 7: "EOBD and OBD-II", 8: "EOBD and OBD", 9: "EOBD, OBD and OBD-II",
                 10: "JOBD (Japan)"}
IDENT_REQS = ["0902", "0904", "0906", "011C", "0121", "0130", "0131", "2180", "21F0"]


def _ascii(h: str) -> str:
    try:
        return "".join(ch for ch in bytes.fromhex(h).decode("ascii", "replace") if ch.isprintable()).strip()
    except ValueError:
        return ""


def vin(p: str | None) -> str | None:
    if not p or not p.upper().startswith("4902") or len(p) < 4 + 34:
        return None
    v = _ascii(p[-34:])
    return v if len(v) == 17 else None


def mask_vin(v: str | None) -> str:
    """WMI + vehicle descriptor kept, the 6-digit serial hidden (screenshots and reports travel)."""
    return f"{v[:11]}{'X' * 6}" if v and len(v) == 17 else "—"


def calibration_ids(p: str | None) -> list[str]:
    if not p or not p.upper().startswith("4904") or len(p) < 6:
        return []
    body = p[6:]
    return [s for s in (_ascii(body[i:i + 32]) for i in range(0, len(body) - 31, 32)) if s]


def cvns(p: str | None) -> list[str]:
    if not p or not p.upper().startswith("4906") or len(p) < 6:
        return []
    body = p[6:]
    return [body[i:i + 8].upper() for i in range(0, len(body) - 7, 8)]


def obd_standard(p: str | None) -> str | None:
    if not p or not p.upper().startswith("411C") or len(p) < 6:
        return None
    n = int(p[4:6], 16)
    return OBD_STANDARDS.get(n, f"code {n}")


def word(p: str | None, pid: str) -> int | None:
    """Mode 01 two-byte counters: 21 distance with MIL on, 31 distance since codes cleared (km)."""
    if not p or not p.upper().startswith("41" + pid) or len(p) < 8:
        return None
    return int(p[4:8], 16)


def byte(p: str | None, pid: str) -> int | None:
    """Mode 01 one-byte counters: 30 warm-ups since codes cleared."""
    if not p or not p.upper().startswith("41" + pid) or len(p) < 6:
        return None
    return int(p[4:6], 16)
