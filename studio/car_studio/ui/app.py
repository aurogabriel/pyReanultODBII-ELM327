"""Car Studio window: workshop-tool layout.

  header      vehicle / ECU · connection · battery · MIL · codes · recording · Connect, Mark
  sidebar     logo + functions grouped (Diagnosis / ECU / Data / System)
  page        the selected function
  status bar  protocol · adapter · cycle · recording file

Threading model (the WaterMeter studios' lessons, applied by construction):
  * the recorder thread (service/acquisition.py) owns the serial port and never touches UI;
  * background threads (DDT load, port search, file copy) only store plain results;
  * ONE async tick on Flet's own loop (page.run_task, so the page context is right) reads
    snapshots, updates texts in place and page.update()s; no thread ever schedules UI code;
  * chart rendering runs in asyncio.to_thread under the matplotlib lock, never on the loop;
  * each tick beats the freeze watchdog (diag.beat): a stalled loop dumps every stack.
"""
from __future__ import annotations

import asyncio
import functools
import inspect
import threading

import flet as ft

from car_studio import diag, paths
from car_studio.service import obd_info, report
from car_studio.service.acquisition import AcqConfig, Acquisition
from car_studio.ui.context import AppState, Ctx
from car_studio.ui.pages_data import ReportPage, SessionsPage
from car_studio.ui.pages_diag import CodesPage, OverviewPage
from car_studio.ui.pages_ecu import AllValuesPage, IdentPage
from car_studio.ui.pages_live import GraphsPage, LiveDataPage
from car_studio.ui.pages_system import ConnectionPage
from car_studio.ui.pages_trip import TripPage
from car_studio.ui.widgets import HEADER_BG, HEADER_INK, HEADER_INK_2, LOGO_BG, StatusChip

TICK_S = 1.0
PROTOCOL = "ISO 15765-4 CAN 11 bit 500 kbit/s"

# run.py calls these before os._exit (stop the recorder so the CSV ends on a whole row)
shutdown_hooks: list = []

NAV = [
    ("DIAGNOSIS", [("overview", "Overview", ft.Icons.DASHBOARD), ("codes", "Trouble codes", ft.Icons.WARNING_AMBER),
                   ("live", "Live data", ft.Icons.LIST_ALT), ("graphs", "Graphs", ft.Icons.SHOW_CHART)]),
    ("ECU", [("ident", "Identification", ft.Icons.BADGE), ("values", "All values", ft.Icons.MEMORY)]),
    ("DATA", [("sessions", "Sessions", ft.Icons.FOLDER_OPEN), ("trip", "Trip analysis", ft.Icons.ROUTE),
              ("report", "Report", ft.Icons.DESCRIPTION)]),
    ("SYSTEM", [("connection", "Connection", ft.Icons.BLUETOOTH)]),
]


def _elapsed(s: float) -> str:
    s = int(s)
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}"


