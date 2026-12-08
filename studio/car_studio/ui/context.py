"""State shared by the pages. Background threads only ever write plain attributes here; the UI
tick reads them. No thread calls into Flet."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

import flet as ft

from car_studio import diag, paths
from car_studio.service import signals
from car_studio.service.acquisition import Acquisition
from car_studio.service.ddt_decoder import DdtDecoder

paths.use_tools()
import local_config  # noqa: E402

MAX_GRAPH_PARAMS = 6


def watch_requests(keys: list[str]) -> list[str]:
    """Value key ('222449', '2101:Engine speed', 'rpm') -> the ECU read behind it, if any."""
    out = []
    for k in keys:
        req = k.split(":", 1)[0].upper()
        if k not in signals.BY_KEY and req.startswith(("21", "22")) and req not in out:
            out.append(req)
    return out


@dataclass
class AppState:
    acq: Acquisition | None = None
    decoder: DdtDecoder | None = None
    decoder_msg: str = "Loading ECU definition..."
    port: str | None = None
    port_note: str = ""
    label: str = "drive"
    graph_keys: list = field(default_factory=list)       # chosen in Live data, drawn in Graphs
    session: tuple | None = None                          # (info, samples, dtc changes) opened in Sessions

    def load_decoder(self) -> None:
        dec, why = DdtDecoder.load(local_config.get("db"), local_config.get("ddt4all"))
        self.decoder, self.decoder_msg = dec, why
        diag.log(f"ddt decoder: {'loaded' if dec else why}")
        if dec and self.acq:
            self.acq.set_decoder(dec)

    @property
    def running(self) -> bool:
        return bool(self.acq and self.acq.running)

    def toggle_graph(self, key: str, on: bool) -> str:
        """Pick or drop a parameter for Graphs. Returns a message when the pick is refused."""
        sel = self.graph_keys
        if on and key not in sel:
            if len(sel) >= MAX_GRAPH_PARAMS:
                return f"Up to {MAX_GRAPH_PARAMS} parameters at a time."
            sel.append(key)
        elif not on and key in sel:
            sel.remove(key)
        self.sync_watch()
        return ""

    def clear_graph(self) -> None:
        self.graph_keys.clear()
        self.sync_watch()

    def watch_requests(self) -> list[str]:
        """ECU reads the picked parameters need on top of the recorder's fixed list."""
        return watch_requests(self.graph_keys)

    def sync_watch(self) -> None:
        """While recording, read every cycle the ECU fields picked for graphing (e.g. from All values)."""
        if self.acq:
            self.acq.set_extra(self.watch_requests())

    def param_label(self, key: str) -> tuple[str, str]:
        """(name, unit) of any value key: OBD signal, battery or V42 field."""
        sig = signals.BY_KEY.get(key)
        if sig:
            return sig.label, sig.unit
        if self.decoder:
            lab = self.decoder.label(key)
            if lab:
                return lab
        return key, ""


@dataclass
class Ctx:
    page: ft.Page
    st: AppState
    safe: Callable          # wraps an event handler: log + notify instead of Flet's red screen
    notify: Callable[[str], None]
    go: Callable[[str], None] = lambda name: None     # switch page by key
