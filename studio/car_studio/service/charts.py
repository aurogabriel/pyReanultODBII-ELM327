"""Time-series charts as PNG bytes (matplotlib Agg, serialized).

One unit per panel: measures of different scale go in stacked panels sharing the time axis,
never on a second y axis. Series colours follow the validated default categorical palette in
fixed slot order (blue, orange, aqua, yellow), so a series keeps its colour in every render.
"""
from __future__ import annotations

import io
from dataclasses import dataclass, field
from typing import Callable

from car_studio.mpl_setup import pyplot, serialized
from car_studio.service import signals

# Validated reference palette, light surface (dataviz references/palette.md)
SLOTS = ["#257de0", "#f47230", "#00b894", "#f2a600"]
INK, INK_2, GRID, SURFACE = "#191919", "#666666", "#e7e7e7", "#ffffff"
CRITICAL = "#dc3c3d"          # status colour: DTC changes only, always with a text label
SPAN_TINT = {"critical": ("#dc3c3d", 0.14), "warning": ("#fbb315", 0.24)}   # trip findings, labelled
SPAN_LABELS_MAX = 8


@dataclass(frozen=True)
class Series:
    label: str
    get: Callable[[dict], float | None]


@dataclass(frozen=True)
class Panel:
    key: str
    title: str
    unit: str
    series: tuple
    hlines: tuple = field(default_factory=tuple)    # (y, label)


def _k(key: str):
    return lambda v: v.get(key)


PANELS: dict[str, Panel] = {p.key: p for p in [
    Panel("o2", "O2 sensors", "mV", (Series("Upstream", signals.o2_upstream_mv),
                                     Series("Downstream", signals.o2_downstream_mv)), ((450, "450 mV"),)),
    Panel("trims", "Fuel trims", "%", (Series("Short-term", _k("stft")), Series("Long-term", _k("ltft"))),
          ((0, ""),)),
    Panel("speed", "Vehicle speed", "km/h", (Series("Speed", _k("speed")),)),
    Panel("rpm", "Engine speed", "rpm", (Series("RPM", _k("rpm")),)),
    Panel("load", "Load and throttle", "%", (Series("Load", _k("load")), Series("Throttle", _k("throttle")))),
    Panel("map", "Manifold pressure", "kPa", (Series("MAP", _k("map")),)),
    Panel("temps", "Temperatures", "°C", (Series("Coolant", _k("coolant")), Series("Intake air", _k("iat")))),
    Panel("heater", "O2 upstream heater", "% PWM", (Series("Heater PWM", _k("22244B")),)),
    Panel("inj", "Injection time", "µs", tuple(Series(f"Cyl {i}", _k(f"22285{3 + i}")) for i in range(1, 5))),
    Panel("battery", "Battery", "V", (Series("Battery", _k("battery")),)),
]}

LIVE_DEFAULT = ("o2", "trims", "speed", "rpm", "temps", "heater")


def panel_for(key: str, label: str, unit: str) -> Panel:
    """One parameter, its own panel (chosen in the Live data list)."""
    return Panel(f"param:{key}", label, unit or "-", (Series(label, _k(key)),))


def _points(samples, get, t_from):
    xs, ys = [], []
    for s in samples:
        if s.t_s < t_from:
            continue
        v = get(s.values)
        if v is not None:
            xs.append(s.t_s / 60)
            ys.append(v)
    return xs, ys


