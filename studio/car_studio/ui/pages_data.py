"""Data pages: recorded Sessions and the diagnostic Report."""
from __future__ import annotations

import asyncio
import functools
import os

import flet as ft

from car_studio import diag
from car_studio.service import charts, metrics, report, sessions
from car_studio.ui.context import Ctx
from car_studio.ui.widgets import BREAKPOINTS, caption, card, page_title, png_uri

SESSION_LIST_MAX = 200


def recording_items(ctx: Ctx, on_open) -> list[ft.Control]:
    """Clickable list of the recordings, newest first; on_open(info, e) runs on click."""
    items = sessions.list_sessions()[:SESSION_LIST_MAX]
    return [ft.Container(
        ft.Column([ft.Text(i.title, size=13), caption(f"{i.size_kb:.0f} kB" + ("  ·  car_data" if i.committed else ""))],
                  spacing=0),
        padding=ft.Padding.symmetric(horizontal=8, vertical=6), border_radius=ft.BorderRadius.all(6),
        on_click=ctx.safe(functools.partial(on_open, i))) for i in items] or [caption("No recordings yet.")]


class SessionsPage:
    key = "sessions"

    def __init__(self, ctx: Ctx) -> None:
        self.ctx = ctx
        self.list = ft.ListView([], spacing=2, expand=True)
        self.title = ft.Text("Choose a recording", size=16, weight=ft.FontWeight.BOLD)
        self.metrics = ft.Column([], spacing=10)
        self.chart = ft.Image(src=None, fit=ft.BoxFit.CONTAIN, visible=False)
        self.busy = ft.ProgressRing(width=18, height=18, visible=False)
        self.btn_report = ft.OutlinedButton(content="Report from this recording", icon=ft.Icons.DESCRIPTION,
                                            visible=False, on_click=ctx.safe(lambda e: ctx.go("report")))
        self.btn_trip = ft.OutlinedButton(content="Analyse this trip", icon=ft.Icons.ROUTE,
                                          visible=False, on_click=ctx.safe(lambda e: ctx.go("trip")))
        left = ft.Container(ft.Column([ft.Row([ft.Text("Recordings", size=14, weight=ft.FontWeight.BOLD),
                                               ft.IconButton(icon=ft.Icons.REFRESH, tooltip="Refresh",
                                                             on_click=ctx.safe(lambda e: self._fill()))]),
                                       self.list], spacing=4), width=300)
        right = ft.ListView([page_title("Sessions", "Recordings made here or with live_logger"),
                             ft.Row([self.title, self.busy, self.btn_trip, self.btn_report], spacing=10, wrap=True),
                             self.metrics, self.chart], spacing=10, expand=True)
        self.root = ft.Row([left, ft.VerticalDivider(width=1), right], expand=True,
                           vertical_alignment=ft.CrossAxisAlignment.STRETCH)
        self._filled = False

    def shown(self) -> None:
        if not self._filled:
            self._fill()

    def refresh(self, snap) -> None:
        pass

    def _fill(self) -> None:
        self._filled = True
        self.list.controls = recording_items(self.ctx, self._open)
        try:
            self.list.update()
        except Exception:  # noqa: BLE001 - not on the page yet; the page switch updates it
            pass

    async def _open(self, info, e=None) -> None:
        self.title.value = info.title
        self.busy.visible = True
        self.metrics.controls, self.chart.visible = [], False
        self.ctx.page.update()
        try:
            samples, changes = await asyncio.to_thread(sessions.load, info.path, self.ctx.st.decoder)
            ms = metrics.compute(samples, changes)
            png = await asyncio.to_thread(charts.render, tuple(charts.PANELS), samples, None, 1100, 160, changes)
        finally:
            self.busy.visible = False
        self.ctx.st.session = (info, samples, changes)
        self.btn_report.visible = self.btn_trip.visible = True
        groups: dict[str, list] = {}
        for m in ms:
            groups.setdefault(m.group, []).append(m)
        cards = []
        for g, items in groups.items():
            rows = [ft.Row([ft.Text(m.label, size=13, width=230), ft.Text(m.value, size=13, weight=ft.FontWeight.BOLD,
                                                                          selectable=True, expand=True)], spacing=8)
                    for m in items]
            rows += [caption(f"{m.label}: {m.note}") for m in items if m.note]
            cards.append(card(rows, g, col={"xs": 12, "md": 6, "xl": 4}))
        self.metrics.controls = [ft.ResponsiveRow(cards, breakpoints=BREAKPOINTS, spacing=8, run_spacing=8),
                                 caption(str(info.path))]
        self.chart.src = png_uri(png)
        self.chart.visible = png is not None
        self.ctx.page.update()


