"""ECU pages: Identification and All values (every field of every read, incl. the full read)."""
from __future__ import annotations

import flet as ft

from car_studio.service import obd_info, report, signals
from car_studio.service.acquisition import full_read_list
from car_studio.ui.context import MAX_GRAPH_PARAMS, Ctx
from car_studio.ui.widgets import BREAKPOINTS, caption, card, kv_row, page_title, table_header

NOT_CONNECTED = "Connect to the car (button at the top right) to read it."


class IdentPage:
    key = "ident"

    def __init__(self, ctx: Ctx) -> None:
        self.ctx = ctx
        self.btn = ft.OutlinedButton(content="Read again", icon=ft.Icons.REFRESH,
                                     on_click=ctx.safe(lambda e: ctx.st.acq and ctx.st.acq.read_ident()))
        self.hint = caption(NOT_CONNECTED)
        self.obd = ft.Column([], spacing=6)
        self.ecu = ft.Column([], spacing=6)
        self.when = caption("")
        vehicle = [kv_row(k, v) for k, v in report.VEHICLE.items()]
        self.root = ft.ListView([
            page_title("Identification", "Vehicle, OBD identification and engine ECU"),
            ft.ResponsiveRow([
                card(vehicle, "Vehicle", col={"xs": 12, "md": 12, "xl": 6}),
                card([self.when, self.hint, self.obd], "OBD identification", col={"xs": 12, "md": 12, "xl": 6},
                     actions=[self.btn]),
            ], breakpoints=BREAKPOINTS, spacing=8, run_spacing=8),
            card([self.ecu], "Engine ECU (manufacturer identification)"),
        ], spacing=10, expand=True)
        self._time = None
        self._dec = None

    def shown(self) -> None:
        self._time = None

    def refresh(self, snap) -> None:
        running = self.ctx.st.running
        self.btn.disabled = not running
        self.hint.visible = not running and not (snap and snap.ident)
        if snap is None or snap.ident is None:
            return
        dec = self.ctx.st.decoder
        if snap.ident.time == self._time and dec is self._dec:
            return
        self._time, self._dec = snap.ident.time, dec
        raw = snap.ident.raw
        self.when.value = f"Read at {snap.ident.time}"
        rows = [kv_row("VIN", obd_info.mask_vin(obd_info.vin(raw.get("0902"))))]
        std = obd_info.obd_standard(raw.get("011C"))
        rows.append(kv_row("OBD standard", std or "—"))
        for c in obd_info.calibration_ids(raw.get("0904")) or ["—"]:
            rows.append(kv_row("Calibration ID", c))
        for c in obd_info.cvns(raw.get("0906")) or ["—"]:
            rows.append(kv_row("Calibration verification no.", c))
        for label, val, unit in (("Distance since codes cleared", obd_info.word(raw.get("0131"), "31"), "km"),
                                 ("Distance with MIL on", obd_info.word(raw.get("0121"), "21"), "km"),
                                 ("Warm-ups since codes cleared", obd_info.byte(raw.get("0130"), "30"), "")):
            rows.append(kv_row(label, "—" if val is None else f"{val} {unit}".strip()))
        self.obd.controls = rows
        ecu = []
        for req in ("2180", "21F0"):
            fields = dec.decode(req, raw.get(req)) if dec else []
            ecu.append(caption(f"Read {req}"))
            if fields:
                ecu += [kv_row(f.name, f"{f.text} {f.unit}".strip(), 320) for f in fields]
            else:
                ecu.append(kv_row("Raw reply", raw.get(req) or "no answer", 320))
        if not dec:
            ecu.append(caption(f"Decoded names need the ECU database: {self.ctx.st.decoder_msg}"))
        self.ecu.controls = ecu


