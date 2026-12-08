"""Quick-test verdicts for the Overview page: one status per system, from the live state.

Status words follow the reserved status palette (good / warning / critical) and are always
shown with an icon and text. Thresholds are workshop rules of thumb for a warm petrol engine,
not this ECU's own limits."""
from __future__ import annotations

from dataclasses import dataclass

from car_studio.service import signals

GOOD, WARNING, CRITICAL, UNKNOWN = "good", "warning", "critical", "unknown"
O2_QUIET_S = 120.0        # closed loop with no 450 mV crossing for this long: sensor lazy/stuck


@dataclass(frozen=True)
class Verdict:
    system: str
    status: str
    summary: str


def codes(dtc, permanent: str = "") -> Verdict:
    if dtc is None or not dtc.time:
        return Verdict("Trouble codes", UNKNOWN, "Not read yet")
    all_codes = sorted({c for c in f"{dtc.stored} {dtc.pending} {permanent}".split() if c})
    mil_on = dtc.mil.startswith("MIL on")
    if mil_on or dtc.stored:
        return Verdict("Trouble codes", CRITICAL, f"{'MIL on · ' if mil_on else ''}{' '.join(all_codes)}")
    if all_codes:
        return Verdict("Trouble codes", WARNING, f"Pending: {' '.join(all_codes)}")
    return Verdict("Trouble codes", GOOD, "No codes")


def readiness(r) -> Verdict:
    if r is None:
        return Verdict("Readiness", UNKNOWN, "Not read yet")
    sup = [m for m in r.monitors if m.supported]
    done = [m for m in sup if m.complete]
    left = [m.name for m in sup if not m.complete]
    if not left:
        return Verdict("Readiness", GOOD, f"{len(done)}/{len(sup)} complete")
    return Verdict("Readiness", WARNING, f"{len(done)}/{len(sup)} complete · incomplete: {', '.join(left)}")


def battery(volts: float | None, rpm: float | None) -> Verdict:
    if volts is None:
        return Verdict("Battery / charging", UNKNOWN, "—")
    running = (rpm or 0) > 400
    if running:
        if volts < 12.8 or volts > 15.0:
            return Verdict("Battery / charging", CRITICAL, f"{volts:.1f} V with the engine running")
        if volts < 13.4 or volts > 14.8:
            return Verdict("Battery / charging", WARNING, f"{volts:.1f} V with the engine running")
        return Verdict("Battery / charging", GOOD, f"{volts:.1f} V, charging")
    if volts < 12.0:
        return Verdict("Battery / charging", CRITICAL, f"{volts:.1f} V, engine off")
    if volts < 12.4:
        return Verdict("Battery / charging", WARNING, f"{volts:.1f} V, engine off")
    return Verdict("Battery / charging", GOOD, f"{volts:.1f} V, engine off")


def fuel_trims(v: dict) -> Verdict:
    st, lt = v.get("stft"), v.get("ltft")
    if st is None and lt is None:
        return Verdict("Fuel trims", UNKNOWN, "—")
    total = (st or 0) + (lt or 0)
    text = f"short {st:+.1f} % · long {lt:+.1f} %" if st is not None and lt is not None else f"{total:+.1f} %"
    if abs(total) > 20:
        return Verdict("Fuel trims", CRITICAL, text)
    if abs(total) > 10:
        return Verdict("Fuel trims", WARNING, text)
    return Verdict("Fuel trims", GOOD, text)


def coolant(v: dict) -> Verdict:
    c = v.get("coolant")
    if c is None:
        return Verdict("Coolant", UNKNOWN, "—")
    if c >= 110:
        return Verdict("Coolant", CRITICAL, f"{c:.0f} °C")
    if c >= 104:
        return Verdict("Coolant", WARNING, f"{c:.0f} °C")
    return Verdict("Coolant", GOOD, f"{c:.0f} °C" + (" (warming up)" if c < 70 else ""))


def o2_upstream(samples) -> Verdict:
    """Switching check over the recent closed-loop samples."""
    recent = [s for s in samples[-200:] if signals.o2_upstream_mv(s.values) is not None]
    if not recent:
        return Verdict("O2 sensor (upstream)", UNKNOWN, "—")
    last = recent[-1]
    if last.values.get("fuel_status") != 2:
        return Verdict("O2 sensor (upstream)", UNKNOWN, "Waiting for closed loop")
    t_end = last.t_s
    window = [s for s in recent if s.t_s >= t_end - O2_QUIET_S and s.values.get("fuel_status") == 2]
    mv = [signals.o2_upstream_mv(s.values) for s in window]
    if len(window) < 5 or window[-1].t_s - window[0].t_s < O2_QUIET_S * 0.75:
        return Verdict("O2 sensor (upstream)", UNKNOWN, f"{mv[-1]:.0f} mV, measuring")
    crossings = sum(1 for a, b in zip(mv, mv[1:]) if (a - 450) * (b - 450) < 0)
    if crossings == 0:
        side = "lean" if max(mv) < 450 else "rich" if min(mv) > 450 else "flat"
        return Verdict("O2 sensor (upstream)", CRITICAL, f"No switching for {O2_QUIET_S / 60:.0f} min, stuck {side}")
    return Verdict("O2 sensor (upstream)", GOOD, f"Switching ({crossings} crossings in {O2_QUIET_S / 60:.0f} min)")
