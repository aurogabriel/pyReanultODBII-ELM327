"""Score DDT4all ECU definitions against a service-21 sweep captured from the car.

The DDT4all database (a zip of JSON ECU definitions) is read in place and never
copied into this repo. Decoding reuses ddt4all's own EcuFile / EcuRequest /
EcuData classes, so a field is decoded exactly as DDT4all would show it.

A definition "fits" only when:
  * its autoident (supplier / soft / version) agrees with the ECU's 2180 reply,
  * the 21xx / 22xxxx reads it defines are the ones the ECU answered, with the
    lengths the definition expects (minbytes), and
  * the fields it decodes as rpm, coolant temperature, intake air temperature,
    manifold pressure and battery voltage agree with the standard OBD PIDs read
    in the same snapshot.

usage:
  python ddt_fit.py --db "<path>/ecu 6897 ECU.zip" --ddt4all <ddt4all>/src scan
  python ddt_fit.py --db ... --ddt4all ... reads <definition>.json reads.txt   # for renault_snapshot --reads
  python ddt_fit.py --db ... --ddt4all ... fit logs/snapshots/<a>.json [<b>.json ...] [--top 10]
  python ddt_fit.py --db ... --ddt4all ... decode <definition>.json logs/snapshots/<snap>.json
"""
from __future__ import annotations

import argparse
import gettext
import json
import pathlib
import sys
import tempfile
import types
import unicodedata
import zipfile

import local_config

CACHE = pathlib.Path(__file__).resolve().parent.parent / "logs" / "ddt_candidates.json"

# Engine ECU functional address in Renault diagnostics.
ENGINE_FUNCADDR = "7A"


def import_ddt4all(src: str):
    """Import ddt4all's ECU classes without its hardware and config side effects.

    ecu_file imports ddt4all.core.elm.elm (needs pyusb, opens devices) and
    ddt4all.options (writes a config.json on import). Neither is needed to decode
    a stored reply, so both are replaced by stubs before the import.
    """
    sys.path.insert(0, src)
    opts = types.ModuleType("ddt4all.options")
    opts.translator = lambda *a, **k: gettext.NullTranslations().gettext
    opts.debug = False
    opts.simulation_mode = True
    opts.elm = None
    elm_pkg = types.ModuleType("ddt4all.core.elm")
    elm = types.ModuleType("ddt4all.core.elm.elm")
    elm_pkg.elm = elm
    sys.modules["ddt4all.options"] = opts
    sys.modules["ddt4all.core.elm"] = elm_pkg
    sys.modules["ddt4all.core.elm.elm"] = elm
    import ddt4all.core  # the stubs are attached to the real packages
    ddt4all.options = opts
    ddt4all.core.elm = elm_pkg
    from ddt4all.core.ecu.ecu_file import EcuFile
    return EcuFile


def norm(s: str | None) -> str:
    s = s or ""
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c)).lower()


def load_def(EcuFile, zf: zipfile.ZipFile, name: str):
    """EcuFile only reads from a path, so write the member to a temp file first.

    This database never carries "scaled": true. ddt4all applies step / offset /
    divideby only to scaled items, so as shipped every numeric value would come out
    as raw hex. Items that say "scaled": false explicitly are enumerations or raw
    hex; items with the key absent are the numeric ones, so they are marked scaled.
    """
    raw = zf.read(name)
    with tempfile.TemporaryDirectory() as td:
        p = pathlib.Path(td) / pathlib.Path(name).name
        p.write_bytes(raw)
        ecu = EcuFile(str(p), isfile=True)
    for k, v in json.loads(raw).get("data", {}).items():
        if "scaled" not in v and not v.get("bytesascii") and not v.get("lists") and k in ecu.data:
            ecu.data[k].scaled = True
    return ecu


def is_read_request(sb: str) -> bool:
    """21xx ReadDataByLocalIdentifier or 22xxxx ReadDataByIdentifier, nothing else."""
    sb = sb.upper()
    return (len(sb) == 4 and sb.startswith("21")) or (len(sb) == 6 and sb.startswith("22"))


