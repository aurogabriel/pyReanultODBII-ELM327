"""Recorded sessions: list and load the CSVs written by the studio and by tools/live_logger.py.

Values are re-decoded from the raw payload columns, not read from the *_dec text columns, so old
recordings get the same decoding (and the DDT fields) as live data.
"""
from __future__ import annotations

import csv
import datetime as dt
import pathlib
import re
from dataclasses import dataclass

from car_studio import paths
from car_studio.service import signals
from car_studio.service.acquisition import DtcState, Sample

_REQ = re.compile(r"^(0[1-9A]|2[12])[0-9A-F]{2,4}$")
_NAME = re.compile(r"^live_(\d{8}_\d{6})_(.+)\.csv$")


@dataclass(frozen=True)
class SessionInfo:
    path: pathlib.Path
    label: str
    started: dt.datetime | None
    size_kb: float
    committed: bool          # under car_data/ (VIN-masked copy in git)

    @property
    def title(self) -> str:
        when = self.started.strftime("%Y-%m-%d %H:%M") if self.started else "?"
        return f"{when}  {self.label}"


def list_sessions(dirs=(paths.LOGS, paths.CAR_DATA)) -> list[SessionInfo]:
    out = []
    for d in dirs:
        if not d.is_dir():
            continue
        for p in d.rglob("live_*.csv"):
            if p.name.endswith(("_dtc.csv", "_extra.csv")):
                continue
            m = _NAME.match(p.name)
            started = None
            if m:
                try:
                    started = dt.datetime.strptime(m.group(1), "%Y%m%d_%H%M%S")
                except ValueError:
                    pass
            out.append(SessionInfo(p, m.group(2) if m else p.stem, started, p.stat().st_size / 1024,
                                   paths.CAR_DATA in p.parents))
    return sorted(out, key=lambda s: (s.started or dt.datetime.min, s.path.name), reverse=True)


def _float(s: str | None) -> float | None:
    try:
        return float(s) if s not in (None, "") else None
    except ValueError:
        return None


def load_extra(path: pathlib.Path) -> dict[str, dict[str, str]]:
    """<recording>_extra.csv (reads added while recording) -> {t_s text: {request: payload}}."""
    out: dict[str, dict[str, str]] = {}
    if path.is_file():
        with path.open(encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                out.setdefault(row.get("t_s", ""), {})[(row.get("request") or "").upper()] = row.get("payload") or ""
    return out


def load(path: pathlib.Path, decoder=None) -> tuple[list[Sample], list[DtcState]]:
    samples: list[Sample] = []
    extra = load_extra(path.with_name(path.stem + "_extra.csv"))
    with path.open(encoding="utf-8", newline="") as f:
        r = csv.DictReader(f)
        reqs = [c for c in (r.fieldnames or []) if _REQ.match(c)]
        for row in r:
            t_s = _float(row.get("t_s"))
            if t_s is None:
                continue
            raw = {q: (row.get(q) or "") for q in reqs}
            raw.update(extra.get(row.get("t_s", ""), {}))
            values = signals.decode_obd(raw)
            if decoder is not None:
                values.update(decoder.values(raw))
            v = _float(row.get("battery_V"))
            if v is not None:
                values["battery"] = v
            samples.append(Sample(t_s, row.get("time", ""), raw, values, row.get("mark", "") or ""))
    return samples, load_dtc_changes(path.with_name(path.stem + "_dtc.csv"))


def load_dtc_changes(path: pathlib.Path) -> list[DtcState]:
    """DTC rows where the state changed (the first row always counts)."""
    if not path.is_file():
        return []
    out: list[DtcState] = []
    with path.open(encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            st = DtcState(row.get("time", ""), _float(row.get("t_s")) or 0.0, row.get("mil", ""),
                          row.get("stored", ""), row.get("pending", ""))
            if not out or (out[-1].mil, out[-1].stored, out[-1].pending) != (st.mil, st.stored, st.pending):
                out.append(st)
    return out


# ---- full reads (snapshot JSONs of renault_snapshot.py / "Read everything") ----

@dataclass(frozen=True)
class SnapshotInfo:
    path: pathlib.Path
    label: str
    taken: dt.datetime | None
    answered: int
    total: int

    @property
    def title(self) -> str:
        when = self.taken.strftime("%Y-%m-%d %H:%M") if self.taken else "?"
        return f"{when}  {self.label}  ({self.answered}/{self.total} answered)"


def _snap_requests(snap: dict) -> dict[str, str]:
    out = {}
    for svc, key in (("21", "local_ids"), ("22", "dids")):
        for k, v in (snap.get(key) or {}).items():
            out[svc + k.upper()] = (v.get("payload") or "") if v.get("ok") else ""
    return out


def list_snapshots(dirs=(paths.LOGS / "snapshots", paths.CAR_DATA), min_answered: int = 1) -> list[SnapshotInfo]:
    """Saved full reads, newest first. A file present both in logs/ and car_data/ (the VIN-masked
    copy) is listed once, from car_data, so the screen never needs the raw VIN."""
    import json
    seen: dict[str, SnapshotInfo] = {}
    for d in dirs:
        if not d.is_dir():
            continue
        for p in d.rglob("*.json"):
            if p.parent.name != "snapshots":
                continue
            try:
                snap = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            reqs = _snap_requests(snap)
            answered = sum(1 for v in reqs.values() if v)
            if answered < min_answered:
                continue
            try:
                taken = dt.datetime.strptime(str(snap.get("time", ""))[:15], "%Y%m%d_%H%M%S")
            except ValueError:
                taken = None
            info = SnapshotInfo(p, str(snap.get("label", p.stem)), taken, answered, len(reqs))
            if p.name not in seen or paths.CAR_DATA in p.parents:
                seen[p.name] = info
    return sorted(seen.values(), key=lambda s: (s.taken or dt.datetime.min, s.answered), reverse=True)


def load_snapshot(path: pathlib.Path) -> dict[str, str]:
    """request -> payload ('' when the ECU did not answer it)."""
    import json
    return _snap_requests(json.loads(pathlib.Path(path).read_text(encoding="utf-8")))
