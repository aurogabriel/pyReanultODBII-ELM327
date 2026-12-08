"""Diagnostic report: one self-contained HTML file (logo and charts embedded), printable to PDF
from the browser. Built from plain data so it can be tested without a car or a window."""
from __future__ import annotations

import base64
import datetime as dt
import html
import pathlib
from dataclasses import dataclass, field

from car_studio import paths
from car_studio.service import obd_info, signals

VEHICLE = {
    "Vehicle": "Renault Logan 1.0 16V Hi-Flex (D4D)",
    "Model year": "2012 / 2013",
    "Engine ECU": "Valeo V42 (definition V42_2A_56)",
    "Protocol": "ISO 15765-4 CAN, 11 bit, 500 kbit/s (7E0 / 7E8)",
}
LOGO = paths.ROOT / "studio" / "assets" / "logo.png"
REPORT_DIR = paths.LOGS / "reports"


@dataclass
class ReportData:
    plate: str = ""
    odometer_km: str = ""
    technician: str = ""
    notes: str = ""
    dtc: object = None            # acquisition.DtcState
    freeze: object = None         # acquisition.FreezeFrame
    ident: object = None          # acquisition.Ident
    decoder: object = None        # ddt_decoder.DdtDecoder, for the ECU identification fields
    latest: dict = field(default_factory=dict)     # value key -> value
    stats: dict = field(default_factory=dict)      # value key -> (min, max)
    metrics: list = field(default_factory=list)    # metrics.Metric
    chart_png: bytes | None = None
    session_file: str = ""


def _e(x) -> str:
    return html.escape(str(x))


def _table(head: list[str], rows: list[list[str]], cls: str = "") -> str:
    if not rows:
        return '<p class="muted">Not available.</p>'
    th = "".join(f"<th>{_e(h)}</th>" for h in head)
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f'<table class="{cls}"><thead><tr>{th}</tr></thead><tbody>{body}</tbody></table>'


def _img(png: bytes, alt: str, cls: str) -> str:
    return f'<img class="{cls}" alt="{_e(alt)}" src="data:image/png;base64,{base64.b64encode(png).decode()}">'


def _value_text(key: str, v: float) -> str:
    sig = signals.BY_KEY.get(key)
    if key == "fuel_status":
        return _e(signals.FUEL_STATUS.get(int(v), f"0x{int(v):02X}"))
    return _e(signals.fmt(v, sig.digits if sig else 1))