def main(page: ft.Page) -> None:
    page.title = "Car Studio"
    page.theme_mode = ft.ThemeMode.LIGHT
    page.theme = ft.Theme(color_scheme_seed="#257de0")
    page.padding = 0
    page.spacing = 0
    try:
        page.window.icon = str(paths.ROOT / "studio" / "assets" / "logo.ico")
        page.window.min_width, page.window.min_height = 1000, 640
        page.window.maximized = True
    except Exception:  # noqa: BLE001 - cosmetic
        pass
    st = AppState()
    threading.Thread(target=st.load_decoder, name="ddt-load", daemon=True).start()
    shutdown_hooks.append(lambda: st.acq.stop(5.0) if st.acq else None)

    def notify(text: str) -> None:
        try:
            page.show_dialog(ft.SnackBar(ft.Text(text)))
        except Exception:  # noqa: BLE001
            diag.log(f"notify failed: {text}")

    def safe(fn):
        """Event handlers: log and tell, never leave Flet's red error screen."""
        if inspect.iscoroutinefunction(fn):
            @functools.wraps(fn)
            async def wrapper(e=None):
                try:
                    await fn(e)
                except Exception as exc:  # noqa: BLE001
                    diag.log_exception(f"handler {getattr(fn, '__name__', fn)}", exc)
                    notify(f"Error: {exc}")
        else:
            @functools.wraps(fn)
            def wrapper(e=None):
                try:
                    fn(e)
                except Exception as exc:  # noqa: BLE001
                    diag.log_exception(f"handler {getattr(fn, '__name__', fn)}", exc)
                    notify(f"Error: {exc}")
        return wrapper

    ctx = Ctx(page, st, safe, notify)
    pages = {p.key: p for p in (OverviewPage(ctx), CodesPage(ctx), LiveDataPage(ctx), GraphsPage(ctx),
                                IdentPage(ctx), AllValuesPage(ctx), SessionsPage(ctx), TripPage(ctx), ReportPage(ctx),
                                ConnectionPage(ctx))}
    conn: ConnectionPage = pages["connection"]
    body = ft.Container(content=pages["overview"].root, expand=True,
                        padding=ft.Padding.only(left=16, right=16, top=12, bottom=8))
    current = {"key": "overview"}
    nav_items: dict[str, ft.Container] = {}

    def go(key: str) -> None:
        current["key"] = key
        body.content = pages[key].root
        for k, c in nav_items.items():
            c.bgcolor = ft.Colors.PRIMARY_CONTAINER if k == key else None
        pages[key].shown()
        pages[key].refresh(st.acq.snapshot() if st.acq else None)
        page.update()

    ctx.go = go

    # ---- sidebar ----
    side: list[ft.Control] = [ft.Image(src="logo.png", width=150, fit=ft.BoxFit.CONTAIN), ft.Container(height=4)]
    for group, items in NAV:
        side.append(ft.Container(ft.Text(group, size=10, weight=ft.FontWeight.BOLD, color=ft.Colors.ON_SURFACE_VARIANT),
                                 padding=ft.Padding.only(left=10, top=10, bottom=2)))
        for key, name, icon in items:
            c = ft.Container(ft.Row([ft.Icon(icon, size=19), ft.Text(name, size=14)], spacing=10),
                             padding=ft.Padding.symmetric(horizontal=10, vertical=8),
                             border_radius=ft.BorderRadius.all(8), on_click=safe(lambda e, k=key: go(k)))
            nav_items[key] = c
            side.append(c)
    nav_items["overview"].bgcolor = ft.Colors.PRIMARY_CONTAINER
    sidebar = ft.Container(ft.Column(side, spacing=2, scroll=ft.ScrollMode.AUTO), width=190,
                           padding=ft.Padding.all(10), bgcolor=LOGO_BG)

    # ---- header ----
    vin_text = ft.Text(f"{report.VEHICLE['Engine ECU']} · VIN —", size=11, color=HEADER_INK_2)
    vehicle = ft.Column([ft.Text(report.VEHICLE["Vehicle"], size=15, weight=ft.FontWeight.BOLD, color=HEADER_INK),
                         vin_text], spacing=0)
    chip_conn = StatusChip("Disconnected", "unknown", on_dark=True, size=13)
    chip_batt = StatusChip("— V", "unknown", on_dark=True, size=13)
    chip_mil = StatusChip("MIL —", "unknown", on_dark=True, size=13)
    chip_codes = StatusChip("Codes —", "unknown", on_dark=True, size=13)
    rec = ft.Text("", size=13, color=HEADER_INK, weight=ft.FontWeight.W_500)
    rec_dot = ft.Icon(ft.Icons.FIBER_MANUAL_RECORD, color="#dc3c3d", size=14, visible=False)

    async def toggle(e=None) -> None:
        if st.running:
            btn_conn.disabled = True
            btn_conn.content = "Disconnecting..."
            btn_conn.update()
            await asyncio.to_thread(st.acq.stop, 10.0)
            btn_conn.disabled = False
            return
        if not st.port:
            await conn.search()
        if not st.port:
            notify("No adapter found. Pair it (PIN 1234), turn the ignition on and try again.")
            go("connection")
            return
        st.acq = Acquisition(AcqConfig(port=st.port, label=st.label), decoder=st.decoder)
        st.acq.start()
        st.sync_watch()

    def mark(e=None) -> None:
        if st.running:
            n = sum(1 for s in st.acq.history() if s.mark) + 1
            st.acq.mark(f"M{n}")
            notify(f"Mark M{n} added")

    btn_conn = ft.FilledButton(content="Connect", icon=ft.Icons.LINK, on_click=safe(toggle))
    btn_mark = ft.OutlinedButton(content="Mark", icon=ft.Icons.BOOKMARK_ADD, on_click=safe(mark), disabled=True,
                                 style=ft.ButtonStyle(color=HEADER_INK))
    header = ft.Container(ft.Row([
        vehicle,
        ft.Row([chip_conn.control, chip_batt.control, chip_mil.control, chip_codes.control,
                ft.Row([rec_dot, rec], spacing=4, tight=True)], spacing=22, tight=True),
        ft.Row([btn_mark, btn_conn], spacing=8, tight=True),
    ], alignment=ft.MainAxisAlignment.SPACE_BETWEEN, vertical_alignment=ft.CrossAxisAlignment.CENTER),
        bgcolor=HEADER_BG, padding=ft.Padding.symmetric(horizontal=16, vertical=10))

    # ---- status bar ----
    status = ft.Text("", size=11, color=ft.Colors.ON_SURFACE_VARIANT, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS,
                     expand=True)
    status_file = ft.Text("", size=11, color=ft.Colors.ON_SURFACE_VARIANT, max_lines=1,
                          overflow=ft.TextOverflow.ELLIPSIS, selectable=True, text_align=ft.TextAlign.RIGHT, expand=True)
    statusbar = ft.Container(ft.Row([status, status_file], spacing=16),
                             padding=ft.Padding.symmetric(horizontal=12, vertical=4),
                             bgcolor=ft.Colors.SURFACE_CONTAINER_LOW,
                             border=ft.Border.only(top=ft.BorderSide(1, ft.Colors.OUTLINE_VARIANT)))

    page.add(ft.Column([header, ft.Row([sidebar, body], expand=True, spacing=0,
                                       vertical_alignment=ft.CrossAxisAlignment.STRETCH), statusbar],
                       expand=True, spacing=0, horizontal_alignment=ft.CrossAxisAlignment.STRETCH))

    def refresh_chrome(snap) -> None:
        running = st.running
        btn_conn.content = "Disconnect" if running else "Connect"
        btn_conn.icon = ft.Icons.LINK_OFF if running else ft.Icons.LINK
        btn_mark.disabled = not running
        rec_dot.visible = running
        if snap is None:
            chip_conn.set("Disconnected", "unknown", ft.Icons.LINK_OFF)
            status.value = "  ·  ".join(p for p in ("Disconnected", f"adapter {st.port or '—'}", st.port_note, PROTOCOL) if p)
            status_file.value = ""
            return
        names = {"idle": ("Starting", "unknown"), "connecting": ("Connecting", "warning"),
                 "running": ("Connected", "good"), "reconnecting": ("Reconnecting", "warning"),
                 "stopped": ("Disconnected", "unknown"), "failed": ("Failed", "critical")}
        word, stt = names.get(snap.state, (snap.state, "unknown"))
        chip_conn.set(f"{word} {snap.message}".strip()[:48], stt, ft.Icons.LINK if stt == "good" else None)
        v = snap.latest.values if snap.latest else {}
        b = v.get("battery")
        chip_batt.set("— V" if b is None else f"{b:.1f} V",
                      "unknown" if b is None else ("good" if 12.2 <= b <= 14.8 else "warning"),
                      ft.Icons.BATTERY_CHARGING_FULL)
        d = snap.dtc
        if d.time:
            on = d.mil.startswith("MIL on")
            chip_mil.set("MIL ON" if on else "MIL off", "critical" if on else "good", ft.Icons.ENGINEERING)
            codes = sorted({c for c in f"{d.stored} {d.pending} {d.permanent}".split() if c})
            chip_codes.set(f"{len(codes)} code{'s' if len(codes) != 1 else ''}" + (f": {' '.join(codes[:3])}" if codes else ""),
                           "critical" if d.stored else ("warning" if codes else "good"))
        rec.value = f"REC {_elapsed(snap.elapsed_s)}" if running else ""
        if snap.ident:
            vin_text.value = f"{report.VEHICLE['Engine ECU']} · VIN {obd_info.mask_vin(obd_info.vin(snap.ident.raw.get('0902')))}"
        parts = [word, f"adapter {st.port or '—'}", f"{snap.cycles} cycles",
                 f"{snap.cycle_s:.1f} s/cycle" if snap.cycles and running else "",
                 f"{snap.reconnects} reconnects" if snap.reconnects else "", PROTOCOL]
        status.value = "  ·  ".join(p for p in parts if p)
        status_file.value = (f"Recording: {snap.csv_path}" if running else f"Last recording: {snap.csv_path}")             if snap.csv_path else ""

    async def tick() -> None:
        while True:
            diag.beat()
            try:
                snap = st.acq.snapshot() if st.acq else None
                refresh_chrome(snap)
                key = current["key"]
                pages[key].refresh(snap)
                if key != "connection":
                    conn.refresh(snap)         # copy progress, port state: cheap
                page.update()
                if key == "graphs":
                    await pages["graphs"].render()
            except RuntimeError as exc:
                if "destroyed session" in str(exc) or "Event loop is closed" in str(exc):
                    diag.log("ui tick: window gone, tick stops")     # closing; nothing left to draw
                    return
                diag.log_exception("ui tick", exc)
            except Exception as exc:  # noqa: BLE001 - the tick must survive any one bad frame
                diag.log_exception("ui tick", exc)
            await asyncio.sleep(TICK_S)

    page.run_task(tick)
    page.run_task(conn.search)
    diag.log("ui: built")
