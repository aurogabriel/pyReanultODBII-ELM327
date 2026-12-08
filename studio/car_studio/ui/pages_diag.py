"""Diagnosis pages: Overview (quick test) and Trouble codes."""
from __future__ import annotations

import flet as ft

from car_studio.service import health, obd_info, signals
from car_studio.ui.context import Ctx
from car_studio.ui.widgets import (BREAKPOINTS, HALF_COL, STATUS, StatusChip, Tile, VerdictCard, caption, card,
                                   kv_row, page_title, table_header)

NOT_CONNECTED = "Connect to the car (button at the top right) to read it."


class OverviewPage:
    key = "overview"

    def __init__(self, ctx: Ctx) -> None:
        self.ctx = ctx
        self.verdicts = {k: VerdictCard(name) for k, name in (
            ("codes", "Trouble codes"), ("ready", "Readiness monitors"), ("battery", "Battery / charging"),
            ("trims", "Fuel trims"), ("o2", "O2 sensor (upstream)"), ("coolant", "Engine temperature"))}
        T = Tile
        self.tiles = {
            "speed": T("Speed", "km/h"), "rpm": T("Engine speed", "rpm"), "coolant": T("Coolant", "°C"),
            "load": T("Engine load", "%"), "map": T("Manifold pressure", "kPa"), "iat": T("Intake air", "°C"),
            "stft": T("Short-term trim", "%"), "ltft": T("Long-term trim", "%"), "o2_up": T("O2 upstream", "mV"),
            "o2_down": T("O2 downstream", "mV"), "fuel": T("Fuel system", ""), "battery": T("Battery", "V"),
        }
        self.counters = {k: T(label, unit, col=HALF_COL) for k, label, unit in (
            ("since_clear", "Distance since codes cleared", "km"), ("mil_km", "Distance with MIL on", "km"),
            ("warmups", "Warm-ups since codes cleared", ""))}
        self.hint = caption(NOT_CONNECTED)
        self.root = ft.ListView([
            page_title("Overview", "Quick test of the engine systems"), self.hint,
            ft.ResponsiveRow([v.control for v in self.verdicts.values()], breakpoints=BREAKPOINTS, spacing=8, run_spacing=8),
            ft.Text("Key values", size=14, weight=ft.FontWeight.BOLD),
            ft.ResponsiveRow([t.control for t in self.tiles.values()], breakpoints=BREAKPOINTS, spacing=8, run_spacing=8),
            ft.Text("Counters", size=14, weight=ft.FontWeight.BOLD),
            ft.ResponsiveRow([t.control for t in self.counters.values()], breakpoints=BREAKPOINTS, spacing=8, run_spacing=8),
        ], spacing=10, expand=True)

    def shown(self) -> None:
        pass

    def refresh(self, snap) -> None:
        self.hint.visible = not self.ctx.st.running
        if snap is None:
            return
        v = snap.latest.values if snap.latest else {}
        d = snap.dtc
        self.verdicts["codes"].set(health.codes(d if d.time else None, d.permanent))
        self.verdicts["ready"].set(health.readiness(obd_info.readiness(d.raw_0101)))
        self.verdicts["battery"].set(health.battery(v.get("battery"), v.get("rpm")))
        self.verdicts["trims"].set(health.fuel_trims(v))
        self.verdicts["o2"].set(health.o2_upstream(self.ctx.st.acq.history() if self.ctx.st.acq else []))
        self.verdicts["coolant"].set(health.coolant(v))
        f, t = signals.fmt, self.tiles
        for k in ("speed", "rpm", "coolant", "load", "map", "iat"):
            t[k].set(f(v.get(k)))
        t["stft"].set(f(v.get("stft"), 1))
        t["ltft"].set(f(v.get("ltft"), 1))
        t["o2_up"].set(f(signals.o2_upstream_mv(v)))
        t["o2_down"].set(f(signals.o2_downstream_mv(v)))
        t["battery"].set(f(v.get("battery"), 1))
        fs = v.get("fuel_status")
        t["fuel"].set("—" if fs is None else signals.FUEL_STATUS.get(int(fs), f"0x{int(fs):02X}"))
        t["fuel"].value.size = 15
        raw = snap.ident.raw if snap.ident else {}
        for k, val in (("since_clear", obd_info.word(raw.get("0131"), "31")),
                       ("mil_km", obd_info.word(raw.get("0121"), "21")),
                       ("warmups", obd_info.byte(raw.get("0130"), "30"))):
            self.counters[k].set("—" if val is None else str(val), f"read at {snap.ident.time}" if snap.ident else "")


