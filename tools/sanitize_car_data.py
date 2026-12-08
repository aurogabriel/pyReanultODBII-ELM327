"""Copy car logs into the repo with the VIN masked, so they can be committed.

The VIN is never written in this file: it is read from a snapshot's 2181 reply
(VIN + CRC), or passed with --vin. Every form in which it appears is masked:
  * ASCII, forwards and reversed (22F190 stores it byte-reversed),
  * hex, upper and lower case, with or without spaces, forwards and reversed.
Raw ISO-TP frames split the VIN across lines, so:
  * in snapshots (.json), the "raw" field of any reply that carried the VIN is dropped;
  * in ELM logs (.log), the reply lines of VIN requests (0902, 2181, 22F190, 22F802)
    are replaced by a marker.
Before anything is written, every output is scanned for any 6-character piece of the
VIN (or 6-byte piece of its hex), forwards and reversed. One hit aborts the whole run.

    python sanitize_car_data.py --out ../car_data/2026-12 --vin-from ../logs/snapshots/<snap>.json FILE...
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys

MASK_CHAR = "X"
VIN_REQUESTS = {"0902", "2181", "22F190", "22F802"}
WINDOW = 6


def vin_from_snapshot(path: str) -> str:
    snap = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    p = snap.get("local_ids", {}).get("81", {}).get("payload") or ""
    if not p.upper().startswith("6181") or len(p) < 4 + 34:
        raise SystemExit(f"no 2181 VIN reply in {path}")
    vin = bytes.fromhex(p[4:4 + 34]).decode("ascii")
    if not re.fullmatch(r"[A-HJ-NPR-Z0-9]{17}", vin):
        raise SystemExit("2181 payload does not look like a VIN")
    return vin


def forms(vin: str) -> list[tuple[str, str]]:
    """(text form, its masked replacement) for every way the VIN can appear."""
    mask = MASK_CHAR * len(vin)
    mask_hex = mask.encode().hex()
    out = []
    for v in (vin, vin[::-1]):
        h = v.encode().hex()
        out += [(v, mask), (h.upper(), mask_hex.upper()), (h.lower(), mask_hex.lower()),
                (" ".join(h[i:i + 2] for i in range(0, len(h), 2)).upper(),
                 " ".join(mask_hex[i:i + 2] for i in range(0, len(mask_hex), 2)).upper())]
    return out


def mask_text(text: str, vin: str) -> str:
    for f, m in forms(vin):
        text = text.replace(f, m)
    return text


def leaks(text: str, vin: str) -> list[str]:
    """Any 6-char piece of the VIN, or 6-byte piece of its hex, forwards or reversed."""
    hits = []
    flat = re.sub(r"\s+", "", text).upper()
    for v in (vin, vin[::-1]):
        h = v.encode().hex().upper()
        for i in range(len(v) - WINDOW + 1):
            if v[i:i + WINDOW] in text:
                hits.append(v[i:i + WINDOW])
        for i in range(0, len(h) - 2 * WINDOW + 1, 2):
            if h[i:i + 2 * WINDOW] in flat:
                hits.append(h[i:i + 2 * WINDOW])
    return hits


def sanitize_json(obj, vin: str):
    """Mask VIN payloads; drop the raw frames of replies that carried it."""
    if isinstance(obj, dict):
        out = {}
        carried = isinstance(obj.get("payload"), str) and mask_text(obj["payload"], vin) != obj["payload"]
        for k, v in obj.items():
            if k == "raw" and carried:
                out[k] = "[raw frames removed: reply carried the VIN]"
            else:
                out[k] = sanitize_json(v, vin)
        return out
    if isinstance(obj, list):
        return [sanitize_json(v, vin) for v in obj]
    if isinstance(obj, str):
        return mask_text(obj, vin)
    return obj


def sanitize_log(text: str, vin: str) -> str:
    """ELM logs: replace the reply lines of VIN requests, then mask what is left."""
    out, in_vin_reply = [], False
    for line in text.splitlines():
        m = re.search(r">>\s*(.+)$", line)
        if m:
            in_vin_reply = m.group(1).strip().upper().replace(" ", "") in VIN_REQUESTS
            out.append(line)
        elif in_vin_reply and "<<" in line:
            out.append(line.split("<<")[0] + "<< [VIN frame removed]")
        else:
            out.append(line)
    return mask_text("\n".join(out) + "\n", vin)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--vin-from", help="snapshot whose 2181 reply holds the VIN")
    g.add_argument("--vin")
    ap.add_argument("files", nargs="+", help="files to copy; paths under logs/ keep their sub-folder")
    a = ap.parse_args()

    vin = a.vin or vin_from_snapshot(a.vin_from)
    out_dir = pathlib.Path(a.out)
    staged = {}
    for f in a.files:
        p = pathlib.Path(f)
        text = p.read_text(encoding="utf-8", errors="replace")
        if p.suffix == ".json":
            clean = json.dumps(sanitize_json(json.loads(text), vin), indent=1)
        elif p.suffix == ".log":
            clean = sanitize_log(text, vin)
        else:
            clean = mask_text(text, vin)
        hits = leaks(clean, vin)
        if hits:
            print(f"ABORT: {p} still contains VIN pieces {sorted(set(hits))[:5]}; nothing written")
            return 1
        sub = "snapshots" if p.parent.name == "snapshots" else ""
        staged[out_dir / sub / p.name] = clean

    for dst, clean in staged.items():
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(clean, encoding="utf-8")
    print(f"{len(staged)} files written to {out_dir}, VIN masked, leak scan clean")
    return 0


if __name__ == "__main__":
    sys.exit(main())
