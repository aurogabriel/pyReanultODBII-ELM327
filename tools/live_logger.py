"""Read-only live logger: polls OBD PIDs and engine-ECU DIDs in a loop and writes a CSV.

Every request goes through elm_probe.classify(), so only read services can be sent.
Raw payloads are always written; a few well-known OBD PIDs are also decoded.

    python live_logger.py --port COM6 --label warmup --minutes 25
    python live_logger.py --drive --label br_trip --minutes 120    # road test

Stop early with Ctrl-C; the CSV is flushed after every cycle.

--drive adds speed, load and throttle, checks the MIL and DTCs (0101, 03, 07) every
--dtc-every seconds into a second CSV, reconnects after a Bluetooth drop, and keeps
Windows from sleeping while it runs (closing the lid can still suspend the laptop).
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import sys
import time

import serial

import local_config
from elm_probe import LOG_DIR, Elm, classify
from renault_snapshot import SETUP as SNAP_SETUP, payload

# payload() needs headers on and spaces off, so reuse the snapshot setup exactly
SETUP = SNAP_SETUP + ["ATSH7E0", "ATCRA7E8"]

# Default set: short, for the P0130 cold-start log (~18 requests, about 4 s per cycle).
# OBD: fuel system status, coolant, STFT, LTFT, MAP, rpm, O2 B1S1 (V + trim)
DEFAULT_PIDS = ["0103", "0105", "0106", "0107", "010B", "010C", "0114"]
# V42_2A_56 DIDs (the ECU's definition, verified 2026-12-08; decode offline with
# ddt_fit decode): 2449 / 244A O2 upstream / downstream mV, 244B O2 upstream heater PWM,
# 2506 heater strategy progress, 2507 heater strategy, 284E richness regulation status,
# 2850 richness correction, 2854..2857 injection time cyl 1..4
DEFAULT_DIDS = ["222449", "22244A", "22244B", "222506", "222507", "22284E", "222850",
                "222854", "222855", "222856", "222857"]

# --drive adds speed, engine load and throttle (about 5 s per cycle with the default DIDs)
DRIVE_PIDS = DEFAULT_PIDS + ["0104", "010D", "0111"]
# Status checks for --dtc-every: MIL + DTC count, stored DTCs, pending DTCs
DTC_REQS = ["0101", "03", "07"]

# Longer optional set: --pids/--dids with these lists (about 7 s per cycle)
FULL_PIDS = ["0103", "0104", "0105", "0106", "0107", "010B", "010C", "010D", "010E",
             "010F", "0111", "0114", "0115"]
FULL_DIDS = DEFAULT_DIDS + ["222001", "222002", "22244C", "222851", "222852", "222804",
                            "222841", "222842", "222843", "222844", "222872"]
# Mode-01 PIDs the logger can decode into the CSV
DECODED_PIDS = set(FULL_PIDS)


def decode_obd(pid: str, p: str | None) -> str:
    """Decode a J1979 mode-01 reply payload (e.g. '410C1F40'); '' if unknown or absent."""
    if not p or not p.startswith("41" + pid[2:]):
        return ""
    d = bytes.fromhex(p[4:])
    a = d[0] if d else 0
    b = d[1] if len(d) > 1 else 0
    match pid:
        case "0103":
            return {1: "OL", 2: "CL", 4: "OL-drive", 8: "OL-fault", 16: "CL-fault"}.get(a, f"0x{a:02X}")
        case "0104" | "0111":
            return f"{a * 100 / 255:.1f}"
        case "0105" | "010F":
            return str(a - 40)
        case "0106" | "0107":
            return f"{(a - 128) * 100 / 128:.1f}"
        case "010B" | "010D":
            return str(a)
        case "010C":
            return f"{(a * 256 + b) / 4:.0f}"
        case "010E":
            return f"{a / 2 - 64:.1f}"
        case "0114" | "0115":
            return f"{a * 5:.0f}mV/{(b - 128) * 100 / 128:.1f}%" if b != 0xFF else f"{a * 5:.0f}mV"
    return ""


def decode_dtcs(p: str | None) -> str:
    """CAN mode 03/07 payload ('43 NN code...' or '47 NN ...') to 'P0130 P0325'; '' if none."""
    if not p or len(p) < 4 or p[:2] not in ("43", "47"):
        return ""
    codes = []
    for i in range(4, len(p) - 3, 4):
        v = int(p[i:i + 4], 16)
        if v:
            codes.append("PCBU"[v >> 14] + f"{(v >> 12) & 3}{v & 0xFFF:03X}")
    return " ".join(codes)


def decode_mil(p: str | None) -> str:
    """Mode 01 PID 01 payload to 'MIL on, 1 DTC'; '' if absent."""
    if not p or not p.startswith("4101") or len(p) < 6:
        return ""
    a = int(p[4:6], 16)
    return f"MIL {'on' if a & 0x80 else 'off'}, {a & 0x7F} DTC"


class KeepAwake:
    """Ask Windows not to sleep while logging (no-op elsewhere). Lid close still suspends."""
    ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001

    def __enter__(self):
        if sys.platform == "win32":
            import ctypes
            ctypes.windll.kernel32.SetThreadExecutionState(self.ES_CONTINUOUS | self.ES_SYSTEM_REQUIRED)
        return self

    def __exit__(self, *exc):
        if sys.platform == "win32":
            import ctypes
            ctypes.windll.kernel32.SetThreadExecutionState(self.ES_CONTINUOUS)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default=local_config.get("port"), help="default: local_config.json")
    ap.add_argument("--baud", type=int, default=38400)
    ap.add_argument("--label", default="live")
    ap.add_argument("--minutes", type=float, default=20.0, help="stop after this many minutes")
    ap.add_argument("--pids", nargs="*", default=None, help="default: DEFAULT_PIDS (DRIVE_PIDS with --drive)")
    ap.add_argument("--dids", nargs="*", default=DEFAULT_DIDS)
    ap.add_argument("--drive", action="store_true",
                    help="road test: speed/load/throttle, DTC checks, reconnect, no sleep")
    ap.add_argument("--dtc-every", type=float, default=None, metavar="S",
                    help="seconds between MIL/DTC checks; 0 = off (default: 60 with --drive, else 0)")
    a = ap.parse_args()
    if not a.port:
        ap.error(f"no COM port: {local_config.HINT}")
    if a.pids is None:
        a.pids = DRIVE_PIDS if a.drive else DEFAULT_PIDS
    if a.dtc_every is None:
        a.dtc_every = 60.0 if a.drive else 0.0

    reqs = [r.upper() for r in a.pids + a.dids]
    bad = [(r, why) for r in reqs + DTC_REQS if (why := classify(r))]
    if bad:
        print("REFUSED:", bad)
        return 2

    LOG_DIR.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    csv_path = LOG_DIR / f"live_{stamp}_{a.label}.csv"
    raw_path = LOG_DIR / f"live_{stamp}_{a.label}.log"

    cols = ["time", "t_s"]
    for r in reqs:
        cols.append(r)
        if r in DECODED_PIDS:
            cols.append(r + "_dec")

    dtc_path = LOG_DIR / f"live_{stamp}_{a.label}_dtc.csv"
    with raw_path.open("w", encoding="utf-8") as lf, csv_path.open("w", newline="", encoding="utf-8") as cf, \
            KeepAwake():
        def log(line: str) -> None:
            lf.write(f"{dt.datetime.now():%H:%M:%S.%f} {line}\n")

        def connect() -> Elm:
            elm = Elm(a.port, a.baud, log)
            for c in SETUP:
                elm.cmd(c, timeout=5.0)
            return elm

        w = csv.DictWriter(cf, fieldnames=cols)
        w.writeheader()
        df = dtc_path.open("w", newline="", encoding="utf-8") if a.dtc_every > 0 else None
        dw = None
        if df:
            dw = csv.DictWriter(df, fieldnames=["time", "t_s", "0101", "mil", "03", "stored", "07", "pending"])
            dw.writeheader()
        t0 = time.monotonic()
        next_dtc = t0
        last_dtc = None
        n = 0
        empty = 0
        elm = None
        try:
            while time.monotonic() - t0 < a.minutes * 60:
                try:
                    if elm is None:
                        elm = connect()
                        log("connected")
                    if dw and time.monotonic() >= next_dtc:
                        next_dtc = time.monotonic() + a.dtc_every
                        d = {"time": f"{dt.datetime.now():%H:%M:%S}", "t_s": f"{time.monotonic() - t0:.1f}"}
                        for r in DTC_REQS:
                            d[r] = payload(elm.cmd(r, timeout=2.0)) or ""
                        d["mil"], d["stored"], d["pending"] = decode_mil(d["0101"]), decode_dtcs(d["03"]), decode_dtcs(d["07"])
                        dw.writerow(d)
                        df.flush()
                        state = (d["mil"], d["stored"], d["pending"])
                        if any(state):
                            if state != last_dtc:
                                print(f"*** {d['time']} DTC: {d['mil']} | stored: {d['stored'] or '-'} | "
                                      f"pending: {d['pending'] or '-'}", flush=True)
                            last_dtc = state
                    row = {"time": f"{dt.datetime.now():%H:%M:%S.%f}"[:-3], "t_s": f"{time.monotonic() - t0:.1f}"}
                    for r in reqs:
                        p = payload(elm.cmd(r, timeout=2.0))
                        row[r] = p or ""
                        if r in DECODED_PIDS:
                            row[r + "_dec"] = decode_obd(r, p)
                except (serial.SerialException, OSError) as e:
                    # Bluetooth drop: keep what was written, wait, reopen the port
                    print(f"link lost ({e}); reconnecting in 5 s", flush=True)
                    log(f"link lost: {e}")
                    try:
                        if elm:
                            elm.ser.close()
                    except Exception:
                        pass
                    elm = None
                    time.sleep(5)
                    continue
                w.writerow(row)
                cf.flush()
                lf.flush()
                n += 1
                # a cycle with no answer at all: ignition off or adapter lost the bus; re-init after 3
                empty = 0 if any(row[r] for r in reqs) else empty + 1
                if empty >= 3:
                    print("no answers for 3 cycles; re-initialising the adapter", flush=True)
                    log("no answers for 3 cycles: re-init")
                    elm.ser.close()
                    elm = None
                    empty = 0
                    time.sleep(2)
                    continue
                summary = " ".join(f"{r[2:]}={row[r + '_dec']}"
                                   for r in ("010D", "0105", "010C", "0104", "0103", "0106", "0107", "0114")
                                   if r in reqs)
                print(f"{row['t_s']:>7}s {summary}", flush=True)
        except KeyboardInterrupt:
            pass
        if elm:
            try:
                elm.cmd("ATD", timeout=5.0)
                elm.ser.close()
            except (serial.SerialException, OSError):
                pass
        if df:
            df.close()

    print(f"{n} cycles; saved {csv_path}" + (f" and {dtc_path}" if a.dtc_every > 0 else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
