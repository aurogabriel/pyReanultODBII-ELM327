"""Snapshot of Renault read services (21xx / 22xxxx) plus reference OBD PIDs.

Read-only: sends only `21 xx` (ReadDataByLocalIdentifier), `22 xxxx`
(ReadDataByIdentifier) and mode-01 PIDs to the engine ECU (CAN 7E0 -> 7E8).
Each run writes one JSON file labelled with the engine state, so several
snapshots can later be correlated byte by byte and scored with ddt_fit.py.

usage:
  python renault_snapshot.py --port COM6 --label warm_idle                 # 21 00..FF sweep
  python renault_snapshot.py --port COM6 --label warm_idle --reads v42.txt # list from ddt_fit.py reads
  python renault_snapshot.py --port COM6 --label rev2000 --ids-from logs/snapshots/<file>.json
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import pathlib
import re
import sys

import local_config
from elm_probe import LOG_DIR, Elm, classify

SNAP_DIR = LOG_DIR / "snapshots"

# Reference PIDs (mode 01) whose decoding is standard: used as ground truth.
REF_PIDS = ["0104", "0105", "0106", "0107", "010B", "010C", "010D", "010E",
            "010F", "0111", "0114", "0115", "0142"]

SETUP = ["ATZ", "ATE0", "ATL0", "ATS0", "ATH1", "ATSP6", "ATCAF1"]

READ_RE = re.compile(r"^(21[0-9A-F]{2}|22[0-9A-F]{4})$")


def payload(reply: str, rx_id: str = "7E8") -> str | None:
    """Reassemble an ISO-TP reply (headers on, spaces off) into one hex string."""
    frames = [ln[len(rx_id):] for ln in reply.splitlines() if ln.startswith(rx_id)]
    if not frames:
        return None
    first = frames[0]
    pci = int(first[0], 16)
    if pci == 0:                       # single frame: 0L DATA
        n = int(first[1], 16)
        return first[2:2 + 2 * n]
    if pci == 1:                       # first frame: 1LLL DATA, then 2N consecutive
        n = int(first[1:4], 16)
        data = first[4:]
        for f in frames[1:]:
            data += f[2:]
        return data[:2 * n]
    return None


def read_list(path: str) -> list[str]:
    """21xx / 22xxxx requests from a text file; anything else is rejected."""
    reqs = []
    for ln in pathlib.Path(path).read_text(encoding="utf-8").splitlines():
        c = ln.split("#")[0].strip().upper().replace(" ", "")
        if not c:
            continue
        if not READ_RE.match(c):
            raise ValueError(f"{path}: {c!r} is not a 21xx / 22xxxx read")
        reqs.append(c)
    return list(dict.fromkeys(reqs))


def store_key(req: str) -> tuple[str, str]:
    """'21A0' -> ('local_ids', 'A0'); '22F190' -> ('dids', 'F190')."""
    return ("local_ids", req[2:]) if req.startswith("21") else ("dids", req[2:])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default=local_config.get("port"), help="default: local_config.json")
    ap.add_argument("--baud", type=int, default=38400)
    ap.add_argument("--label", required=True, help="engine state, e.g. cold_idle, warm_idle, rev2000")
    src = ap.add_mutually_exclusive_group()
    src.add_argument("--ids-from", help="previous snapshot: only re-read the requests that answered there")
    src.add_argument("--reads", help="text file of 21xx / 22xxxx requests (e.g. from ddt_fit.py reads)")
    a = ap.parse_args()
    if not a.port:
        ap.error(f"no COM port: {local_config.HINT}")

    if not re.fullmatch(r"[A-Za-z0-9_\-]+", a.label):
        ap.error("label: letters, digits, _ and - only")

    if a.ids_from:
        prev = json.loads(pathlib.Path(a.ids_from).read_text(encoding="utf-8"))
        reqs = [f"21{k}" for k, v in prev.get("local_ids", {}).items() if v.get("ok")]
        reqs += [f"22{k}" for k, v in prev.get("dids", {}).items() if v.get("ok")]
    elif a.reads:
        reqs = read_list(a.reads)
    else:
        reqs = [f"21{x:02X}" for x in range(0x00, 0x100)]

    cmds = SETUP + REF_PIDS + ["ATSH7E0", "ATCRA7E8"] + reqs
    bad = [(c, r) for c in cmds if (r := classify(c))]
    if bad:
        print("REFUSED:", bad)
        return 2

    SNAP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    log_path = SNAP_DIR / f"{stamp}_{a.label}.log"
    out_path = SNAP_DIR / f"{stamp}_{a.label}.json"

    with log_path.open("w", encoding="utf-8") as lf:
        def log(line: str) -> None:
            lf.write(f"{dt.datetime.now():%H:%M:%S.%f} {line}\n")
            lf.flush()

        elm = Elm(a.port, a.baud, log)
        for c in SETUP:
            elm.cmd(c, timeout=5.0)

        result = {"label": a.label, "time": stamp, "port": a.port,
                  "vbat": None, "ref_pids": {}, "local_ids": {}, "dids": {}}
        result["vbat"] = elm.cmd("ATRV", timeout=5.0)

        for pid in REF_PIDS:
            result["ref_pids"][pid] = payload(elm.cmd(pid, timeout=5.0))
        print("reference:", result["ref_pids"])

        elm.cmd("ATSH7E0", timeout=5.0)
        elm.cmd("ATCRA7E8", timeout=5.0)
        for i, req in enumerate(reqs):
            raw = elm.cmd(req, timeout=5.0)
            p = payload(raw)
            positive = "6" + req[1] + req[2:]          # 21A0 -> 61A0, 22F190 -> 62F190
            ok = bool(p) and p.startswith(positive)
            key, sub = store_key(req)
            result[key][sub] = {"ok": ok, "payload": p, "raw": raw}
            if ok:
                print(f"{req} -> {len(p) // 2 - len(req) // 2:3d} B  {p[len(req):]}")
            if i % 32 == 31:
                print(f"... {i + 1}/{len(reqs)}", flush=True)

        # PIDs again at the end, to see how much the engine drifted during the sweep
        result["ref_pids_end"] = {pid: payload(elm.cmd(pid, timeout=5.0)) for pid in REF_PIDS}
        elm.cmd("ATCRA", timeout=5.0)
        elm.cmd("ATD", timeout=5.0)

    out_path.write_text(json.dumps(result, indent=1), encoding="utf-8")
    n_ok = sum(v["ok"] for k in ("local_ids", "dids") for v in result[k].values())
    print(f"{n_ok} of {len(reqs)} requests answered; saved {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