class AllValuesPage:
    """Fields of the V42 definition (761 in 450 reads) with the value from a saved full read (the
    newest complete one by default) and, while connected, the live cycle on top. Only fields with
    a value get a row; one with no value gets it when a search asks for it, or when the user
    ticks "Include fields with no value".

    A row is built once, the first time it is needed, and only its texts change afterwards:
    rebuilding hundreds of rows per tick is what froze nb-client (render cost, 2026-12-03).
    Only one page of the filtered rows is in the window at a time: with all 761 mounted (6.9k
    controls) every switch to this tab cost ~280 ms of diff alone, and the app stuttered."""
    key = "values"
    MIN_SNAPSHOT_ANSWERS = 20         # smaller files are partial sweeps or tests, not full reads
    PAGE_ROWS = 100

    def __init__(self, ctx: Ctx) -> None:
        self.ctx = ctx
        safe = ctx.safe
        self.filter = ft.TextField(hint_text="Search name or DID", width=280, dense=True, prefix_icon=ft.Icons.SEARCH,
                                   on_change=safe(lambda e: self._apply_filter(first_page=True)))
        self.include_empty = ft.Checkbox(label="Include fields with no value", value=False,
                                       on_change=safe(lambda e: self._apply_filter(first_page=True)))
        self.source = ft.Dropdown(width=420, dense=True, on_select=safe(self._on_source))
        self.btn_all = ft.FilledButton(content="Read everything now (~1.5 min)", icon=ft.Icons.DOWNLOAD,
                                       on_click=safe(self.on_read_all))
        self.progress = ft.ProgressBar(value=0, width=280, visible=False)
        self.graph_count = caption("")
        self.btn_graph = ft.OutlinedButton(content="Open graphs", icon=ft.Icons.SHOW_CHART,
                                           on_click=safe(lambda e: ctx.go("graphs")))
        self.counts = caption("")
        self.sweep_note = caption("")
        self.note = caption("")
        self.rows: dict[tuple, tuple] = {}
        self.table = ft.Column([], spacing=0)
        self._page = 0
        self._matches: list = []
        self.pagers = [self._pager(), self._pager()]       # above and below the table
        self.root = ft.ListView([
            page_title("All values", "Every field of the engine ECU, decoded with its definition"),
            card([ft.Row([ft.Column([caption("Values from"), self.source], spacing=2),
                          ft.Column([caption(""), self.btn_all], spacing=2), self.progress], spacing=16, wrap=True),
                  ft.Row([self.filter, ft.Container(self.include_empty, width=250), self.btn_graph,
                          self.graph_count], spacing=12, wrap=True),
                  caption("Only fields the car answered are listed. Search finds any field of the definition, "
                          "including the ones with no value."),
                  caption("Tick Graph on a field to plot it: while connected it is then read every cycle "
                          "(about 0.2 s more per cycle) and recorded with the session."),
                  self.counts, self.sweep_note, self.note,
                  table_header([("Graph", 50), ("Read", 60), ("Field", None), ("Value", 170), ("Unit", 50), ("From", 110),
                                ("Raw reply", 220)]),
                  self.pagers[0][0], self.table, self.pagers[1][0]]),
        ], spacing=10, expand=True)
        self._cycle = -1
        self._sweep_shown = None
        self._catalog_for = None
        self._catalog: dict[tuple, tuple] = {}             # (read, field) -> (read, label, unit, search text)
        self._snapshots: dict[str, object] = {}

    # ---- sources ----
    def shown(self) -> None:
        self._cycle = -1
        self._ensure_catalog()
        self._sync_checks()
        if not self._snapshots:
            from car_studio.service import sessions
            snaps = sessions.list_snapshots(min_answered=self.MIN_SNAPSHOT_ANSWERS)
            self._snapshots = {str(s.path): s for s in snaps}
            self.source.options = [ft.DropdownOption(key=str(s.path), text=s.title) for s in snaps]
            full = next((s for s in snaps if s.answered >= 100), snaps[0] if snaps else None)
            if full:
                self.source.value = str(full.path)
                self._load_source(full)

    def _on_source(self, e) -> None:
        info = self._snapshots.get(self.source.value or "")
        if info:
            self._load_source(info)

    def _load_source(self, info) -> None:
        from car_studio.service import sessions
        for _, val, src, raw, _cb in self.rows.values():      # values of the previous source go away
            if src.value != "live":
                val.value, src.value, raw.value = "—", "", ""
        when = info.taken.strftime("%d/%m %H:%M") if info.taken else "saved"
        self._show_replies(sessions.load_snapshot(info.path), when)
        self._apply_filter()

    def on_read_all(self, e) -> None:
        if self.ctx.st.running:
            self.ctx.st.acq.read_everything(full_read_list(self.ctx.st.decoder))

    # ---- paging ----
    def _pager(self):
        prev = ft.IconButton(icon=ft.Icons.CHEVRON_LEFT, tooltip="Previous rows",
                             on_click=self.ctx.safe(lambda e: self._turn(-1)))
        nxt = ft.IconButton(icon=ft.Icons.CHEVRON_RIGHT, tooltip="Next rows",
                            on_click=self.ctx.safe(lambda e: self._turn(1)))
        label = caption("")
        return ft.Row([prev, label, nxt], spacing=4, vertical_alignment=ft.CrossAxisAlignment.CENTER), prev, label, nxt

    def _turn(self, step: int) -> None:
        self._page += step
        self._show_page()

    def _show_page(self) -> None:
        n = len(self._matches)
        pages = max(1, -(-n // self.PAGE_ROWS))
        self._page = min(max(self._page, 0), pages - 1)
        a = self._page * self.PAGE_ROWS
        rows = self._matches[a:a + self.PAGE_ROWS]
        if [id(r) for r in rows] != [id(r) for r in self.table.controls]:
            self.table.controls = rows
        for box, prev, label, nxt in self.pagers:
            box.visible = n > self.PAGE_ROWS
            label.value = f"Rows {a + 1}–{a + len(rows)} of {n}" if n else "No rows"
            prev.disabled, nxt.disabled = self._page == 0, self._page >= pages - 1

    # ---- graph picks ----
    def _graph_key(self, key: tuple) -> str | None:
        group, name = key
        if group == "obd":
            return name
        dec = self.ctx.st.decoder
        return dec.value_key(group, name) if dec and name else None

    def _toggle(self, key: tuple, cb: ft.Checkbox) -> None:
        gk = self._graph_key(key)
        refused = self.ctx.st.toggle_graph(gk, bool(cb.value)) if gk else ""
        if refused:
            self.ctx.notify(refused)
        self._sync_checks()

    def _sync_checks(self) -> None:
        sel = self.ctx.st.graph_keys
        for key, (*_, cb) in self.rows.items():
            cb.value = self._graph_key(key) in sel
            if cb.value:
                cb.disabled = False
        self.graph_count.value = f"{len(sel)} of {MAX_GRAPH_PARAMS} selected for graphing"
        self.btn_graph.disabled = not sel

    # ---- rows ----
    def _ensure_catalog(self) -> None:
        """The definition's fields as plain data; rows are made only when a field is shown."""
        dec = self.ctx.st.decoder
        if dec is None or self._catalog_for is dec:
            return
        self._catalog_for = dec
        cat = {}
        for req in dec.read_requests():
            names = dec.fields_of(req) or [("", "")]
            for name, unit in names:
                cat[(req, name)] = (req, name or "(no decoded field)", unit, f"{req} {name}".lower())
        self._catalog = cat

    def _row(self, key, group, name, unit):
        val = ft.Text("—", size=13, width=170, selectable=True, weight=ft.FontWeight.BOLD)
        src = ft.Text("", size=11, width=110, color=ft.Colors.ON_SURFACE_VARIANT)
        raw = ft.Text("", size=11, color=ft.Colors.ON_SURFACE_VARIANT, selectable=True, font_family="Consolas",
                      max_lines=1, overflow=ft.TextOverflow.ELLIPSIS, width=220)
        cb = ft.Checkbox(value=False, width=50, disabled=True)      # enabled once a number is seen
        cb.on_change = self.ctx.safe(lambda e, k=key, c=cb: self._toggle(k, c))
        row = ft.Container(ft.Row([cb, ft.Text(group, size=11, width=60, color=ft.Colors.ON_SURFACE_VARIANT,
                                           font_family="Consolas"),
                                   ft.Text(name, size=13, expand=True), val, ft.Text(unit, size=12, width=50), src, raw],
                                  spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER),
                           padding=ft.Padding.symmetric(horizontal=6, vertical=2),
                           border=ft.Border.only(bottom=ft.BorderSide(1, ft.Colors.OUTLINE_VARIANT)),
                           data=f"{group} {name}".lower())
        self.rows[key] = (row, val, src, raw, cb)
        return val, src, raw

    def _numeric(self, key: tuple) -> None:
        self.rows[key][4].disabled = False

    def _cells(self, key, group, name, unit):
        return self.rows[key][1:4] if key in self.rows else self._row(key, group, name, unit)

    @staticmethod
    def _has_value(val) -> bool:
        return val.value not in ("—", "no answer")

    def _apply_filter(self, first_page: bool = False) -> None:
        """Rows to list: fields with a value, plus fields with none that the search (or the
        include box) asks for. Only the current page of them is mounted."""
        q = (self.filter.value or "").strip().lower()
        empty_too = bool(self.include_empty.value)
        for key, (group, name, unit, text) in self._catalog.items():     # asked for: make the row now
            if key not in self.rows and (empty_too or (q and q in text)):
                self._row(key, group, name, unit)
        obd = [k for k in self.rows if k[0] == "obd"]
        order = obd + [k for k in self._catalog if k in self.rows] + [
            k for k in self.rows if k[0] != "obd" and k not in self._catalog]
        matches, with_value = [], 0
        for k in order:
            row, val, *_ = self.rows[k]
            has = self._has_value(val)
            with_value += has
            if (not q or q in row.data) and (has or empty_too or q):
                matches.append(row)
        self._matches = matches
        if first_page:
            self._page = 0
        self._show_page()
        total = len(self._catalog)
        self.counts.value = (f"{with_value} fields with a value · {total} in the definition · {len(matches)} listed"
                             if total else f"Field names need the ECU database: {self.ctx.st.decoder_msg}")

    def _show_replies(self, replies: dict, source: str) -> None:
        dec = self.ctx.st.decoder
        for req, payload in replies.items():
            if not req.startswith(("21", "22")):
                continue
            fields = dec.decode(req, payload) if dec else []
            if not fields:
                for k in [k for k in self._catalog if k[0] == req] or [(req, "")]:
                    _, label, unit, _t = self._catalog.get(k, (req, "(raw reply)", "", ""))
                    val, src, raw = self._cells(k, req, label, unit)
                    val.value = "no answer" if not payload or payload.startswith("7F") else "—"
                    src.value, raw.value = source, payload
                continue
            for fld in fields:
                val, src, raw = self._cells((req, fld.name), req, fld.name, fld.unit)
                text = fld.text if fld.value is None else f"{fld.value:.6g}"
                if req == "22F190":                       # VIN: screenshots and exports travel
                    text = obd_info.mask_vin(text if len(text) == 17 else None)
                val.value, src.value, raw.value = text, source, ("" if req == "22F190" else payload)
                if fld.value is not None:
                    self._numeric((req, fld.name))

    # ---- refresh ----
    def refresh(self, snap) -> None:
        n0 = len(self.rows)
        self._ensure_catalog()
        running = self.ctx.st.running
        sw = snap.sweep if snap else None
        busy = bool(sw and not sw.path and running)
        self.btn_all.disabled = not running or busy
        self.progress.visible = busy
        if sw:
            self.progress.value = sw.done / sw.total if sw.total else 0
            answered = sum(1 for v in sw.replies.values() if v and not v.startswith("7F"))
            self.sweep_note.value = (f"Reading everything: {sw.done}/{sw.total}" if busy else
                                     f"Full read at {sw.time}: {answered} of {len(sw.replies)} answered"
                                     + ("" if sw.complete else " (interrupted)"))
        else:
            self.sweep_note.value = "" if running else "Connect to read the car now; until then the values come from the saved read."
        if sw and sw.path and sw.path != self._sweep_shown:
            self._sweep_shown = sw.path
            self._snapshots = {}                       # the new file joins the list next time
            self._show_replies(sw.replies, f"now {sw.time[:5]}")
        if snap is not None and snap.latest is not None and snap.cycles != self._cycle:
            self._cycle = snap.cycles
            s = snap.latest
            self.note.value = f"Rows marked live refresh every cycle (last {s.wall})."
            for sig in signals.OBD + [signals.BATTERY]:
                key = ("obd", sig.key)
                if key not in self.rows and sig.key not in s.values:
                    continue
                val, src, raw = self._cells(key, sig.request, sig.label, sig.unit)
                x = s.values.get(sig.key)
                val.value = (signals.FUEL_STATUS.get(int(x), f"0x{int(x):02X}")
                             if sig.key == "fuel_status" and x is not None else signals.fmt(x, sig.digits))
                src.value, raw.value = "live", s.raw.get(sig.request, "")
                if x is not None and sig.key != "fuel_status":
                    self._numeric(key)
            self._show_replies(s.raw, "live")
            self._apply_filter()
        elif len(self.rows) != n0:
            self._apply_filter()
        if len(self.rows) != n0:
            self._sync_checks()