def reads_of(defn: dict) -> dict[str, int]:
    """Read requests (21xx / 22xxxx) of a raw JSON definition -> minbytes."""
    out = {}
    for r in defn.get("requests", []):
        sb = r.get("sentbytes", "").upper()
        if is_read_request(sb):
            out[sb] = max(out.get(sb, 0), int(r.get("minbytes", 0) or 0))
    return out


def answered_reads(snap: dict) -> tuple[set[str], dict[str, str]]:
    """(requests that were sent, request -> positive reply payload) from a snapshot."""
    swept, ok = set(), {}
    for svc, key in (("21", "local_ids"), ("22", "dids")):
        for k, v in snap.get(key, {}).items():
            req = svc + k.upper()
            swept.add(req)
            if v.get("ok"):
                ok[req] = v["payload"]
    return swept, ok


def scan(db: str) -> list[dict]:
    """Every definition at the engine functional address with 21xx or 22xxxx reads."""
    cands = []
    with zipfile.ZipFile(db) as zf:
        for name in zf.namelist():
            if not name.endswith(".json"):
                continue
            try:
                d = json.loads(zf.read(name))
            except (ValueError, UnicodeDecodeError):
                continue
            obd = d.get("obd") if isinstance(d, dict) else None
            if not obd or str(obd.get("funcaddr", "")).upper() != ENGINE_FUNCADDR:
                continue
            reads = reads_of(d)
            if not reads:
                continue
            idents = sorted({(a.get("supplier", "").strip(), a.get("soft", "").strip(),
                              a.get("version", "").strip(), str(a.get("diagversion", "")).strip())
                             for a in d.get("autoidents", [])})
            cands.append({"name": name, "protocol": obd.get("protocol"),
                          "send_id": obd.get("send_id"), "recv_id": obd.get("recv_id"),
                          "ecuname": d.get("ecuname", ""), "autoidents": idents, "reads": reads})
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(json.dumps(cands, indent=0), encoding="utf-8")
    return cands


# ---- reference values from standard OBD PIDs (SAE J1979 formulas) ----------

def obd_refs(snap: dict) -> dict[str, float]:
    p = snap.get("ref_pids", {})

    def data(pid: str) -> bytes | None:
        v = p.get(pid)
        if not v or not v.upper().startswith("41" + pid[2:].upper()):
            return None
        return bytes.fromhex(v[4:])

    refs = {}
    if (b := data("010C")) and len(b) >= 2:
        refs["rpm"] = (b[0] * 256 + b[1]) / 4
    if (b := data("0105")):
        refs["coolant"] = b[0] - 40
    if (b := data("010F")):
        refs["iat"] = b[0] - 40
    if (b := data("010B")):
        refs["map_kpa"] = float(b[0])
    if (b := data("0142")) and len(b) >= 2:
        refs["battery"] = (b[0] * 256 + b[1]) / 1000
    if (b := data("010D")):
        refs["speed"] = float(b[0])
    return refs


def classify_field(name: str, unit: str) -> str | None:
    """Which reference quantity a DDT data item claims to be (French/English names)."""
    n, u = norm(name), norm(unit).replace("deg", "").replace("\u00b0", "").strip()
    skip = ("consigne", "correction", "seuil", "adaptat", "moyen", "diagnostic", "setpoint",
            "set-point", "voltage", "tension", "parked", "reference", "stored", "before",
            "no load", "boost", "offset", "model", "average", "maximum", "minimum", "threshold",
            "gearbox", "memoriz", "- can", "- wire")
    if u in ("v", "volt") and ("batterie" in n or "battery" in n):
        # battery voltage is itself a voltage: only the generic exclusions apply here
        return None if any(w in n for w in skip if w not in ("voltage", "tension")) else "battery"
    if any(w in n for w in skip):
        return None  # setpoints, thresholds, raw voltages and averages are not the measured value
    if u in ("tr/min", "rpm") and ("regime moteur" in n or "engine speed" in n):
        return "rpm"
    if u in ("c",) or "temp" in n:
        if "eau" in n or "coolant" in n or "water" in n:
            return "coolant"
        if "air" in n and "manifold" not in n and "collecteur" not in n:
            return "iat"
    if u in ("mb", "mbar", "hpa") and (("collecteur" in n and "pression" in n)
                                        or ("manifold" in n and "pressure" in n)):
        return "map_mbar"
    if u == "kpa" and ("collecteur" in n or "manifold" in n):
        return "map_kpa"
    if u == "km/h" and (("vitesse" in n and "vehicule" in n) or "vehicle speed" in n):
        return "speed"
    return None


