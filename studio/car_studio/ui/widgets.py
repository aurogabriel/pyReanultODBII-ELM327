"""Building blocks. Layout rules from the WaterMeter studios:
  * cards + ResponsiveRow whose col fractions close 12 on every breakpoint (BREAKPOINTS);
  * captions above values, no Material label= inside fields;
  * never an expand=True child inside Row(wrap=True): Flutter's Wrap cannot hold it and the
    whole card renders as a grey box;
  * button labels live in .content (Flet 0.85 ignores .text);
  * status is never colour alone: every status chip carries an icon and a word.
"""
from __future__ import annotations

import base64

import flet as ft

BREAKPOINTS = {"xs": 0, "md": 720, "xl": 1180}
TILE_COL = {"xs": 6, "md": 3, "xl": 2}          # 2 / 4 / 6 tiles per line
HALF_COL = {"xs": 12, "md": 6, "xl": 4}         # 1 / 2 / 3 cards per line
SZ_CAPTION, SZ_VALUE, SZ_BODY = 11, 22, 13

# Chrome
HEADER_BG = "#1F2937"
HEADER_INK = "#F3F4F6"
HEADER_INK_2 = "#9CA3AF"
LOGO_BG = "#F6F4F4"                              # the logo's own background
# Reserved status palette (dataviz references/palette.md), never reused for series
STATUS = {
    "good": ("#0aac23", ft.Icons.CHECK_CIRCLE, "OK"),
    "warning": ("#d28e05", ft.Icons.WARNING_AMBER, "Check"),
    "critical": ("#dc3c3d", ft.Icons.ERROR, "Fault"),
    "unknown": ("#8a8a8a", ft.Icons.HELP_OUTLINE, "—"),
}


def png_uri(png: bytes | None) -> str | None:
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii") if png else None


def caption(text: str, **kw) -> ft.Text:
    return ft.Text(text, size=SZ_CAPTION, color=ft.Colors.ON_SURFACE_VARIANT, **kw)


def title(text: str) -> ft.Text:
    return ft.Text(text, size=14, weight=ft.FontWeight.BOLD)


def page_title(text: str, subtitle: str = "") -> ft.Column:
    return ft.Column([ft.Text(text, size=20, weight=ft.FontWeight.BOLD)] +
                     ([caption(subtitle)] if subtitle else []), spacing=0)


def card(controls: list, heading: str | None = None, col=None, actions: list | None = None) -> ft.Card:
    head = []
    if heading or actions:
        head = [ft.Row([title(heading or ""), ft.Row(actions or [], spacing=6)],
                       alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                       vertical_alignment=ft.CrossAxisAlignment.CENTER)]
    return ft.Card(content=ft.Container(ft.Column(head + controls, spacing=8), padding=ft.Padding.all(14)),
                   col=col if col is not None else 12)


class StatusChip:
    """Icon + word + detail; on_dark for the header band."""

    def __init__(self, text: str = "—", status: str = "unknown", on_dark: bool = False, size: int = 12) -> None:
        self.icon = ft.Icon(STATUS[status][1], size=size + 4, color=STATUS[status][0])
        self.label = ft.Text(text, size=size, color=HEADER_INK if on_dark else None, weight=ft.FontWeight.W_500)
        self.control = ft.Row([self.icon, self.label], spacing=5, tight=True,
                              vertical_alignment=ft.CrossAxisAlignment.CENTER)

    def set(self, text: str, status: str = "unknown", icon=None) -> None:
        color, ico, _ = STATUS.get(status, STATUS["unknown"])
        self.icon.name = icon or ico
        self.icon.color = color
        self.label.value = text


class Tile:
    """Caption, big value, unit. set() changes the texts only (no rebuild)."""

    def __init__(self, label: str, unit: str, col=None) -> None:
        self.value = ft.Text("—", size=SZ_VALUE, weight=ft.FontWeight.BOLD)
        self.unit = ft.Text(unit, size=SZ_CAPTION, color=ft.Colors.ON_SURFACE_VARIANT)
        self.note = ft.Text("", size=SZ_CAPTION, color=ft.Colors.ON_SURFACE_VARIANT, max_lines=1,
                            overflow=ft.TextOverflow.ELLIPSIS)
        self.control = ft.Card(
            content=ft.Container(ft.Column([caption(label), ft.Row([self.value, self.unit], spacing=4,
                                                                    vertical_alignment=ft.CrossAxisAlignment.END),
                                            self.note], spacing=2),
                                 padding=ft.Padding.all(10)),
            col=col or TILE_COL)

    def set(self, text: str, note: str = "", color=None) -> None:
        self.value.value = text
        self.value.color = color
        self.note.value = note


class VerdictCard:
    """Quick-test card: system name, status chip, one-line summary."""

    def __init__(self, system: str) -> None:
        self.chip = StatusChip("—", size=13)
        self.summary = ft.Text("", size=13, selectable=True)
        self.bar = ft.Container(width=4, bgcolor=STATUS["unknown"][0], border_radius=ft.BorderRadius.all(2))
        self.control = ft.Card(
            content=ft.Container(ft.Row([self.bar, ft.Column([caption(system), self.chip.control, self.summary],
                                                             spacing=4, expand=True)],
                                        spacing=10, vertical_alignment=ft.CrossAxisAlignment.STRETCH),
                                 padding=ft.Padding.all(12), height=104),
            col=HALF_COL)

    def set(self, verdict) -> None:
        color, _, word = STATUS.get(verdict.status, STATUS["unknown"])
        self.chip.set(word, verdict.status)
        self.summary.value = verdict.summary
        self.bar.bgcolor = color


def kv_row(label: str, value: ft.Control | str, label_width: int = 240) -> ft.Row:
    v = value if isinstance(value, ft.Control) else ft.Text(value, size=SZ_BODY, selectable=True)
    return ft.Row([ft.Text(label, size=SZ_BODY, width=label_width, color=ft.Colors.ON_SURFACE_VARIANT), v],
                  spacing=8, vertical_alignment=ft.CrossAxisAlignment.START)


def table_header(cells: list[tuple[str, int | None]]) -> ft.Container:
    """Column titles; width None = the expanding column."""
    return ft.Container(ft.Row([ft.Text(t, size=SZ_CAPTION, weight=ft.FontWeight.BOLD, color=ft.Colors.ON_SURFACE_VARIANT,
                                        width=w, expand=w is None) for t, w in cells], spacing=8),
                        padding=ft.Padding.symmetric(horizontal=6, vertical=6),
                        border=ft.Border.only(bottom=ft.BorderSide(1, ft.Colors.OUTLINE_VARIANT)))