class CodesPage:
    key = "codes"

    def __init__(self, ctx: Ctx) -> None:
        self.ctx = ctx
        safe = ctx.safe
        self.mil = StatusChip("—", size=16)
        self.read_at = caption("")
        self.btn_read = ft.FilledButton(content="Read codes", icon=ft.Icons.REFRESH,
                                        on_click=safe(lambda e: ctx.st.acq and ctx.st.acq.read_dtcs_now()))
        self.btn_ff = ft.OutlinedButton(content="Read freeze frame", icon=ft.Icons.PHOTO_CAMERA,
                                        on_click=safe(lambda e: ctx.st.acq and ctx.st.acq.read_freeze_frame()))
        self.hint = caption(NOT_CONNECTED)
        self.codes = ft.Column([], spacing=0)
        self.monitors = ft.Column([], spacing=4)
        self.ready_sum = caption("")
        self.ff_title = caption("Not read in this session.")
        self.ff_rows = ft.Column([], spacing=2)
        self.changes = ft.Column([], spacing=4)
        self._sig = None
        self._ff_time = None
        self._n_changes = -1
        codes_table = ft.Column([table_header([("Code", 70), ("Description (SAE generic)", None), ("System", 230),
                                               ("Status", 200)]), self.codes], spacing=0)
        self.root = ft.ListView([
            page_title("Trouble codes", "Stored, pending and permanent codes, readiness and freeze frame"),
            card([ft.Row([self.mil.control, self.read_at], spacing=16, wrap=True),
                  ft.Row([self.btn_read, self.btn_ff], spacing=8, wrap=True), self.hint, codes_table],
                 "Engine ECU"),
            ft.ResponsiveRow([
                card([self.ready_sum, self.monitors], "Readiness monitors", col={"xs": 12, "md": 6, "xl": 6}),
                card([self.ff_title, self.ff_rows], "Freeze frame", col={"xs": 12, "md": 6, "xl": 6}),
            ], breakpoints=BREAKPOINTS, spacing=8, run_spacing=8),
            card([caption("Each change of the lamp or the codes since connecting."), self.changes], "History"),
        ], spacing=10, expand=True)

    def shown(self) -> None:
        self._sig = None

    def refresh(self, snap) -> None:
        running = self.ctx.st.running
        self.btn_read.disabled = self.btn_ff.disabled = not running
        self.hint.visible = not running
        if snap is None:
            return
        d = snap.dtc
        sig = (d.time, d.stored, d.pending, d.permanent, d.raw_0101)
        if sig != self._sig and d.time:
            self._sig = sig
            on = d.mil.startswith("MIL on")
            self.mil.set("MIL ON" if on else "MIL off", "critical" if on else "good", ft.Icons.ENGINEERING)
            self.read_at.value = f"Read at {d.time}"
            status: dict[str, list[str]] = {}
            for kind, text in (("Stored", d.stored), ("Pending", d.pending), ("Permanent", d.permanent)):
                for c in text.split():
                    status.setdefault(c, []).append(kind)
            rows = []
            for c, kinds in sorted(status.items()):
                desc, group = obd_info.describe(c)
                chips = ft.Row([self._kind_chip(k) for k in kinds], spacing=4, width=200)
                rows.append(ft.Container(ft.Row([
                    ft.Text(c, size=14, weight=ft.FontWeight.BOLD, width=70, selectable=True),
                    ft.Text(desc, size=13, expand=True, selectable=True),
                    ft.Text(group, size=12, width=230, color=ft.Colors.ON_SURFACE_VARIANT), chips], spacing=8),
                    padding=ft.Padding.symmetric(horizontal=6, vertical=8),
                    border=ft.Border.only(bottom=ft.BorderSide(1, ft.Colors.OUTLINE_VARIANT))))
            self.codes.controls = rows or [ft.Container(ft.Row([ft.Icon(STATUS["good"][1], color=STATUS["good"][0]),
                                                                ft.Text("No trouble codes", size=13)]),
                                                        padding=ft.Padding.all(8))]
            r = obd_info.readiness(d.raw_0101)
            if r:
                sup = [m for m in r.monitors if m.supported]
                self.ready_sum.value = (f"{sum(m.complete for m in sup)} of {len(sup)} supported monitors complete"
                                        f" · {'spark' if r.spark_ignition else 'compression'} ignition")
                self.monitors.controls = [
                    ft.Row([ft.Icon(STATUS["good" if m.complete else "warning"][1], size=16,
                                    color=STATUS["good" if m.complete else "warning"][0]),
                            ft.Text(m.name, size=13, width=220),
                            ft.Text("Complete" if m.complete else "Incomplete", size=13)], spacing=8)
                    for m in sup] + [caption("Not supported: " + ", ".join(m.name for m in r.monitors if not m.supported))]
        ff = snap.freeze
        if ff and ff.time != self._ff_time:
            self._ff_time = ff.time
            self.ff_title.value = f"Read at {ff.time} · stored by {ff.dtc or 'no freeze frame stored'}"
            rows = []
            for key, val in ff.values.items():
                s = signals.BY_KEY.get(key)
                if not s:
                    continue
                txt = (signals.FUEL_STATUS.get(int(val), f"0x{int(val):02X}") if key == "fuel_status"
                       else f"{signals.fmt(val, s.digits)} {s.unit}")
                rows.append(kv_row(s.label, txt, 200))
            self.ff_rows.controls = rows
        if len(snap.dtc_changes) != self._n_changes:
            self._n_changes = len(snap.dtc_changes)
            self.changes.controls = [ft.Text(
                f"{c.time}  ({c.t_s / 60:.1f} min)   {c.mil}   stored: {c.stored or '-'}   pending: {c.pending or '-'}"
                + (f"   permanent: {c.permanent}" if c.permanent else ""), size=13, selectable=True)
                for c in snap.dtc_changes] or [caption("No change yet.")]

    @staticmethod
    def _kind_chip(kind: str) -> ft.Container:
        color = {"Stored": STATUS["critical"][0], "Permanent": STATUS["critical"][0]}.get(kind, STATUS["warning"][0])
        ink = "#0b0b0b" if kind == "Pending" else "#ffffff"     # palette: dark label on the warning fill
        return ft.Container(ft.Text(kind, size=11, color=ink, weight=ft.FontWeight.BOLD),
                            bgcolor=color, padding=ft.Padding.symmetric(horizontal=8, vertical=2),
                            border_radius=ft.BorderRadius.all(10))