def ecu_ident(snap: dict) -> dict | None:
    """2180 identification parsed the way ddt4all's ecu_scanner.check_ecu does."""
    v = snap.get("local_ids", {}).get("80", {})
    if not v.get("ok"):
        return None
    r = bytes.fromhex(v["payload"])
    if len(r) >= 20:
        return {"diagversion": r[7], "supplier": r[8:12].decode("latin-1"),
                "soft": r[16:18].hex().upper(), "version": r[18:20].hex().upper()}
    if len(r) >= 15:
        return {"diagversion": r[2], "supplier": r[3:7].decode("latin-1"),
                "soft": r[7:11].hex().upper(), "version": r[11:15].hex().upper()}
    return None


def ident_match(ident: dict | None, autoidents: list) -> str:
    """'exact' / 'supplier+soft' (ddt4all's approximate rule) / 'supplier' / 'none' / '?'."""
    if not ident or not autoidents:
        return "?"
    best = "none"
    for sup, soft, ver, _diag in autoidents:
        if not sup or not ident["supplier"].strip().startswith(sup):
            continue
        if soft and ident["soft"].startswith(soft):
            if ver and ident["version"].startswith(ver):
                return "exact"
            best = "supplier+soft"
        elif best == "none":
            best = "supplier"
    return best


TOL = {"rpm": lambda r: max(50.0, 0.03 * r), "coolant": lambda r: 1.5, "iat": lambda r: 2.0,
       "map_kpa": lambda r: 3.0, "battery": lambda r: 0.4, "speed": lambda r: 2.0}

# DIDs $EFxx hold the OBD freeze frame of the stored DTC, not live values. In V42_2A_56
# 22EF02 is "DTC that caused required freeze frame data storage". On the car (2026-12-08),
# EF05/06/07/0B/0C matched the mode-02 freeze frame of P0130 field by field. A frozen value
# compared with a live PID gives a false BAD, or a false OK by coincidence.
FROZEN_REQ_PREFIXES = ("22EF",)
FROZEN_NAME_WORDS = ("freeze", "fige", "figee", "snapshot")


def is_frozen(req: str, item: str) -> bool:
    return req.upper().startswith(FROZEN_REQ_PREFIXES) or any(w in norm(item) for w in FROZEN_NAME_WORDS)


# Score weights. Coverage of the read set dominates: it is what tells definitions apart.
# A value check that passes adds little, because rpm/coolant/speed/MAP/IAT use the same DIDs
# (2001, 2002, 2003, 240B, F40F) in dozens of Renault definitions from several suppliers. A
# failing value check is strong evidence against the layout.
W_COVERAGE, W_OK, W_BAD = 10.0, 0.5, 5.0
IDENT_PTS = {"exact": 4, "supplier+soft": 3, "supplier": 1}
# Below this fraction of a definition's reads actually swept, its rank is not reliable.
MIN_TESTED = 0.8


def decode_all(ecu, snap: dict) -> list[dict]:
    """Decode every answered 21xx reply with every request the definition has for it."""
    rows = []
    _, answered = answered_reads(snap)
    for rname, req in ecu.requests.items():
        sb = req.sentbytes.upper()
        if not is_read_request(sb) or sb not in answered:
            continue
        stream = answered[sb]
        for item_name, item in req.dataitems.items():
            data = ecu.data.get(item_name)
            if data is None:
                continue
            try:
                val = data.getDisplayValue(stream, item, ecu.endianness)
            except (ValueError, TypeError, ZeroDivisionError):
                val = None
            rows.append({"req": sb, "request": rname, "item": item_name,
                         "byte": item.firstbyte, "bit": item.bitoffset,
                         "unit": data.unit, "value": val})
    return rows