@serialized
def render(panel_keys, samples, window_s: float | None = None, width_px: int = 1100,
           panel_px: int = 170, dtc_changes=(), spans=()) -> bytes | None:
    """PNG of the chosen panels (PANELS keys or Panel objects) over the last window_s seconds.

    spans: (t0_s, t1_s, status, label) stretches to shade (trip findings), labelled on top.
    Panels with no data are left out; None when nothing has data."""
    if not samples:
        return None
    t_from = samples[-1].t_s - window_s if window_s else samples[0].t_s
    spans = [sp for sp in spans if sp[1] >= t_from]
    data = []
    for k in panel_keys:
        p = PANELS.get(k) if isinstance(k, str) else k
        if not p:
            continue
        lines = [(s.label, *_points(samples, s.get, t_from)) for s in p.series]
        lines = [ln for ln in lines if ln[1]]
        if lines:
            data.append((p, lines))
    if not data:
        return None
    plt = pyplot()
    dpi = 100
    fig, axes = plt.subplots(len(data), 1, sharex=True, squeeze=False,
                             figsize=(width_px / dpi, (panel_px * len(data) + 40) / dpi), dpi=dpi)
    try:
        fig.patch.set_facecolor(SURFACE)
        marks = [(s.t_s / 60, s.mark) for s in samples if s.mark and s.t_s >= t_from]
        changes = [(c.t_s / 60, c.stored or c.pending or "no codes") for c in dtc_changes if c.t_s >= t_from]
        for ax, (p, lines) in zip(axes[:, 0], data):
            ax.set_facecolor(SURFACE)
            for i, (label, xs, ys) in enumerate(lines):
                ax.plot(xs, ys, color=SLOTS[i % len(SLOTS)], linewidth=1.5, label=label,
                        marker="o" if len(xs) < 3 else None, markersize=3)
            for y, lab in p.hlines:
                ax.axhline(y, color=INK_2, linewidth=0.8, linestyle="--")
                if lab:
                    ax.annotate(lab, (1, y), xycoords=("axes fraction", "data"), xytext=(-4, 2),
                                textcoords="offset points", ha="right", va="bottom", fontsize=7, color=INK_2)
            for x, m in marks:
                ax.axvline(x, color=INK_2, linewidth=0.8, linestyle=":")
            for x, _ in changes:
                ax.axvline(x, color=CRITICAL, linewidth=1.0)
            for t0, t1, status, _ in spans:
                color, alpha = SPAN_TINT.get(status, (INK_2, 0.12))
                if t1 > t0:
                    ax.axvspan(t0 / 60, t1 / 60, color=color, alpha=alpha, linewidth=0)
                else:
                    ax.axvline(t0 / 60, color=color, linewidth=1.2)
            ax.set_title(f"{p.title} ({p.unit})", loc="left", fontsize=9, color=INK, pad=3)
            ax.grid(True, color=GRID, linewidth=0.6)
            ax.tick_params(colors=INK_2, labelsize=8, length=0)
            for side in ("top", "right"):
                ax.spines[side].set_visible(False)
            for side in ("left", "bottom"):
                ax.spines[side].set_color(GRID)
            if len(lines) >= 2:
                # above the plot, right of the title: never on top of the data
                ax.legend(loc="lower right", bbox_to_anchor=(1, 1), borderaxespad=0.2, fontsize=7,
                          frameon=False, ncol=len(lines), labelcolor=INK_2, handlelength=1.5)
        top = axes[0, 0]
        for x, m in marks:
            top.annotate(m, (x, 1), xycoords=("data", "axes fraction"), xytext=(2, -10),
                         textcoords="offset points", fontsize=7, color=INK_2)
        for i, (x, txt) in enumerate(changes):
            if i == 0 and txt == "no codes" and dtc_changes and dtc_changes[0].t_s >= t_from:
                continue          # the first read is a starting point, not a change; its label hid the title
            top.annotate(f"DTC: {txt}", (x, 1), xycoords=("data", "axes fraction"), xytext=(2, 2),
                         textcoords="offset points", fontsize=7, color=INK)
        for t0, _t1, _status, label in list(spans)[:SPAN_LABELS_MAX]:
            if label:
                top.annotate(label, (t0 / 60, 1), xycoords=("data", "axes fraction"), xytext=(3, -11),
                             textcoords="offset points", fontsize=7, color=INK,
                             bbox={"boxstyle": "round,pad=0.2", "fc": SURFACE, "ec": "none", "alpha": 0.85})
        axes[-1, 0].set_xlabel("minutes since start", fontsize=8, color=INK_2)
        fig.tight_layout(pad=0.6, h_pad=0.8)
        buf = io.BytesIO()
        fig.savefig(buf, format="png", facecolor=SURFACE)
        return buf.getvalue()
    finally:
        plt.close(fig)