class ReportPage:
    key = "report"

    def __init__(self, ctx: Ctx) -> None:
        self.ctx = ctx
        self.plate = ft.TextField(width=160, dense=True)
        self.odo = ft.TextField(width=160, dense=True, keyboard_type=ft.KeyboardType.NUMBER)
        self.tech = ft.TextField(width=240, dense=True)
        self.notes = ft.TextField(multiline=True, min_lines=4, max_lines=10, dense=True)
        self.source = ft.RadioGroup(value="live", content=ft.Column([
            ft.Radio(value="live", label="Current connection"),
            ft.Radio(value="session", label="Recording opened in Sessions")], spacing=0))
        self.source_note = caption("")
        self.btn = ft.FilledButton(content="Generate report", icon=ft.Icons.DESCRIPTION, on_click=ctx.safe(self.generate))
        self.busy = ft.ProgressRing(width=18, height=18, visible=False)
        self.last = caption("")
        self.btn_open = ft.OutlinedButton(content="Open", icon=ft.Icons.OPEN_IN_NEW, visible=False,
                                          on_click=ctx.safe(lambda e: self._open_file()))
        self._path = None
        self.root = ft.ListView([
            page_title("Report", "Printable diagnostic report (opens in the browser; print to PDF from there)"),
            ft.ResponsiveRow([
                card([ft.Row([ft.Column([caption("Plate"), self.plate], spacing=2),
                              ft.Column([caption("Odometer (km)"), self.odo], spacing=2),
                              ft.Column([caption("Technician"), self.tech], spacing=2)], spacing=16, wrap=True),
                      caption("Notes for the customer"), self.notes], "Job", col={"xs": 12, "md": 12, "xl": 7}),
                card([self.source, self.source_note], "Data", col={"xs": 12, "md": 12, "xl": 5}),
            ], breakpoints=BREAKPOINTS, spacing=8, run_spacing=8),
            card([ft.Row([self.btn, self.busy, self.btn_open], spacing=10, wrap=True), self.last]),
        ], spacing=10, expand=True)

    def shown(self) -> None:
        if self.ctx.st.session and not self.ctx.st.running:
            self.source.value = "session"

    def refresh(self, snap) -> None:
        s = self.ctx.st.session
        live = f"{snap.cycles} cycles" if snap else "not connected"
        self.source_note.value = (f"Current connection: {live}. "
                                  f"Opened recording: {s[0].title if s else 'none'}.")

    def _open_file(self) -> None:
        if self._path:
            os.startfile(self._path)  # noqa: S606 - local file we just wrote

    async def generate(self, e) -> None:
        st = self.ctx.st
        d = report.ReportData(plate=self.plate.value or "", odometer_km=self.odo.value or "",
                              technician=self.tech.value or "", notes=self.notes.value or "", decoder=st.decoder)
        if self.source.value == "session":
            if not st.session:
                self.ctx.notify("Open a recording in Sessions first.")
                return
            info, samples, changes = st.session
            d.session_file = str(info.path)
            d.dtc = changes[-1] if changes else None
            if samples:
                d.latest = samples[-1].values
                for s in samples:
                    for k, x in s.values.items():
                        lo, hi = d.stats.get(k, (x, x))
                        d.stats[k] = (min(lo, x), max(hi, x))
        else:
            if not st.acq:
                self.ctx.notify("Connect to the car first, or use an opened recording.")
                return
            snap = st.acq.snapshot()
            samples, changes = st.acq.history(), snap.dtc_changes
            d.dtc = snap.dtc if snap.dtc.time else None
            d.freeze, d.ident, d.stats = snap.freeze, snap.ident, snap.stats
            d.latest = snap.latest.values if snap.latest else {}
            d.session_file = snap.csv_path
        self.busy.visible, self.btn.disabled = True, True
        self.ctx.page.update()
        try:
            d.metrics = metrics.compute(samples, changes)
            d.chart_png = await asyncio.to_thread(charts.render, ("o2", "trims", "speed", "rpm", "temps", "battery"),
                                                  samples, None, 1000, 150, changes)
            path = await asyncio.to_thread(report.save, d)
        finally:
            self.busy.visible, self.btn.disabled = False, False
        self._path = path
        diag.log(f"report saved {path}")
        self.last.value = f"Saved {path}"
        self.btn_open.visible = True
        self.ctx.page.update()
        self._open_file()
