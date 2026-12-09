"""Session metrics: what a recording says about the P0130 hypotheses.

Pure functions over Samples (live or loaded from CSV). Each metric is None when the signals
it needs were not recorded, never a guess.
"""
from __future__ import annotations

from dataclasses import dataclass
from statistics import mean

from car_studio.service import signals

O2_SWITCH_MV = 450.0         # stoichiometric switch point of a zirconia sensor
CLOSED_LOOP = 2              # PID 03 fuel system status
OPEN_LOOP_DRIVING = 4        # includes decel fuel cut and full-load enrichment
OVERRUN_STATUS = (1, OPEN_LOOP_DRIVING)   # the V42 reports overrun fuel cut as 1 (road test 2026-12-08)
FUEL_CUT_MAX_LOAD = 20.0     # % load treated as overrun when open loop (driving)
FULL_LOAD_MIN_LOAD = 80.0


@dataclass(frozen=True)
class Metric:
    group: str
    label: str
    value: str
    note: str = ""            # what a healthy car would show, when known


def _series(samples, fn):
    out = []
    for s in samples:
        v = fn(s.values)
        if v is not None:
            out.append((s.t_s, v))
    return out


def _get(key):
    return lambda v: v.get(key)


def distance_km(samples) -> float | None:
    pts = _series(samples, _get("speed"))
    if len(pts) < 2:
        return None
    km = 0.0
    for (t0, v0), (t1, v1) in zip(pts, pts[1:]):
        dt_s = t1 - t0
        if 0 < dt_s <= 60:                # a gap (link lost) is not integrated across
            km += (v0 + v1) / 2 * dt_s / 3600
    return km


def o2_crossings(samples) -> tuple[int, float] | None:
    """(crossings of 450 mV, minutes of closed loop they happened in), upstream sensor."""
    n, cl_s, prev, prev_t = 0, 0.0, None, None
    seen = False
    for s in samples:
        mv = signals.o2_upstream_mv(s.values)
        if mv is None:
            continue
        seen = True
        cl = s.values.get("fuel_status") == CLOSED_LOOP
        if cl and prev is not None and prev_t is not None:
            if (prev - O2_SWITCH_MV) * (mv - O2_SWITCH_MV) < 0:
                n += 1
            if 0 < s.t_s - prev_t <= 60:
                cl_s += s.t_s - prev_t
        prev, prev_t = (mv, s.t_s) if cl else (None, None)
    return (n, cl_s / 60) if seen else None


def first_time(samples, pred) -> float | None:
    for s in samples:
        if pred(s.values):
            return s.t_s
    return None


def _stats(vals):
    return (min(vals), mean(vals), max(vals)) if vals else None


def _mmm(vals, digits=0, unit=""):
    st = _stats(vals)
    if not st:
        return None
    lo, av, hi = st
    return f"{lo:.{digits}f} / {av:.{digits}f} / {hi:.{digits}f} {unit}".rstrip()


