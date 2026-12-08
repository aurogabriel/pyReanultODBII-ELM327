"""Decode V42 manufacturer DIDs live, with the ECU's own DDT definition.

Same code path as `ddt_fit.py decode` (ddt4all's EcuData.getDisplayValue on the definition
loaded by ddt_fit.load_def), so a field shows here exactly as in the committed decodes. The
database and ddt4all are third-party and never in git: without them the studio still runs and
DIDs stay raw hex.
"""
from __future__ import annotations

import pathlib
import threading
import zipfile
from dataclasses import dataclass

from car_studio import paths

paths.use_tools()

# The definition that fits this ECU (docs/p0130_investigation.md, F1)
DEFINITION = "V42_2A_56_V05_20121127T094220.json"


@dataclass(frozen=True)
class Field:
    request: str
    name: str
    unit: str
    text: str               # what DDT4all shows ('cold sensor', '146')
    value: float | None     # numeric when the field is a number


def _number(v) -> float | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v).strip())
    except (TypeError, ValueError):
        return None


class DdtDecoder:
    def __init__(self, ecu) -> None:
        self._ecu = ecu
        # sentbytes -> [(item name, request data item, EcuData)]
        self._items: dict[str, list] = {}
        for req in ecu.requests.values():
            sb = req.sentbytes.upper()
            if not (len(sb) == 6 and sb.startswith("22")) and not (len(sb) == 4 and sb.startswith("21")):
                continue
            rows = self._items.setdefault(sb, [])
            for name, item in req.dataitems.items():
                data = ecu.data.get(name)
                if data is not None and all(name != r[0] for r in rows):
                    rows.append((name, item, data))
        self._lock = threading.Lock()   # ddt4all objects are not known to be thread-safe

    @classmethod
    def load(cls, db: str | None, ddt4all_src: str | None) -> tuple["DdtDecoder | None", str]:
        """(decoder, '') or (None, reason). Never raises: the studio runs without it."""
        if not db or not pathlib.Path(db).is_file():
            return None, "DDT database not configured (local_config.json 'db')"
        if not ddt4all_src or not pathlib.Path(ddt4all_src).is_dir():
            return None, "ddt4all not configured (local_config.json 'ddt4all')"
        try:
            import ddt_fit
            EcuFile = ddt_fit.import_ddt4all(ddt4all_src)
            with zipfile.ZipFile(db) as zf:
                name = next((n for n in zf.namelist() if pathlib.Path(n).name == DEFINITION), None)
                if not name:
                    return None, f"{DEFINITION} not in the DDT database"
                return cls(ddt_fit.load_def(EcuFile, zf, name)), ""
        except Exception as exc:  # noqa: BLE001 - third-party code; report, keep running
            return None, f"DDT load failed: {exc!r}"

    def read_requests(self) -> list[str]:
        """Every 21xx / 22xxxx read of the definition (same set as ddt_fit.py reads)."""
        return sorted(self._items)

    def fields_of(self, request: str) -> list[tuple[str, str]]:
        """(field name, unit) of every field a read carries, in definition order."""
        return [(n, data.unit or "") for n, _item, data in self._items.get(request.upper(), [])]

    def label(self, key: str) -> tuple[str, str] | None:
        """(field name, unit) of a values() key."""
        req, _, name = key.partition(":")
        rows = self._items.get(req.upper(), [])
        for n, _item, data in rows:
            if (name and n == name) or (not name and len(rows) == 1):
                return n, data.unit or ""
        return None

    def knows(self, request: str) -> bool:
        return request.upper() in self._items

    def decode(self, request: str, payload: str | None) -> list[Field]:
        """Every field of one reply; [] when the reply is absent or negative."""
        sb = request.upper()
        if not payload or not payload.upper().startswith("6" + sb[1:]):
            return []
        out = []
        with self._lock:
            for name, item, data in self._items.get(sb, []):
                try:
                    v = data.getDisplayValue(payload, item, self._ecu.endianness)
                except (ValueError, TypeError, ZeroDivisionError, IndexError):
                    v = None
                if v is None:
                    continue
                out.append(Field(sb, name, data.unit or "", str(v).strip(), _number(v)))
        return out

    def value_key(self, req: str, name: str) -> str:
        """Key of one field in values(): the request alone when the read has a single field."""
        req = req.upper()
        return req if len(self._items.get(req, [])) == 1 else f"{req}:{name}"

    def values(self, raw: dict[str, str]) -> dict[str, float]:
        """Numeric DID values of one cycle. Key: the request ('222449') when the reply has one
        field, else 'request:field name'."""
        out: dict[str, float] = {}
        for req, payload in raw.items():
            if not self.knows(req):
                continue
            fields = self.decode(req, payload)
            for f in fields:
                if f.value is not None:
                    out[self.value_key(req, f.name)] = f.value
        return out
