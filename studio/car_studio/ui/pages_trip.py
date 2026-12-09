"""Trip analysis: checks a recorded trip, system by system, for faults the ECU may flag next."""
from __future__ import annotations

import asyncio

import flet as ft

from car_studio.service import charts, sessions, trip
from car_studio.ui.context import Ctx
from car_studio.ui.pages_data import recording_items
from car_studio.ui.widgets import BREAKPOINTS, STATUS, StatusChip, caption, card, kv_row, page_title, png_uri

OVERVIEW_PANELS = ("o2", "trims", "speed", "rpm", "temps", "battery")
VERDICT = {"good": "No problem found", "warning": "Something to check", "critical": "Fault likely",
           "unknown": "Not enough data to judge"}
HOW_TO_RECORD = ("For a complete analysis, record a trip that has: a cold start until the fan cycles "
                 "(about 90 °C), 5 minutes of idle with the engine warm, steady road driving at 60–100 km/h, "
                 "and a few decelerations in gear from 60 km/h without braking.")


class TripPage:
    key = "trip"

    def __init__(self, ctx: Ctx) -> None:
        self.ctx = ctx
        safe = ctx.safe
        self.list = ft.ListView([], spacing=2, expand=True)
        self.btn_live = ft.OutlinedButton(content="Analyse current recording", icon=ft.Icons.FIBER_MANUAL_RECORD,
                                          on_click=safe(self.on_live), visible=False)
        self.title = ft.Text("Choose a recording", size=16, weight=ft.FontWeight.BOLD)
        self.overall = StatusChip("—", size=14)
        self.busy = ft.ProgressRing(width=18, height=18, visible=False)
        self.summary = ft.Column([], spacing=4)
        self.findings = ft.Column([], spacing=8)
        self.chart_title = caption("")
        self.btn_all = ft.TextButton(content="Show every finding", icon=ft.Icons.LAYERS,
                                     on_click=safe(self.on_show_all), visible=False)
        self.chart = ft.Image(src=None, fit=ft.BoxFit.CONTAIN, visible=False)
        self.path = caption("")
        left = ft.Container(ft.Column([ft.Row([ft.Text("Recordings", size=14, weight=ft.FontWeight.BOLD),
                                               ft.IconButton(icon=ft.Icons.REFRESH, tooltip="Refresh",
                                                             on_click=safe(lambda e: self._fill()))]),
                                       self.btn_live, self.list], spacing=4), width=300)
        right = ft.ListView([
            page_title("Trip analysis", "Checks a recorded trip, system by system, for faults the ECU may flag next"),
            ft.Row([self.title, self.overall.control, self.busy], spacing=12, wrap=True,
                   vertical_alignment=ft.CrossAxisAlignment.CENTER),
            ft.ResponsiveRow([
                card([self.summary], "Trip", col={"xs": 12, "md": 12, "xl": 4}),
                card([caption(HOW_TO_RECORD),
                      caption("Limits are workshop rules of thumb set to warn before the ECU's own tests; "
                              "they are not the V42's calibrated limits.")],
                     "Reading the result", col={"xs": 12, "md": 12, "xl": 8}),
            ], breakpoints=BREAKPOINTS, spacing=8, run_spacing=8),
            self.findings,
            card([ft.Row([self.chart_title, self.btn_all], spacing=8, wrap=True), self.chart], "Where it happened"),
            self.path,
        ], spacing=10, expand=True)
        self.root = ft.Row([left, ft.VerticalDivider(width=1), right], expand=True,
                           vertical_alignment=ft.CrossAxisAlignment.STRETCH)
        self._filled = False
        self._shown_session = None
        self._data = None             # (samples, dtc changes, Trip)

    # ---- page protocol ----
    def shown(self) -> None:
        if not self._filled:
            self._fill()
        s = self.ctx.st.session                     # a recording opened in Sessions comes here too
        if s and s[0] is not self._shown_session:
            self._shown_session = s[0]
            self.ctx.page.run_task(self._analyse, s[0].title, s[1], s[2], str(s[0].path))

    def refresh(self, snap) -> None:
        self.btn_live.visible = self.ctx.st.running

    def _fill(self) -> None:
        self._filled = True
        self.list.controls = recording_items(self.ctx, self._open)

    # ---- sources ----
    async def _open(self, info, e=None) -> None:
        self._start(info.title)
        samples, changes = await asyncio.to_thread(sessions.load, info.path, self.ctx.st.decoder)
        self._shown_session = info
        await self._analyse(info.title, samples, changes, str(info.path))

    async def on_live(self, e=None) -> None:
        acq = self.ctx.st.acq
        if not acq:
            return
        snap = acq.snapshot()
        self._start("Current recording")
        await self._analyse(f"Current recording ({snap.cycles} cycles)", acq.history(), snap.dtc_changes,
                            str(snap.csv_path or ""))

    def _start(self, title: str) -> None:
        self.title.value = title
        self.busy.visible = True
        self.overall.set("Analysing...", "unknown")
        self.findings.controls, self.summary.controls, self.chart.visible = [], [], False
        self.ctx.page.update()

    async def _analyse(self, title: str, samples, changes, path: str) -> None:
        self.title.value = title
        self.busy.visible = True
        try:
            result = await asyncio.to_thread(trip.analyse, samples, changes)
        finally:
            self.busy.visible = False
        self._data = (samples, changes, result)
        self.overall.set(VERDICT[result.status], result.status)
        self.summary.controls = [kv_row(k, v, 200) for k, v in result.summary] or [caption("Empty recording.")]
        self.findings.controls = [self._finding_card(f) for f in result.findings]
        self.path.value = path
        self.ctx.page.update()
        await self.on_show_all()

    # ---- findings ----
    def _finding_card(self, f: trip.Finding) -> ft.Card:
        color, _, word = STATUS[f.status]
        chip = StatusChip(word, f.status, size=13)
        lines: list[ft.Control] = [ft.Row([caption(f.system), chip.control], spacing=10, wrap=True,
                                          vertical_alignment=ft.CrossAxisAlignment.CENTER),
                                   ft.Text(f.title, size=14, weight=ft.FontWeight.BOLD, selectable=True)]
        if f.evidence:
            lines.append(ft.Text(f.evidence, size=12, selectable=True))
        if f.could_set and f.status != "good":
            lines.append(caption("Could set: " + " · ".join(f.code_lines())))
        if f.advice:
            lines.append(ft.Text("What to check: " + f.advice, size=12, selectable=True))
        actions = []
        if f.panels and f.status != "unknown":
            label = f"Show on chart ({len(f.episodes)})" if f.episodes else "Show on chart"
            actions.append(ft.TextButton(content=label, icon=ft.Icons.SHOW_CHART,
                                         on_click=self.ctx.safe(lambda e, x=f: self.on_show(x))))
        bar = ft.Container(width=4, bgcolor=color, border_radius=ft.BorderRadius.all(2))
        body = ft.Column(lines + ([ft.Row(actions)] if actions else []), spacing=4, expand=True)
        return ft.Card(content=ft.Container(ft.Row([bar, body], spacing=10,
                                                   vertical_alignment=ft.CrossAxisAlignment.STRETCH),
                                            padding=ft.Padding.all(12)))

    @staticmethod
    def _spans(findings, labels: bool = True) -> list[tuple]:
        return [(ep.t0, ep.t1, f.status, (ep.note or f.system) if labels else "") for f in findings
                if f.status in ("warning", "critical") and f.system != trip.LINK_SYSTEM for ep in f.episodes]

    async def on_show(self, f: trip.Finding) -> None:
        await self._render(f.panels or OVERVIEW_PANELS, self._spans([f]) if f.status != "good" else [],
                           f"{f.system}: {f.title}")
        self.btn_all.visible = True
        self.ctx.page.update()

    async def on_show_all(self, e=None) -> None:
        if not self._data:
            return
        found = [f for f in self._data[2].findings if f.status in ("warning", "critical")]
        panels = list(dict.fromkeys(p for f in found for p in f.panels if p in charts.PANELS)) or list(OVERVIEW_PANELS)
        # one level shaded, unlabelled: every warning at once covers the chart and says nothing
        level = "critical" if any(f.status == "critical" and f.episodes for f in found) else "warning"
        spans = self._spans([f for f in found if f.status == level], labels=False)
        await self._render(panels, spans,
                           (f"Shaded: {len(spans)} {'fault' if level == 'critical' else 'warning'} stretches. "
                            "Use Show on chart on a finding to see its own.") if spans else "No stretch flagged")
        self.btn_all.visible = False
        self.ctx.page.update()

    async def _render(self, panels, spans, label: str) -> None:
        if not self._data:
            return
        samples, changes, _ = self._data
        png = await asyncio.to_thread(charts.render, tuple(panels), samples, None, 1100, 150, changes, spans)
        self.chart.src = png_uri(png)
        self.chart.visible = png is not None
        self.chart_title.value = label if png else "No data to draw"
