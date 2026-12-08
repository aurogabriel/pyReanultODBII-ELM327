"""Live data list (scanner style: value, min, max, pick to graph) and Graphs."""
from __future__ import annotations

import asyncio
import time

import flet as ft

from car_studio.service import charts, signals
from car_studio.ui.context import MAX_GRAPH_PARAMS, Ctx
from car_studio.ui.widgets import BREAKPOINTS, caption, card, page_title, png_uri, table_header

WINDOWS = {"1 min": 60, "2 min": 120, "10 min": 600, "30 min": 1800, "All": None}
CHART_MIN_INTERVAL_S = 2.0
BOX_COL = {"xs": 6, "md": 4, "xl": 2}     # 2 / 3 / 6 per line


def _text(key: str, v: float | None) -> str:
    if v is None:
        return "—"
    if key == "fuel_status":
        return signals.FUEL_STATUS.get(int(v), f"0x{int(v):02X}")
    sig = signals.BY_KEY.get(key)
    if sig:
        return signals.fmt(v, sig.digits)
    return f"{v:.4g}"


class LiveDataPage:
    key = "live"

    def __init__(self, ctx: Ctx) -> None:
        self.ctx = ctx
        safe = ctx.safe
        self.search = ft.TextField(hint_text="Search parameter", width=280, dense=True, prefix_icon=ft.Icons.SEARCH,
                                   on_change=safe(lambda e: self._filter()))
        self.count = caption("")
        self.btn_graph = ft.FilledButton(content="Graph selected", icon=ft.Icons.SHOW_CHART,
                                         on_click=safe(lambda e: ctx.go("graphs")))
        self.btn_clear = ft.TextButton(content="Clear selection", on_click=safe(self._clear))
        self.hint = caption("Connect to the car to see live values.")
        self.rows: dict[str, tuple] = {}         # key -> (row, checkbox, value, min, max)
        self.body = ft.Column([], spacing=0)
        self.root = ft.ListView([
            page_title("Live data", "Every parameter read each cycle, with its minimum and maximum since connecting"),
            card([ft.Row([self.search, self.btn_graph, self.btn_clear, self.count], spacing=10, wrap=True),
                  self.hint,
                  table_header([("Graph", 50), ("Parameter", None), ("Value", 150), ("Min", 90), ("Max", 90),
                                ("Unit", 60), ("Source", 70)]),
                  self.body]),
        ], spacing=10, expand=True)
        self._cycle = -1

    def shown(self) -> None:
        self._cycle = -1
        self._sync_checks()

    def _clear(self, e) -> None:
        self.ctx.st.clear_graph()
        self._sync_checks()

    def _sync_checks(self) -> None:
        sel = self.ctx.st.graph_keys
        for key, (_, cb, *_rest) in self.rows.items():
            cb.value = key in sel
        self.count.value = f"{len(sel)} of {MAX_GRAPH_PARAMS} selected for graphing"
        self.btn_graph.disabled = not sel

    def _toggle(self, key: str, cb: ft.Checkbox) -> None:
        refused = self.ctx.st.toggle_graph(key, bool(cb.value))
        if refused:
            self.ctx.notify(refused)
        self._sync_checks()

    def _filter(self) -> None:
        q = (self.search.value or "").strip().lower()
        for row, *_ in self.rows.values():
            row.visible = not q or q in row.data

    def _row(self, key: str):
        name, unit = self.ctx.st.param_label(key)
        source = "OBD" if key in signals.BY_KEY and key != "battery" else ("Adapter" if key == "battery" else "V42")
        cb = ft.Checkbox(value=key in self.ctx.st.graph_keys, width=50)
        cb.on_change = self.ctx.safe(lambda e, k=key, c=cb: self._toggle(k, c))
        val = ft.Text("—", size=14, width=150, weight=ft.FontWeight.BOLD, selectable=True)
        lo = ft.Text("", size=12, width=90, color=ft.Colors.ON_SURFACE_VARIANT)
        hi = ft.Text("", size=12, width=90, color=ft.Colors.ON_SURFACE_VARIANT)
        row = ft.Container(ft.Row([cb, ft.Text(name, size=13, expand=True), val, lo, hi,
                                   ft.Text(unit, size=12, width=60), caption(source, width=70)],
                                  spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER),
                           padding=ft.Padding.symmetric(horizontal=6, vertical=2),
                           border=ft.Border.only(bottom=ft.BorderSide(1, ft.Colors.OUTLINE_VARIANT)),
                           data=f"{name} {key}".lower())
        self.rows[key] = (row, cb, val, lo, hi)
        self.body.controls.append(row)
        return self.rows[key]

    def refresh(self, snap) -> None:
        self.hint.visible = not self.ctx.st.running and not self.rows
        if snap is None or snap.latest is None or snap.cycles == self._cycle:
            return
        self._cycle = snap.cycles
        n0 = len(self.rows)
        order = [s.key for s in signals.OBD + [signals.BATTERY]]
        keys = [k for k in order if k in snap.latest.values] + sorted(k for k in snap.latest.values if k not in order)
        for k in keys:
            _, _, val, lo, hi = self.rows.get(k) or self._row(k)
            val.value = _text(k, snap.latest.values.get(k))
            mm = snap.stats.get(k)
            if mm and k != "fuel_status":
                lo.value, hi.value = _text(k, mm[0]), _text(k, mm[1])
        if len(self.rows) != n0:
            self._filter()
            self._sync_checks()


