"""System page: adapter connection, ECU database, events and adapter traffic."""
from __future__ import annotations

import asyncio
import pathlib
import re
import threading

import flet as ft

from car_studio import diag
from car_studio.service import ecu_database, port_finder
from car_studio.ui.context import Ctx, local_config
from car_studio.ui.widgets import BREAKPOINTS, StatusChip, caption, card, page_title


class ConnectionPage:
    key = "connection"

    def __init__(self, ctx: Ctx) -> None:
        self.ctx = ctx
        safe = ctx.safe
        self.port = ft.Dropdown(width=280, dense=True, on_select=safe(self._on_port_chosen))
        self.port_note = caption("Looking for the adapter...")
        self.label = ft.TextField(value=ctx.st.label, width=200, dense=True,
                                  on_change=safe(lambda e: self._set_label()))
        self._searching = False
        self.db_chip = StatusChip("Loading...", "unknown", size=13)
        # Built here, inside main(page): a FilePicker constructed off the page context never
        # registers in Flet 0.85 and the first pick kills the session (production-studio 2026-10-21)
        self.picker = ft.FilePicker()
        self.db_file = caption("", selectable=True)
        self.ddt_file = caption("", selectable=True)
        self.btn_db = ft.FilledButton(content="Upload database (.zip)", icon=ft.Icons.UPLOAD_FILE,
                                      on_click=safe(self._upload_db))
        self.btn_ddt = ft.OutlinedButton(content="Upload ddt4all folder", icon=ft.Icons.DRIVE_FOLDER_UPLOAD,
                                         on_click=safe(self._upload_ddt4all))
        self.copy_bar = ft.ProgressBar(value=0, visible=False)
        self.copy_note = caption("", visible=False)
        self._copying = False
        self._copy_frac = 0.0
        self.events = ft.Column([], spacing=2)
        self.link = ft.Text("", size=11, font_family="Consolas", selectable=True)
        self._sig = None
        self._fill(port_finder.list_ports_info(), local_config.get("port"))
        self.root = ft.ListView([
            page_title("Connection", "Adapter, recording and ECU database"),
            ft.ResponsiveRow([
                card([ft.Column([caption("Adapter port"), ft.Row([self.port, ft.IconButton(
                          icon=ft.Icons.REFRESH, tooltip="Find the adapter again", on_click=safe(self.search))],
                          spacing=2), self.port_note], spacing=2),
                      ft.Column([caption("Session name (file name of the recording)"), self.label], spacing=2)],
                     "Adapter", col={"xs": 12, "md": 12, "xl": 5}),
                card([self.db_chip.control,
                      caption("DDT database (ecu 6897 ECU.zip)"), self.db_file,
                      caption("ddt4all source"), self.ddt_file,
                      ft.Row([self.btn_db, self.btn_ddt], spacing=8, wrap=True), self.copy_bar, self.copy_note,
                      caption(f"Files are copied to {ecu_database.DB_DIR.parent}")],
                     "ECU database", col={"xs": 12, "md": 12, "xl": 7}),
            ], breakpoints=BREAKPOINTS, spacing=8, run_spacing=8),
            card([self.events], "Events"),
            card([caption("Last adapter exchanges (the full log is saved next to the recording)."), self.link],
                 "Adapter traffic"),
        ], spacing=10, expand=True)

    # ---- port ----
    def _fill(self, ports, select: str | None) -> None:
        opts = [ft.DropdownOption(key=p.device, text=p.label[:40]) for p in ports]
        if select and select not in [p.device for p in ports]:
            opts.insert(0, ft.DropdownOption(key=select, text=f"{select} · not present"))
        self.port.options = opts
        self.port.value = select
        self.ctx.st.port = select

    def _on_port_chosen(self, e) -> None:
        self.ctx.st.port = self.port.value
        self.port_note.value = self.ctx.st.port_note = "Chosen by hand"

    def _set_label(self) -> None:
        self.ctx.st.label = re.sub(r"[^A-Za-z0-9_-]+", "_", (self.label.value or "").strip())[:40] or "studio"

    async def search(self, e=None) -> None:
        """Find the adapter off the UI thread and select it; a port found this way is saved in
        local_config.json so the command-line tools use it too."""
        if self._searching or self.ctx.st.running:
            return
        self._searching = True
        self.port_note.value = "Looking for the adapter..."
        try:
            configured = local_config.get("port")
            ports = await asyncio.to_thread(port_finder.list_ports_info)
            device, how = await asyncio.to_thread(port_finder.find, ports, configured)
        finally:
            self._searching = False
        self._fill(ports, device or self.port.value)
        self.port_note.value = self.ctx.st.port_note = how
        if device and device != configured:
            await asyncio.to_thread(local_config.save, {"port": device})
            diag.log(f"port finder: {how}; local_config port {configured} -> {device}")

    # ---- database (upload = copy into the app folder) ----
    async def _pick(self, **kw):
        try:
            return await self.picker.pick_files(**kw)
        except TimeoutError:          # dialog left open > 1 h: same as cancel
            return None

    async def _pick_dir(self, **kw):
        try:
            return await self.picker.get_directory_path(**kw)
        except TimeoutError:
            return None

    def _reload_decoder(self) -> None:
        self.ctx.st.decoder_msg = "Loading ECU definition..."
        threading.Thread(target=self.ctx.st.load_decoder, name="ddt-load", daemon=True).start()

    async def _upload_db(self, e) -> None:
        if self._copying:
            return
        files = await self._pick(dialog_title="DDT database (ecu 6897 ECU.zip)",
                                 file_type=ft.FilePickerFileType.CUSTOM, allowed_extensions=["zip"])
        if not files or not files[0].path:
            return
        src = pathlib.Path(files[0].path)
        self._copying, self._copy_frac = True, 0.0
        self.copy_note.value = f"Checking and copying {src.name}..."

        def progress(f: float) -> None:
            self._copy_frac = f
        try:
            dest = await asyncio.to_thread(ecu_database.install_db, src, progress)
        except (ValueError, OSError) as exc:
            self.ctx.notify(f"Database not installed: {exc}")
            return
        finally:
            self._copying = False
        local_config.save({"db": str(dest)})
        diag.log(f"ecu database installed: {src} -> {dest}")
        self.ctx.notify("Database copied to the app folder.")
        self._reload_decoder()

    async def _upload_ddt4all(self, e) -> None:
        if self._copying:
            return
        folder = await self._pick_dir(dialog_title="ddt4all folder (the downloaded ddt4all-master)")
        if not folder:
            return
        self._copying, self._copy_frac = True, 0.0
        self.copy_note.value = "Copying ddt4all..."
        try:
            dest = await asyncio.to_thread(ecu_database.install_ddt4all, pathlib.Path(folder))
        except (ValueError, OSError) as exc:
            self.ctx.notify(f"ddt4all not installed: {exc}")
            return
        finally:
            self._copying = False
        local_config.save({"ddt4all": str(dest)})
        diag.log(f"ddt4all installed: {folder} -> {dest}")
        self.ctx.notify("ddt4all copied to the app folder.")
        self._reload_decoder()

    # ---- refresh ----
    def shown(self) -> None:
        self._sig = None

    def refresh(self, snap) -> None:
        st = self.ctx.st
        self.port.disabled = self.label.disabled = st.running
        self.btn_db.disabled = self.btn_ddt.disabled = self._copying
        self.copy_bar.visible = self.copy_note.visible = self._copying
        self.copy_bar.value = self._copy_frac or None if self._copying else 0
        self.db_file.value = local_config.get("db") or "not installed"
        self.ddt_file.value = local_config.get("ddt4all") or "not installed"
        if st.decoder:
            self.db_chip.set("Loaded: V42 values are decoded", "good")
        elif st.decoder_msg.startswith("Loading"):
            self.db_chip.set(st.decoder_msg, "unknown")
        else:
            self.db_chip.set(f"Not loaded: {st.decoder_msg}. V42 values show as raw hex.", "warning")
        acq = st.acq
        if snap is None or acq is None:
            return
        lines = acq.link_log()
        sig = (len(snap.events), snap.events[-1] if snap.events else None, lines[-1] if lines else None)
        if sig == self._sig:
            return
        self._sig = sig
        self.events.controls = [ft.Text(f"{t}  {msg}", size=13, selectable=True) for t, msg in reversed(snap.events)]
        self.link.value = "\n".join(lines[-150:])