def build_html(d: ReportData, now: dt.datetime | None = None) -> str:
    now = now or dt.datetime.now()
    out = []
    logo = _img(LOGO.read_bytes(), "Aramides Engenharia", "logo") if LOGO.is_file() else ""
    out.append(f'<header>{logo}<div><h1>Vehicle diagnostic report</h1>'
               f'<div class="muted">{_e(now.strftime("%Y-%m-%d %H:%M"))}</div></div></header>')

    raw = d.ident.raw if d.ident else {}
    vin = obd_info.vin(raw.get("0902"))
    rows = [[_e(k), _e(v)] for k, v in VEHICLE.items()]
    rows += [["VIN", _e(obd_info.mask_vin(vin))]]
    for label, val in (("Plate", d.plate), ("Odometer", f"{d.odometer_km} km" if d.odometer_km else ""),
                       ("Technician", d.technician)):
        if val:
            rows.append([_e(label), _e(val)])
    out.append("<h2>Vehicle</h2>" + _table(["", ""], rows, "kv"))

    # ---- trouble codes ----
    out.append("<h2>Trouble codes</h2>")
    dtc = d.dtc
    if dtc is None or not dtc.time:
        out.append('<p class="muted">Not read.</p>')
    else:
        status: dict[str, list[str]] = {}
        for kind, text in (("Stored", dtc.stored), ("Pending", dtc.pending), ("Permanent", dtc.permanent)):
            for c in text.split():
                status.setdefault(c, []).append(kind)
        r = obd_info.readiness(dtc.raw_0101)
        mil = "ON" if dtc.mil.startswith("MIL on") else "off"
        out.append(f'<p>Warning lamp (MIL): <b class="{"bad" if mil == "ON" else ""}">{mil}</b>'
                   f' · read at {_e(dtc.time)}</p>')
        crow = []
        for c, kinds in sorted(status.items()):
            desc, group = obd_info.describe(c)
            crow.append([f"<b>{_e(c)}</b>", _e(desc), _e(group), _e(", ".join(kinds))])
        out.append(_table(["Code", "Description (SAE generic)", "System", "Status"], crow) if crow
                   else "<p>No trouble codes.</p>")
        if r:
            mrow = [[_e(m.name), "complete" if m.complete else '<b class="warn">incomplete</b>']
                    for m in r.monitors if m.supported]
            out.append("<h3>Readiness monitors</h3>" + _table(["Monitor", "Status"], mrow))

    ff = d.freeze
    if ff is not None:
        frow = [[_e(signals.BY_KEY[k].label), _value_text(k, v), _e(signals.BY_KEY[k].unit)]
                for k, v in ff.values.items() if k in signals.BY_KEY]
        out.append(f"<h3>Freeze frame (stored by {_e(ff.dtc or '—')})</h3>" + _table(["Parameter", "Value", "Unit"], frow))

    # ---- identification ----
    irow = []
    std = obd_info.obd_standard(raw.get("011C"))
    if std:
        irow.append(["OBD standard", _e(std)])
    for c in obd_info.calibration_ids(raw.get("0904")):
        irow.append(["Calibration ID", _e(c)])
    for c in obd_info.cvns(raw.get("0906")):
        irow.append(["Calibration verification number", _e(c)])
    for label, val, unit in (("Distance since codes cleared", obd_info.word(raw.get("0131"), "31"), "km"),
                             ("Distance with MIL on", obd_info.word(raw.get("0121"), "21"), "km"),
                             ("Warm-ups since codes cleared", obd_info.byte(raw.get("0130"), "30"), "")):
        if val is not None:
            irow.append([_e(label), _e(f"{val} {unit}".strip())])
    if d.decoder is not None:
        for req in ("2180", "21F0"):
            for f in d.decoder.decode(req, raw.get(req)):
                irow.append([_e(f"{f.name} ({req})"), _e(f.text)])
    if irow:
        out.append("<h2>Identification</h2>" + _table(["", ""], irow, "kv"))

    # ---- live values ----
    if d.latest:
        lrow = []
        for key, v in d.latest.items():
            sig = signals.BY_KEY.get(key)
            label, unit = (sig.label, sig.unit) if sig else (key, "")
            lo, hi = d.stats.get(key, (None, None))
            lrow.append([_e(label), _value_text(key, v),
                         "" if lo is None or key == "fuel_status" else _value_text(key, lo),
                         "" if hi is None or key == "fuel_status" else _value_text(key, hi), _e(unit)])
        out.append("<h2>Live data (last cycle)</h2>" + _table(["Parameter", "Value", "Min", "Max", "Unit"], lrow))

    if d.metrics:
        groups: dict[str, list] = {}
        for m in d.metrics:
            groups.setdefault(m.group, []).append(m)
        mrow = [[_e(g), _e(m.label), _e(m.value), f'<span class="muted">{_e(m.note)}</span>']
                for g, ms in groups.items() for m in ms]
        out.append("<h2>Session analysis</h2>" + _table(["", "Item", "Result", "Reference"], mrow))
    if d.chart_png:
        out.append('<h2 class="pb">Charts</h2>' + _img(d.chart_png, "Session charts", "chart"))
    if d.notes:
        out.append(f"<h2>Notes</h2><p class=\"notes\">{_e(d.notes)}</p>")
    if d.session_file:
        out.append(f'<p class="muted small">Recording: {_e(d.session_file)}</p>')
    out.append('<footer>Read-only diagnosis: no codes were cleared and no ECU value was changed.</footer>')
    return _PAGE.replace("{body}", "\n".join(out))


def save(d: ReportData, directory: pathlib.Path = REPORT_DIR) -> pathlib.Path:
    directory.mkdir(parents=True, exist_ok=True)
    now = dt.datetime.now()
    tag = "".join(ch for ch in d.plate if ch.isalnum())[:10]
    path = directory / f"report_{now:%Y%m%d_%H%M%S}{'_' + tag if tag else ''}.html"
    path.write_text(build_html(d, now), encoding="utf-8")
    return path


_PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Vehicle diagnostic report</title>
<style>
 body{font-family:Segoe UI,Arial,sans-serif;color:#191919;margin:28px auto;max-width:980px;font-size:13px}
 header{display:flex;gap:24px;align-items:center;border-bottom:2px solid #191919;padding-bottom:12px}
 .logo{width:120px} h1{font-size:22px;margin:0} h2{font-size:16px;margin:22px 0 8px;border-bottom:1px solid #e7e7e7;padding-bottom:4px}
 h3{font-size:14px;margin:14px 0 6px} table{border-collapse:collapse;width:100%}
 th,td{text-align:left;padding:5px 8px;border-bottom:1px solid #e7e7e7;vertical-align:top}
 th{color:#666;font-weight:600;font-size:12px} table.kv td:first-child{width:260px;color:#666}
 .muted{color:#666} .small{font-size:11px} .bad{color:#dc3c3d} .warn{color:#b26b00}
 .chart{width:100%;margin-top:6px} .notes{white-space:pre-wrap}
 footer{margin-top:28px;border-top:1px solid #e7e7e7;padding-top:8px;color:#666;font-size:11px}
 @media print{body{margin:0} .pb{page-break-before:always}}
</style></head><body>
{body}
</body></html>
"""