class GraphsPage:
    key = "graphs"

    def __init__(self, ctx: Ctx) -> None:
        self.ctx = ctx
        safe = ctx.safe
        self.window = ft.Dropdown(value="10 min", width=120, dense=True,
                                  options=[ft.DropdownOption(key=k, text=k) for k in WINDOWS],
                                  on_select=safe(lambda e: self._dirty()))
        self.pause = ft.Switch(label="Pause", value=False, on_change=safe(lambda e: self._dirty()))
        self.boxes = {k: ft.Checkbox(label=p.title, value=k in charts.LIVE_DEFAULT,
                                     on_change=safe(lambda e: self._dirty()))
                      for k, p in charts.PANELS.items()}
        self.selected = caption("")
        self.chart = ft.Image(src=None, fit=ft.BoxFit.CONTAIN, gapless_playback=True, visible=False)
        self.note = caption("Graphs appear after the first cycles.")
        self.root = ft.ListView([
            page_title("Graphs", "Preset groups plus the parameters picked in Live data"),
            card([ft.Row([ft.Column([caption("Time window"), self.window], spacing=2),
                          ft.Column([caption(""), self.pause], spacing=2)], spacing=20, wrap=True),
                  caption("Preset groups"),
                  # a grid, not Row(wrap): each checkbox takes a whole Wrap line in Flet 0.85
                  ft.ResponsiveRow([ft.Container(b, col=BOX_COL) for b in self.boxes.values()],
                                   breakpoints=BREAKPOINTS, spacing=4, run_spacing=0),
                  self.selected]),
            card([self.note, self.chart]),
        ], spacing=10, expand=True)
        self._key = None
        self._last = 0.0
        self._busy = False

    def shown(self) -> None:
        self._dirty()

    def _dirty(self) -> None:
        self._key = None

    def refresh(self, snap) -> None:
        sel = self.ctx.st.graph_keys
        self.selected.value = ("Selected parameters: " + ", ".join(self.ctx.st.param_label(k)[0] for k in sel)
                               if sel else "No parameter selected in Live data.")

    async def render(self) -> None:
        acq = self.ctx.st.acq
        if acq is None or self._busy or self.pause.value:
            return
        snap = acq.snapshot()
        presets = [k for k, b in self.boxes.items() if b.value]
        params = [charts.panel_for(k, *self.ctx.st.param_label(k)) for k in self.ctx.st.graph_keys]
        win = WINDOWS.get(self.window.value or "10 min")
        key = (snap.cycles, tuple(presets), tuple(self.ctx.st.graph_keys), win, len(snap.dtc_changes))
        if key == self._key or time.monotonic() - self._last < CHART_MIN_INTERVAL_S:
            return
        self._busy = True
        try:
            png = await asyncio.to_thread(charts.render, presets + params, acq.history(), win, 1100, 170,
                                          snap.dtc_changes)
        finally:
            self._busy = False
        self._key, self._last = key, time.monotonic()
        self.chart.src = png_uri(png)
        self.chart.visible = png is not None
        self.note.visible = png is None
        self.chart.update()
        self.note.update()