def merged_reads(snaps: list[dict]) -> tuple[set[str], dict[str, str]]:
    """Union of swept requests and answered payloads over several snapshots (first answer wins)."""
    swept, ok = set(), {}
    for s in snaps:
        sw, pl = answered_reads(s)
        swept |= sw
        for k, v in pl.items():
            ok.setdefault(k, v)
    return swept, ok


def fit_one(EcuFile, zf, cand: dict, snaps: list[dict]) -> dict:
    """Score one definition against one or more snapshots of the same ECU.

    Structure (which reads answer, with which length) uses the union of all snapshots,
    so sweeps of different read lists combine. Each value check compares a decoded
    field with the OBD PIDs of the snapshot the reply came from.
    """
    swept, payloads = merged_reads(snaps)
    answered = {k: len(v) // 2 for k, v in payloads.items()}
    # Only requests that were actually sent count against a definition: a partial
    # sweep must not penalise definitions for requests nobody made.
    lids = {k: v for k, v in cand["reads"].items() if k in swept}
    hits = sorted(set(lids) & set(answered))
    len_ok = [l for l in hits if answered[l] >= lids[l]]
    len_exact = [l for l in hits if answered[l] == lids[l]]
    res = {"name": cand["name"], "protocol": cand["protocol"], "send_id": cand["send_id"],
           "defined": len(lids), "unswept": len(cand["reads"]) - len(lids),
           "tested": len(lids) / max(1, len(cand["reads"])),
           "autoidents": cand.get("autoidents", []),
           "answered": len(answered), "hits": hits,
           "missing": sorted(set(lids) - set(answered)), "extra": sorted(set(answered) - set(lids)),
           "len_ok": len(len_ok), "len_exact": len(len_exact), "checks": {},
           "ident": ident_match(next((i for s in snaps if (i := ecu_ident(s))), None),
                                cand.get("autoidents", []))}
    ident_pts = IDENT_PTS.get(res["ident"], 0)
    if not hits:
        res["coverage"] = 0.0
        res["score"] = float(ident_pts)
        return res

    ecu = load_def(EcuFile, zf, cand["name"])
    for snap in snaps:
        refs = obd_refs(snap)
        for row in decode_all(ecu, snap):
            if is_frozen(row["req"], row["item"]):
                continue
            q = classify_field(row["item"], row["unit"])
            if q is None or row["value"] is None:
                continue
            try:
                v = float(row["value"])
            except ValueError:
                continue
            if q == "map_mbar":
                q, v = "map_kpa", v / 10.0
            if q not in refs:
                continue
            ok = abs(v - refs[q]) <= TOL[q](refs[q])
            prev = res["checks"].get(q)
            if prev is None or (ok and not prev["ok"]):
                res["checks"][q] = {"ok": ok, "ddt": v, "obd": refs[q], "item": row["item"], "req": row["req"]}

    n_ok = sum(c["ok"] for c in res["checks"].values())
    n_bad = sum(not c["ok"] for c in res["checks"].values())
    res["coverage"] = len(hits) / max(1, len(set(lids) | set(answered)))
    res["score"] = round(ident_pts + W_COVERAGE * res["coverage"] + res["len_exact"] / len(hits)
                         + W_OK * n_ok - W_BAD * n_bad, 3)
    return res


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=local_config.get("db"),
                    help="DDT4all ECU database zip (default: local_config.json)")
    ap.add_argument("--ddt4all", default=local_config.get("ddt4all"),
                    help="ddt4all 'src' directory (default: local_config.json)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("scan")
    f = sub.add_parser("fit", help="rank definitions; give every sweep of the same ECU so their reads combine")
    f.add_argument("snapshot", nargs="+")
    f.add_argument("--top", type=int, default=10)
    d = sub.add_parser("decode")
    d.add_argument("definition")
    d.add_argument("snapshot")
    r = sub.add_parser("reads", help="write a definition's 21xx/22xxxx read requests, one per line")
    r.add_argument("definition")
    r.add_argument("out")
    a = ap.parse_args()
    if not a.db:
        ap.error(f"no DDT database zip: {local_config.HINT}")
    if a.cmd in ("fit", "decode") and not a.ddt4all:
        ap.error(f"no ddt4all src directory: {local_config.HINT}")

    if a.cmd == "scan":
        c = scan(a.db)
        print(f"{len(c)} definitions at address {ENGINE_FUNCADDR} have 21xx/22xxxx reads; cached in {CACHE}")
        return 0

    if a.cmd == "reads":
        with zipfile.ZipFile(a.db) as zf:
            name = next((n for n in zf.namelist() if pathlib.Path(n).name == a.definition), None)
            if not name:
                print("definition not in the zip:", a.definition)
                return 2
            reads = sorted(reads_of(json.loads(zf.read(name))))
        # only read services leave this function, by construction of reads_of()
        pathlib.Path(a.out).write_text("\n".join(reads) + "\n", encoding="ascii")
        print(f"{len(reads)} read requests -> {a.out}")
        return 0

    EcuFile = import_ddt4all(a.ddt4all)
    zf = zipfile.ZipFile(a.db)

    if a.cmd == "decode":
        snap = json.loads(pathlib.Path(a.snapshot).read_text(encoding="utf-8"))
        name = next((n for n in zf.namelist() if pathlib.Path(n).name == a.definition), None)
        if not name:
            print("definition not in the zip:", a.definition)
            return 2
        for row in decode_all(load_def(EcuFile, zf, name), snap):
            print(f"{row['req']:7} b{row['byte']:>3}.{row['bit']} {str(row['value']):>14} "
                  f"{row['unit'] or '':8} {row['item']}")
        return 0

    cands = json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.exists() else scan(a.db)
    snaps = [json.loads(pathlib.Path(p).read_text(encoding="utf-8")) for p in a.snapshot]
    for p, s in zip(a.snapshot, snaps):
        print(f"{pathlib.Path(p).name}: OBD reference {obd_refs(s)}")
    print("ECU 2180 ident:", next((i for s in snaps if (i := ecu_ident(s))), None))
    print(f"score = ident(4/3/1) + {W_COVERAGE:g}*coverage + exact-length fraction "
          f"+ {W_OK:g}*OK - {W_BAD:g}*BAD; frozen ($EFxx) fields are not checked")
    results = sorted((fit_one(EcuFile, zf, c, snaps) for c in cands),
                     key=lambda r: r["score"], reverse=True)
    for r in results[:a.top]:
        print(f"\n{r['score']:7.2f}  {r['name']}  ({r['protocol']} {r['send_id'] or ''})  "
              f"coverage {r['coverage']:.3f}")
        if r["tested"] < MIN_TESTED:
            print(f"         WARNING: only {r['tested']:.0%} of its reads were swept; rank not reliable. "
                  f"Sweep its list with renault_snapshot --reads.")
        print(f"         ident match: {r['ident']}; autoidents (supplier, soft, version, diag): "
              f"{r['autoidents'][:3]}{' ...' if len(r['autoidents']) > 3 else ''}")
        print(f"         reads hit {len(r['hits'])}/{r['defined']} defined+swept "
              f"({r['unswept']} defined but not swept), {r['answered']} answered; "
              f"length exact {r['len_exact']}, >=min {r['len_ok']}")
        print(f"         missing {' '.join(r['missing']) or '-'} | extra {' '.join(r['extra']) or '-'}")
        for q, c in r["checks"].items():
            print(f"         {'OK ' if c['ok'] else 'BAD'} {q:8} ddt={c['ddt']:<9g} obd={c['obd']:<9g} "
                  f"{c['req']} {c['item']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