def compute(samples, dtc_changes=()) -> list[Metric]:
    out: list[Metric] = []
    if not samples:
        return out

    def add(group, label, value, note=""):
        if value is not None:
            out.append(Metric(group, label, value, note))

    dur = samples[-1].t_s - samples[0].t_s
    add("Recording", "Duration", f"{dur / 60:.1f} min")
    add("Recording", "Samples", f"{len(samples)}")
    if len(samples) > 1:
        add("Recording", "Mean cycle", f"{dur / (len(samples) - 1):.1f} s")
    marks = [s for s in samples if s.mark]
    if marks:
        add("Recording", "Marks", ", ".join(f"{s.mark} @ {s.t_s / 60:.1f} min" for s in marks[:8]))

    km = distance_km(samples)
    add("Drive", "Distance", f"{km:.1f} km" if km is not None else None)
    speeds = [s.values["speed"] for s in samples if "speed" in s.values]
    if speeds:
        moving = [v for v in speeds if v > 5]
        add("Drive", "Max speed", f"{max(speeds):.0f} km/h")
        add("Drive", "Mean speed moving", f"{mean(moving):.0f} km/h" if moving else None)
    add("Drive", "Load min / mean / max", _mmm([s.values["load"] for s in samples if "load" in s.values], 0, "%"))
    add("Drive", "Battery min / mean / max",
        _mmm([s.values["battery"] for s in samples if "battery" in s.values], 1, "V"),
        "≈13.8–14.5 V with the engine running")

    cool = [(s.t_s, s.values["coolant"]) for s in samples if "coolant" in s.values]
    if cool:
        add("Warm-up", "Coolant start → end", f"{cool[0][1]:.0f} → {cool[-1][1]:.0f} °C (max {max(c for _, c in cool):.0f})")
        t80 = next((t for t, c in cool if c >= 80), None)
        if cool[0][1] < 80 and t80 is not None:
            add("Warm-up", "Time to 80 °C", f"{(t80 - samples[0].t_s) / 60:.1f} min")
    t_cl = first_time(samples, lambda v: v.get("fuel_status") == CLOSED_LOOP)
    if t_cl is not None:
        c = next((s.values.get("coolant") for s in samples if s.t_s >= t_cl and "coolant" in s.values), None)
        add("Warm-up", "First closed loop",
            f"{(t_cl - samples[0].t_s) / 60:.1f} min" + (f" at {c:.0f} °C" if c is not None else ""))
    fs = [s.values["fuel_status"] for s in samples if "fuel_status" in s.values]
    if fs:
        add("Fuel control", "Time in closed loop", f"{100 * sum(1 for v in fs if v == CLOSED_LOOP) / len(fs):.0f} %")
    add("Fuel control", "STFT min / mean / max", _mmm([s.values["stft"] for s in samples if "stft" in s.values], 1, "%"),
        "within about ±10 %")
    add("Fuel control", "LTFT min / mean / max", _mmm([s.values["ltft"] for s in samples if "ltft" in s.values], 1, "%"),
        "within about ±10 %")
    st = [s.values["stft"] for s in samples if "stft" in s.values and s.values.get("fuel_status") == CLOSED_LOOP]
    if st:
        add("Fuel control", "STFT > +10 % (closed loop)", f"{100 * sum(1 for v in st if v > 10) / len(st):.0f} % of samples",
            "P0130 freeze frame had +23 %")

    ups = [mv for s in samples if (mv := signals.o2_upstream_mv(s.values)) is not None]
    add("O2 upstream", "Min / mean / max", _mmm(ups, 0, "mV"), "switches ~100–900 mV in closed loop")
    cr = o2_crossings(samples)
    if cr and cr[1] > 0:
        n, mins = cr
        add("O2 upstream", "Switching (closed loop)", f"{n} crossings in {mins:.1f} min ({n / mins:.1f}/min)",
            "sampling every few seconds undercounts real switching")
    cut = [mv for s in samples if (mv := signals.o2_upstream_mv(s.values)) is not None
           and s.values.get("fuel_status") in OVERRUN_STATUS and s.values.get("load", 100) < FUEL_CUT_MAX_LOAD
           and s.values.get("speed", 20) >= 20]          # recordings without speed: kept
    add("O2 upstream", "During decel fuel cut", _mmm(cut, 0, "mV") and f"{_mmm(cut, 0, 'mV')} (n={len(cut)})",
        "a healthy sensor drops below ~100 mV")
    full = [mv for s in samples if (mv := signals.o2_upstream_mv(s.values)) is not None
            and s.values.get("load", 0) >= FULL_LOAD_MIN_LOAD]
    add("O2 upstream", "At high load", _mmm(full, 0, "mV") and f"{_mmm(full, 0, 'mV')} (n={len(full)})",
        "rich: above ~800 mV")
    downs = [mv for s in samples if (mv := signals.o2_downstream_mv(s.values)) is not None]
    add("O2 downstream", "Min / mean / max", _mmm(downs, 0, "mV"), "steady when the catalyst works")
    heater = [s.values["22244B"] for s in samples if "22244B" in s.values]
    add("O2 heater", "PWM min / mean / max", _mmm(heater, 0, "%"))

    for ch in dtc_changes:
        add("DTC", f"{ch.time} ({ch.t_s / 60:.1f} min)",
            f"{ch.mil or '-'} | stored: {ch.stored or '-'} | pending: {ch.pending or '-'}")
    return out
