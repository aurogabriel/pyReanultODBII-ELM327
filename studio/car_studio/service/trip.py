"""Trip analysis: what a recording says about faults the ECU may flag next.

Each check looks at one system over the whole trip and returns a Finding: a status, the numbers
behind it, the trouble codes the problem could set if it continues, what to check, and the
stretches of the trip where it showed (drawn on the chart). A check that lacks the conditions
it needs (closed loop, warm engine, a deceleration...) says so with status "unknown" instead of
guessing.

The thresholds are workshop rules of thumb for a port-injected petrol engine with a zirconia O2
sensor, chosen to warn before the ECU's own monitors would. They are not the V42's calibrated
limits, which are not readable. Samples arrive every 1-3 s, so fast events (single misfires,
real O2 switching frequency) are undercounted, never invented.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from statistics import mean, median, pstdev

from car_studio.service import obd_info, signals
from car_studio.service.health import CRITICAL, GOOD, UNKNOWN, WARNING
from car_studio.service.metrics import CLOSED_LOOP, O2_SWITCH_MV, OPEN_LOOP_DRIVING, distance_km

OPEN_LOOP_COLD = 1            # PID 03 "open loop, conditions not yet satisfied"

GAP_S = 10.0                  # no sample for this long: the link dropped, not the engine
RUNNING_RPM = 400
MOVING_KMH = 3.0
ROAD_KMH = 60.0
WARM_C = 60.0                 # past warm-up enrichment: trims and idle are judged from here

O2_QUIET_S = 120.0            # closed loop without a 450 mV crossing for this long: stuck / lazy
O2_MIN_SPAN_MV = 300.0        # closed-loop 5th-95th percentile spread below this: lazy sensor
O2_MIN_CLOSED_LOOP_S = 120.0
FUEL_CUT_MIN_RPM = 1100       # overrun: high rpm, low load, open loop while driving
FUEL_CUT_LEAN_MV = 200.0      # a healthy sensor drops near 0 mV when the injectors stop

TRIM_WARN, TRIM_CRIT = 10.0, 20.0        # |short + long| in %, mean over a regime
TRIM_EPISODE = 15.0                       # sustained beyond this marks the chart
TRIM_EPISODE_S = 30.0
TRIM_MIN_SAMPLES = 15

COOL_WARN, COOL_CRIT = 104.0, 110.0
THERMOSTAT_C = 80.0
THERMOSTAT_MAX_MIN = 15.0     # from cold to 80 °C should take less than this, engine running
COOL_DROP_C = 75.0            # once warm, falling below this at road speed: thermostat open
NORMAL_C = 85.0               # working temperature a closed thermostat holds the engine at
COLD_COOLING_KMH = 40.0       # below NORMAL_C, yet cooling at this speed or more: thermostat open
COLD_COOLING_DROP_C = 3.0
COLD_COOLING_S = 60.0

CHARGE_LOW_WARN, CHARGE_LOW_CRIT = 13.2, 12.8      # V at the OBD socket, engine running
CHARGE_HIGH_WARN, CHARGE_HIGH_CRIT = 14.8, 15.2
CHARGE_EPISODE_S = 20.0

IDLE_RPM_LOW, IDLE_RPM_HIGH = 650.0, 950.0
IDLE_MAX_RPM = 1200.0         # above this at a standstill the driver is revving, not idling
IDLE_RPM_SD = 60.0            # rpm standard deviation at warm idle: rough idle beyond this
IDLE_RPM_DIP = 550.0
IDLE_MAP_HIGH = 45.0          # kPa at warm idle: vacuum leak or weak cylinder beyond this
IDLE_MIN_SAMPLES = 15

LINK_SYSTEM = "Recording quality"
ORDER = {CRITICAL: 0, WARNING: 1, UNKNOWN: 2, GOOD: 3}


@dataclass(frozen=True)
class Episode:
    t0: float
    t1: float
    note: str = ""


@dataclass(frozen=True)
class Finding:
    system: str
    status: str
    title: str
    evidence: str = ""
    could_set: tuple = ()             # trouble codes this could become
    advice: str = ""
    panels: tuple = ()                # charts.PANELS keys that show it
    episodes: tuple = ()

    def code_lines(self) -> list[str]:
        return [f"{c} {obd_info.describe(c)[0]}".strip() for c in self.could_set]


@dataclass
class Trip:
    summary: list = field(default_factory=list)       # (label, value)
    findings: list = field(default_factory=list)

    @property
    def status(self) -> str:
        """Worst status of the car's systems; unknown when none could be judged (the recording's
        own quality says nothing about the car)."""
        known = [f.status for f in self.findings if f.status != UNKNOWN and f.system != LINK_SYSTEM]
        return min(known, key=ORDER.get) if known else UNKNOWN


# ---------------------------------------------------------------- helpers

def _v(s, key):
    return s.values.get(key)


def _running(s) -> bool:
    return (_v(s, "rpm") or 0) > RUNNING_RPM


def _closed(s) -> bool:
    """Closed loop: the ECU itself judged the O2 sensor ready and is steering by it."""
    return _v(s, "fuel_status") == CLOSED_LOOP


def _closed_warm(s) -> bool:
    return _v(s, "fuel_status") == CLOSED_LOOP and (_v(s, "coolant") or 0) >= WARM_C


def _idle(s) -> bool:
    """Standing still with the foot off: revving at a standstill (pulling away) is not idle."""
    return _running(s) and (_v(s, "speed") or 0) < MOVING_KMH and (_v(s, "rpm") or 0) < IDLE_MAX_RPM


def _spans(samples, pred, min_s: float = 0.0, note=lambda seg: "") -> list[Episode]:
    """Stretches where pred holds on consecutive samples (a link gap ends a stretch)."""
    out, seg = [], []

    def close():
        if seg and seg[-1].t_s - seg[0].t_s >= min_s:
            out.append(Episode(seg[0].t_s, seg[-1].t_s, note(seg)))

    for s in samples:
        if seg and s.t_s - seg[-1].t_s > GAP_S:
            close()
            seg = []
        if pred(s):
            seg.append(s)
        else:
            close()
            seg = []
    close()
    return out


def _duration(samples, pred) -> float:
    """Seconds where pred holds, gaps excluded."""
    total = 0.0
    for a, b in zip(samples, samples[1:]):
        if 0 < b.t_s - a.t_s <= GAP_S and pred(a):
            total += b.t_s - a.t_s
    return total


def _pct(vals, q):
    vals = sorted(vals)
    return vals[min(len(vals) - 1, int(q * len(vals)))]


def _mm(seconds: float) -> str:
    return f"{seconds / 60:.1f} min"


# ---------------------------------------------------------------- summary

def summary(samples, dtc_changes=()) -> list[tuple[str, str]]:
    if not samples:
        return []
    out = []
    dur = samples[-1].t_s - samples[0].t_s
    out.append(("Duration", _mm(dur)))
    km = distance_km(samples)
    if km is not None:
        out.append(("Distance", f"{km:.1f} km"))
    speeds = [v for s in samples if (v := _v(s, "speed")) is not None]
    if speeds:
        out.append(("Max speed", f"{max(speeds):.0f} km/h"))
        moving = [v for v in speeds if v >= MOVING_KMH]
        if moving:
            out.append(("Mean speed moving", f"{mean(moving):.0f} km/h"))
        run = _duration(samples, _running) or 1.0
        idle = _duration(samples, _idle)
        city = _duration(samples, lambda s: _running(s) and MOVING_KMH <= (_v(s, "speed") or 0) < ROAD_KMH)
        road = _duration(samples, lambda s: _running(s) and (_v(s, "speed") or 0) >= ROAD_KMH)
        out.append(("Idle / city / road", f"{100 * idle / run:.0f} / {100 * city / run:.0f} / {100 * road / run:.0f} %"))
    fs = [v for s in samples if (v := _v(s, "fuel_status")) is not None]
    if fs:
        out.append(("Closed loop", f"{100 * sum(1 for v in fs if v == CLOSED_LOOP) / len(fs):.0f} % of samples"))
    cuts = _spans(samples, _fuel_cut)
    if speeds:
        out.append(("Decelerations with fuel cut", str(len(cuts))))
    gaps = sum(1 for a, b in zip(samples, samples[1:]) if b.t_s - a.t_s > GAP_S)
    if len(samples) > 1:
        out.append(("Mean cycle", f"{dur / (len(samples) - 1):.1f} s" + (f" · {gaps} link gaps" if gaps else "")))
    return out


# ---------------------------------------------------------------- checks

def check_o2_activity(samples, codes=()) -> Finding:
    name = "O2 sensor activity (upstream)"
    cl = [s for s in samples if _closed(s) and signals.o2_upstream_mv(s.values) is not None]
    cl_s = _duration(samples, lambda s: _closed(s) and signals.o2_upstream_mv(s.values) is not None)
    if cl_s < O2_MIN_CLOSED_LOOP_S:
        return Finding(name, UNKNOWN, "Not enough closed-loop running to judge",
                       f"{_mm(cl_s)} of closed loop; needs {_mm(O2_MIN_CLOSED_LOOP_S)}",
                       panels=("o2",))
    quiet = _quiet_spans(samples)
    mv = [signals.o2_upstream_mv(s.values) for s in cl]
    lo, hi = _pct(mv, 0.05), _pct(mv, 0.95)
    crossings = sum(1 for a, b in zip(cl, cl[1:]) if 0 < b.t_s - a.t_s <= GAP_S and
                    (signals.o2_upstream_mv(a.values) - O2_SWITCH_MV) * (signals.o2_upstream_mv(b.values) - O2_SWITCH_MV) < 0)
    evidence = (f"{crossings} crossings of 450 mV in {_mm(cl_s)} of closed loop · "
                f"range {lo:.0f}–{hi:.0f} mV (5th–95th percentile)")
    known = " The stored P0130 is the same sensor." if "P0130" in codes else ""
    if quiet:
        worst = max(quiet, key=lambda e: e.t1 - e.t0)
        stuck = "low (lean)" if hi < O2_SWITCH_MV else "high (rich)" if lo > O2_SWITCH_MV else "without crossing"
        return Finding(name, CRITICAL, f"Sensor stopped switching: stuck {stuck} for up to {_mm(worst.t1 - worst.t0)}",
                       evidence + f" · {len(quiet)} stretches of {O2_QUIET_S:.0f} s or more without switching",
                       ("P0134", "P0133", "P0131" if hi < O2_SWITCH_MV else "P0132"),
                       "Check the sensor signal wire and connector for corrosion or chafing, the heater "
                       "circuit, and for an exhaust leak before the sensor; a sensor this slow needs replacing." + known,
                       ("o2", "trims"), tuple(quiet))
    if hi - lo < O2_MIN_SPAN_MV:
        return Finding(name, WARNING, f"Sensor switches over a narrow range ({hi - lo:.0f} mV)",
                       evidence + f" · a healthy one spans about 100–800 mV",
                       ("P0133",),
                       "An ageing or contaminated sensor (oil, coolant, silicone) loses amplitude before it "
                       "fails. Watch it on the next trips; check for oil burning or coolant loss." + known,
                       ("o2",))
    return Finding(name, GOOD, "Switching normally in closed loop", evidence, panels=("o2",))


def _quiet_spans(samples) -> list[Episode]:
    """Stretches with O2_QUIET_S or more of closed loop and no 450 mV crossing. Open-loop
    moments (a deceleration) pause the count without resetting it: a stuck sensor is still stuck
    afterwards. A crossing or a link gap starts a new count."""
    out: list[Episode] = []
    start = last = prev = before = None
    quiet = 0.0

    def close():
        if start is not None and quiet >= O2_QUIET_S:
            out.append(Episode(start.t_s, last.t_s, f"no O2 switching {quiet / 60:.0f} min"))

    for s in samples:
        if before is not None and s.t_s - before.t_s > GAP_S:
            close()
            start = last = prev = None
            quiet = 0.0
        mv = signals.o2_upstream_mv(s.values)
        if _closed(s) and mv is not None:
            if start is None:
                start, quiet = s, 0.0
            else:
                if before is last:                        # consecutive closed-loop samples
                    quiet += s.t_s - last.t_s
                if (prev - O2_SWITCH_MV) * (mv - O2_SWITCH_MV) < 0:
                    close()
                    start, quiet = s, 0.0
            prev, last = mv, s
        before = s
    close()
    return out


def _cooling_while_cold(samples) -> list[Episode]:
    """Driving stretches where an engine that never reached NORMAL_C sits COLD_COOLING_DROP_C below its
    peak so far."""
    peak, flagged = None, set()
    for s in samples:
        c = _v(s, "coolant")
        if c is None:
            continue
        peak = c if peak is None else max(peak, c)
        if peak < NORMAL_C and (_v(s, "speed") or 0) >= COLD_COOLING_KMH and c <= peak - COLD_COOLING_DROP_C:
            flagged.add(id(s))
    return _spans(samples, lambda s: id(s) in flagged, COLD_COOLING_S,
                  lambda seg: f"cooling at speed, {min(_v(s, 'coolant') or 0 for s in seg):.0f} °C")


def _fuel_cut(s) -> bool:
    # the V42 reports overrun fuel cut as open loop 1 ("conditions not met"), not 4 (seen 2026-12-08)
    return (_v(s, "fuel_status") in (OPEN_LOOP_COLD, OPEN_LOOP_DRIVING) and (_v(s, "rpm") or 0) >= FUEL_CUT_MIN_RPM
            and (_v(s, "load") if _v(s, "load") is not None else 100) < 20 and (_v(s, "speed") or 0) >= 20)


def check_o2_fuel_cut(samples, codes=()) -> Finding:
    name = "O2 sensor response to fuel cut"
    cuts = _spans(samples, lambda s: _fuel_cut(s) and signals.o2_upstream_mv(s.values) is not None)
    vals = [signals.o2_upstream_mv(s.values) for s in samples
            if _fuel_cut(s) and signals.o2_upstream_mv(s.values) is not None]
    if len(vals) < 3:
        return Finding(name, UNKNOWN, "No deceleration with fuel cut recorded",
                       "Lift off the throttle in gear from 60 km/h or more for a few seconds to test it",
                       panels=("o2", "load"))
    # judged per deceleration: one good one must not hide the others
    lows = [(c, min(signals.o2_upstream_mv(s.values) for s in samples
                    if c.t0 <= s.t_s <= c.t1 and signals.o2_upstream_mv(s.values) is not None)) for c in cuts]
    slow = [(c, lo) for c, lo in lows if lo > FUEL_CUT_LEAN_MV]
    evidence = (f"{len(cuts) - len(slow)} of {len(cuts)} decelerations went below {FUEL_CUT_LEAN_MV:.0f} mV · "
                f"lowest {min(vals):.0f} mV, median {median(vals):.0f} mV during fuel cut")
    if slow and len(slow) * 2 >= len(cuts):
        every = len(slow) == len(cuts)
        return Finding(name, CRITICAL if every and median(vals) > O2_SWITCH_MV else WARNING,
                       "Sensor does not go lean when the fuel is cut" +
                       ("" if every else f" ({len(slow)} of {len(cuts)} decelerations)"),
                       evidence + " · a healthy sensor drops below ~100 mV",
                       ("P0133", "P0132"),
                       "A sensor reading high with no fuel is slow or biased. Check the signal wire for a short "
                       "to the heater supply and for an exhaust leak before the sensor.",
                       ("o2", "load"), tuple(Episode(c.t0, c.t1, f"O2 {lo:.0f} mV in fuel cut") for c, lo in slow))
    return Finding(name, GOOD, "Drops lean on every fuel cut" if not slow else
                   f"Drops lean on most fuel cuts ({len(cuts) - len(slow)} of {len(cuts)})", evidence,
                   panels=("o2", "load"))


def check_fuel_trims(samples, codes=()) -> Finding:
    name = "Fuel mixture (fuel trims)"
    pts = [(s, (_v(s, "stft") or 0) + (_v(s, "ltft") or 0)) for s in samples
           if _closed_warm(s) and (_v(s, "stft") is not None or _v(s, "ltft") is not None)]
    if len(pts) < TRIM_MIN_SAMPLES:
        return Finding(name, UNKNOWN, "Not enough warm closed-loop samples to judge",
                       f"{len(pts)} samples; needs {TRIM_MIN_SAMPLES}", panels=("trims",))
    idle = [t for s, t in pts if (_v(s, "speed") or 0) < MOVING_KMH]
    drive = [t for s, t in pts if (_v(s, "speed") or 0) >= MOVING_KMH]
    regimes = {"idle": idle, "driving": drive}
    means = {k: mean(v) for k, v in regimes.items() if len(v) >= TRIM_MIN_SAMPLES}
    if not means:                                   # neither regime alone has enough samples
        means, regimes = {"all": mean(t for _, t in pts)}, {"all": pts}
    evidence = " · ".join(f"{k}: {m:+.1f} % (n={len(regimes[k])})" for k, m in means.items())
    worst_k, worst = max(means.items(), key=lambda kv: abs(kv[1]))
    episodes = _spans(samples, lambda s: _closed_warm(s) and
                      abs((_v(s, "stft") or 0) + (_v(s, "ltft") or 0)) > TRIM_EPISODE, TRIM_EPISODE_S,
                      lambda seg: f"trims {mean((_v(s, 'stft') or 0) + (_v(s, 'ltft') or 0) for s in seg):+.0f} %")
    if abs(worst) <= TRIM_WARN:
        return Finding(name, GOOD, "Mixture well controlled", evidence + " (short + long term, closed loop above 60 °C)",
                       panels=("trims",), episodes=tuple(episodes))
    status = CRITICAL if abs(worst) > TRIM_CRIT else WARNING
    lean = worst > 0
    if lean:
        i, d = means.get("idle", 0), means.get("driving", 0)
        if i > TRIM_WARN and d <= TRIM_WARN:
            why = ("Lean at idle only: unmetered air. Check for vacuum leaks after the throttle (intake hoses, "
                   "brake booster hose, PCV, intake gasket).")
        elif d > TRIM_WARN and i <= TRIM_WARN:
            why = ("Lean under load only: not enough fuel when demand rises. Check fuel pressure, the fuel filter "
                   "and the pump, and the injectors.")
        else:
            why = "Lean everywhere: check fuel pressure, the MAP sensor and for air leaks."
        if "P0130" in codes:
            why += (" An upstream O2 sensor that reads low also makes the ECU add fuel; with the stored P0130 "
                    "rule the sensor out first.")
        title = f"Mixture running lean: ECU adding {worst:+.0f} % fuel ({worst_k})"
        could = ("P0171",)
    else:
        why = ("Rich: check for a leaking injector, high fuel pressure, the canister purge valve stuck open, "
               "or an O2 sensor reading high.")
        title = f"Mixture running rich: ECU removing {-worst:.0f} % fuel ({worst_k})"
        could = ("P0172",)
    return Finding(name, status, title, evidence + " (short + long term, closed loop above 60 °C)", could, why,
                   ("trims", "o2", "speed"), tuple(episodes))


def check_coolant(samples, codes=()) -> Finding:
    name = "Cooling system"
    pts = [s for s in samples if _v(s, "coolant") is not None]
    if not pts:
        return Finding(name, UNKNOWN, "Coolant temperature not recorded", panels=("temps",))
    temps = [_v(s, "coolant") for s in pts]
    evidence = f"{temps[0]:.0f} → {temps[-1]:.0f} °C, max {max(temps):.0f} °C"
    hot = _spans(pts, lambda s: _v(s, "coolant") >= COOL_WARN, 0, lambda seg: f"{max(_v(s, 'coolant') for s in seg):.0f} °C")
    if max(temps) >= COOL_CRIT:
        return Finding(name, CRITICAL, f"Overheating: {max(temps):.0f} °C", evidence, ("P0217",),
                       "Stop and let it cool. Check the coolant level, the radiator fan (does it start near "
                       "100 °C?), the radiator and the water pump.", ("temps", "speed"), tuple(hot))
    if hot:
        return Finding(name, WARNING, f"Running hot: up to {max(temps):.0f} °C", evidence, ("P0217",),
                       "Check the coolant level and that the radiator fan switches on; hot in traffic but not "
                       "on the road points at the fan.", ("temps", "speed"), tuple(hot))
    run_s = _duration(samples, _running)
    if temps[0] < 60:
        t_warm = next((s.t_s for s in pts if _v(s, "coolant") >= THERMOSTAT_C), None)
        run_to_warm = _duration([s for s in samples if t_warm is None or s.t_s <= t_warm], _running)
        if t_warm is None and run_s >= THERMOSTAT_MAX_MIN * 60:
            return Finding(name, WARNING, f"Never reached {THERMOSTAT_C:.0f} °C in {_mm(run_s)} of running",
                           evidence, ("P0128", "P0125"),
                           "The thermostat is probably stuck open (or the coolant sensor reads low). A cold "
                           "engine runs rich and wears faster.", ("temps", "speed"))
        if t_warm is not None and run_to_warm > THERMOSTAT_MAX_MIN * 60:
            return Finding(name, WARNING, f"Slow warm-up: {_mm(run_to_warm)} of running to {THERMOSTAT_C:.0f} °C",
                           evidence, ("P0128",), "Usually a thermostat opening too early.", ("temps", "speed"))
    cooling = _cooling_while_cold(samples)        # also when the trip starts warm (second drive of the day)
    if cooling:
        worst = max(cooling, key=lambda e: e.t1 - e.t0)
        return Finding(name, WARNING, f"Engine cools down while driving, below {NORMAL_C:.0f} °C",
                       evidence + f" · fell {COLD_COOLING_DROP_C:.0f} °C or more below its peak at "
                       f"{COLD_COOLING_KMH:.0f} km/h or faster, for up to {_mm(worst.t1 - worst.t0)}",
                       ("P0128", "P0125"),
                       "A closed thermostat keeps an engine below its working temperature warming whatever the "
                       "speed; cooling while driving means coolant already flows through the radiator: thermostat "
                       "stuck open. Confirm: the upper radiator hose warms up within the first minutes, and the "
                       "dashboard gauge stays low. A cold engine runs rich, wears faster and its O2 checks run "
                       "off-limits.",
                       ("temps", "speed"), tuple(cooling))
    t_hot = next((s.t_s for s in pts if _v(s, "coolant") >= 85), None)     # thermostat open by now
    drops = [] if t_hot is None else _spans(
        [s for s in samples if s.t_s > t_hot],
        lambda s: (_v(s, "speed") or 0) >= ROAD_KMH and _v(s, "coolant") is not None and _v(s, "coolant") < COOL_DROP_C,
        30.0)
    if drops:
        return Finding(name, WARNING, f"Cools below {COOL_DROP_C:.0f} °C at road speed", evidence, ("P0128",),
                       "Air flow at speed should not cool a closed thermostat's engine; it is likely stuck open.",
                       ("temps", "speed"), tuple(Episode(e.t0, e.t1, "cooling at speed") for e in drops))
    if max(temps) < THERMOSTAT_C and run_s < THERMOSTAT_MAX_MIN * 60:
        return Finding(name, UNKNOWN, "Engine did not warm up during the recording", evidence + f" in {_mm(run_s)}",
                       panels=("temps",))
    return Finding(name, GOOD, "Temperature normal", evidence, panels=("temps",))


def check_charging(samples, codes=()) -> Finding:
    name = "Charging system"
    run = [s for s in samples if _running(s) and _v(s, "battery") is not None and s.t_s - samples[0].t_s > 30]
    if len(run) < 5:
        return Finding(name, UNKNOWN, "No battery voltage with the engine running", panels=("battery",))
    volts = [_v(s, "battery") for s in run]
    evidence = f"{min(volts):.1f} / {mean(volts):.1f} / {max(volts):.1f} V (min / mean / max, engine running, at the OBD socket)"
    low = _spans(run, lambda s: _v(s, "battery") < CHARGE_LOW_WARN, CHARGE_EPISODE_S,
                 lambda seg: f"{min(_v(s, 'battery') for s in seg):.1f} V")
    high = _spans(run, lambda s: _v(s, "battery") > CHARGE_HIGH_WARN, CHARGE_EPISODE_S,
                  lambda seg: f"{max(_v(s, 'battery') for s in seg):.1f} V")
    if mean(volts) < CHARGE_LOW_CRIT or max(volts) > CHARGE_HIGH_CRIT:
        hi = max(volts) > CHARGE_HIGH_CRIT
        return Finding(name, CRITICAL, "Overcharging" if hi else "Not charging",
                       evidence, ("P0563",) if hi else ("P0562",),
                       "Check the alternator regulator." if hi else
                       "Check the alternator belt, the alternator output and the battery cables and ground.",
                       ("battery", "rpm"), tuple(high if hi else low))
    if low or high:
        return Finding(name, WARNING, "Voltage outside 13.2–14.8 V for long stretches", evidence,
                       ("P0562",) if low else ("P0563",),
                       "A weak alternator or a slipping belt shows first under load (lights, fan, A/C). "
                       "Measure at the battery terminals with the engine at 2000 rpm.",
                       ("battery", "rpm"), tuple(low + high))
    return Finding(name, GOOD, "Charging normally", evidence, panels=("battery",))


def check_idle(samples, codes=()) -> Finding:
    name = "Idle stability"
    idle = [s for s in samples if _idle(s) and (_v(s, "coolant") or 0) >= WARM_C and _v(s, "rpm") is not None]
    if len(idle) < IDLE_MIN_SAMPLES:
        return Finding(name, UNKNOWN, "Not enough warm idle to judge",
                       f"{len(idle)} warm idle samples; needs {IDLE_MIN_SAMPLES}", panels=("rpm",))
    rpm = [_v(s, "rpm") for s in idle]
    maps = [m for s in idle if (m := _v(s, "map")) is not None]
    evidence = f"{mean(rpm):.0f} rpm ± {pstdev(rpm):.0f}, lowest {min(rpm):.0f}"
    if maps:
        evidence += f" · manifold {mean(maps):.0f} kPa"
    problems, could = [], []
    dips = _spans(samples, lambda s: _idle(s) and (_v(s, "coolant") or 0) >= WARM_C and (_v(s, "rpm") or 9999) < IDLE_RPM_DIP,
                  0, lambda seg: f"{min(_v(s, 'rpm') for s in seg):.0f} rpm")
    if not IDLE_RPM_LOW <= mean(rpm) <= IDLE_RPM_HIGH:
        problems.append(f"idle speed {mean(rpm):.0f} rpm")
        could.append("P0506" if mean(rpm) < IDLE_RPM_LOW else "P0507")
    if pstdev(rpm) > IDLE_RPM_SD or dips:
        problems.append("unsteady idle" + (f" with {len(dips)} dips below {IDLE_RPM_DIP:.0f} rpm" if dips else ""))
        could += ["P0300", "P0505"]
    if maps and mean(maps) > IDLE_MAP_HIGH:
        problems.append(f"low manifold vacuum ({mean(maps):.0f} kPa)")
        could.append("P0171")
    if not problems:
        return Finding(name, GOOD, "Idle steady", evidence, panels=("rpm", "map"))
    return Finding(name, WARNING, "; ".join(problems).capitalize(), evidence, tuple(dict.fromkeys(could)),
                   "Check the throttle body for dirt, vacuum hoses, spark plugs and coils. A misfire shows "
                   "as rpm dips with the trims and the O2 jumping.", ("rpm", "map", "trims"), tuple(dips))


def check_codes(samples, dtc_changes=()) -> Finding:
    name = "Trouble codes during the trip"
    if not dtc_changes:
        return Finding(name, UNKNOWN, "Codes not read during the recording")
    first = dtc_changes[0]
    start = set(f"{first.stored} {first.pending}".split())
    new, eps = [], []
    for ch in dtc_changes[1:]:
        now = set(f"{ch.stored} {ch.pending}".split())
        added = sorted(now - start)
        if added:
            near = min(samples, key=lambda s: abs(s.t_s - ch.t_s)) if samples else None
            where = ""
            if near:
                bits = [f"{_v(near, k):.0f} {u}" for k, u in (("speed", "km/h"), ("rpm", "rpm"), ("coolant", "°C"))
                        if _v(near, k) is not None]
                where = " at " + ", ".join(bits) if bits else ""
            new.append(f"{' '.join(added)} at {ch.t_s / 60:.1f} min{where}")
            eps.append(Episode(ch.t_s, ch.t_s, " ".join(added)))
            start |= now
    codes_txt = " ".join(sorted(start)) or "none"
    if new:
        return Finding(name, CRITICAL, "New code during the trip: " + "; ".join(new),
                       f"Codes at the end: {codes_txt}", tuple(c for e in eps for c in e.note.split()),
                       "The conditions when it appeared are the best clue: open the chart at that moment.",
                       ("o2", "trims", "speed"), tuple(eps))
    last = dtc_changes[-1]
    if last.stored or last.pending:
        return Finding(name, WARNING, f"No new code; still present: {codes_txt}", last.mil or "",
                       tuple(sorted(start)))
    return Finding(name, GOOD, "No codes during the trip", last.mil or "")


def check_link(samples, codes=()) -> Finding:
    name = LINK_SYSTEM
    gaps = [Episode(a.t_s, b.t_s, f"no data {b.t_s - a.t_s:.0f} s") for a, b in zip(samples, samples[1:])
            if b.t_s - a.t_s > GAP_S]
    dur = samples[-1].t_s - samples[0].t_s if samples else 0
    cycle = dur / (len(samples) - 1) if len(samples) > 1 else 0
    evidence = f"{len(samples)} samples, one every {cycle:.1f} s"
    if gaps:
        lost = sum(e.t1 - e.t0 for e in gaps)
        return Finding(name, WARNING, f"{len(gaps)} gaps in the data ({_mm(lost)} lost)",
                       evidence + " · gaps are the adapter link, not the car",
                       advice="Keep the PC near the car; the Bluetooth adapter drops beyond a few metres.",
                       episodes=tuple(gaps))
    return Finding(name, GOOD, "No gaps", evidence)


def analyse(samples, dtc_changes=()) -> Trip:
    """All checks over one recording, worst first."""
    samples = list(samples)
    if not samples:
        return Trip()
    codes = set()
    for ch in dtc_changes:
        codes |= set(f"{ch.stored} {ch.pending}".split())
    findings = [check_codes(samples, list(dtc_changes))]
    for check in (check_o2_activity, check_o2_fuel_cut, check_fuel_trims, check_coolant, check_charging,
                  check_idle, check_link):
        findings.append(check(samples, codes))
    findings.sort(key=lambda f: ORDER[f.status])
    return Trip(summary(samples, dtc_changes), findings)
