"""Acquisition: one thread owns the adapter, polls the car, records CSV, keeps live state.

Behaviour matches tools/live_logger.py --drive, which it reuses (request lists, decoders,
setup, keep-awake):
  * every request goes through elm_probe.classify() right before it is sent: read services
    only, whatever list the caller passes;
  * a Bluetooth drop (SerialException / OSError) closes the port, waits RECONNECT_WAIT_S and
    reopens; the CSV keeps everything already written;
  * EMPTY_CYCLES_REINIT cycles without a single answer (ignition off, adapter lost the bus)
    re-initialise the adapter;
  * MIL / stored / pending DTCs are read every dtc_every_s into a second CSV, so the moment a
    code sets is on the same time base as the live data.

Only this thread touches the serial port. The UI talks to it through start/stop/mark and the
job queue (DTC read, freeze frame) and reads copies through snapshot()/history(): no UI code
ever runs here and no serial I/O ever runs on the UI thread.
"""
from __future__ import annotations

import collections
import csv
import datetime as dt
import json
import pathlib
import queue
import threading
import time
from dataclasses import dataclass, field, replace
from typing import Callable

from car_studio import paths
from car_studio.service import obd_info, signals

paths.use_tools()

import serial  # noqa: E402
from serial.tools import list_ports  # noqa: E402

import live_logger as ll  # noqa: E402
from elm_probe import Elm, classify  # noqa: E402
from renault_snapshot import REF_PIDS, SNAP_DIR, payload, read_list, store_key  # noqa: E402

LINK_ERRORS = (serial.SerialException, OSError)
RECONNECT_WAIT_S = 5.0
EMPTY_CYCLES_REINIT = 3
REQ_TIMEOUT_S = 2.0
HISTORY_MAX = 20000          # samples kept in memory (~27 h at 5 s per cycle)
LINK_LOG_MAX = 400           # exchange lines kept for the Log view

# Mode 02 freeze frame 0: the DTC that stored it, then the PIDs this ECU answers in mode 01
FREEZE_DTC_REQ = "020200"
FREEZE_FRAME_REQS = [FREEZE_DTC_REQ] + [f"02{p}00" for p in
                                        ("03", "04", "05", "06", "07", "0B", "0C", "0D", "0E", "0F", "11")]


# Every read of the V42 definition, as ddt_fit.py reads wrote it (used when the DDT database is
# not configured on this PC; with it, the definition's own list is used)
FULL_READ_LIST = paths.CAR_DATA / "2026-12" / "reads_V42_2A_56.txt"


def full_read_list(decoder=None) -> list[str]:
    reqs = decoder.read_requests() if decoder is not None else read_list(str(FULL_READ_LIST))
    return [r for r in reqs if classify(r) is None]


def available_ports() -> list[tuple[str, str]]:
    """[(device, description)] sorted by device."""
    return sorted(((p.device, p.description or "") for p in list_ports.comports()), key=lambda x: x[0])


def link_error_text(exc: BaseException) -> str:
    """A link error as the user can act on it."""
    s = str(exc)
    if "PermissionError" in s or "Acesso negado" in s or "Access is denied" in s:
        return "Port busy: another program has it open (live_logger, ddt4all?)"
    # Windows' answer when a paired Bluetooth device does not respond (off / out of range):
    # ERROR_SEM_TIMEOUT, "The semaphore timeout period has expired" (pt-BR "tempo limite do semáforo")
    if "semaphore" in s.lower() or "semáforo" in s.lower():
        return "Adapter not answering: turn the ignition on and keep the PC near the car"
    if "FileNotFoundError" in s or "could not open port" in s:
        return "Port not found: adapter off or not paired"
    return f"Link lost: {s}"


@dataclass
class AcqConfig:
    port: str
    baud: int = 38400
    pids: list[str] = field(default_factory=lambda: list(ll.DRIVE_PIDS))
    dids: list[str] = field(default_factory=lambda: list(ll.DEFAULT_DIDS))
    dtc_every_s: float = 60.0
    battery: bool = True
    label: str = "studio"
    out_dir: pathlib.Path = paths.LOGS

    def requests(self) -> list[str]:
        return [r.strip().upper() for r in self.pids + self.dids if r.strip()]


@dataclass(frozen=True)
class Sample:
    t_s: float
    wall: str
    raw: dict
    values: dict
    mark: str = ""


@dataclass(frozen=True)
class DtcState:
    time: str = ""
    t_s: float = 0.0
    mil: str = ""
    stored: str = ""
    pending: str = ""
    permanent: str = ""       # mode 0A ('' also when the ECU does not support it)
    raw_0101: str = ""        # readiness monitors (obd_info.readiness)


@dataclass(frozen=True)
class Ident:
    time: str
    raw: dict             # request -> payload (obd_info.IDENT_REQS)


@dataclass(frozen=True)
class FreezeFrame:
    time: str
    dtc: str
    values: dict          # signal key -> value
    raw: dict             # request -> payload


@dataclass(frozen=True)
class Sweep:
    """A read of every request of the definition (~450, about 1.5 min)."""
    time: str
    done: int
    total: int
    replies: dict          # request -> payload ('' when no answer)
    complete: bool
    path: str = ""         # snapshot JSON (renault_snapshot format, readable by ddt_fit decode)


@dataclass(frozen=True)
class Status:
    state: str            # idle | connecting | running | reconnecting | stopped | failed
    message: str
    port: str
    cycles: int
    cycle_s: float
    reconnects: int
    elapsed_s: float
    csv_path: str
    dtc_path: str
    latest: Sample | None
    dtc: DtcState
    dtc_changes: tuple    # DtcState each time the codes changed
    freeze: FreezeFrame | None
    events: tuple         # (wall time, text), newest last
    sweep: Sweep | None = None
    ident: Ident | None = None
    stats: dict = field(default_factory=dict)     # value key -> (min, max) since start


class Acquisition:
    def __init__(self, cfg: AcqConfig, decoder=None,
                 elm_factory: Callable[[str, int, Callable], Elm] | None = None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        bad = [(r, why) for r in cfg.requests() + ll.DTC_REQS + ["0A"] + FREEZE_FRAME_REQS + obd_info.IDENT_REQS
               if (why := classify(r))]
        if bad:
            raise ValueError(f"refused requests: {bad}")
        self.cfg = cfg
        self._decoder = decoder
        self._elm_factory = elm_factory or (lambda port, baud, log: Elm(port, baud, log))
        self._clock = clock
        self._stop = threading.Event()
        self._jobs: queue.Queue[tuple] = queue.Queue()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._history: collections.deque[Sample] = collections.deque(maxlen=HISTORY_MAX)
        self._link_log: collections.deque[str] = collections.deque(maxlen=LINK_LOG_MAX)
        self._events: collections.deque = collections.deque(maxlen=200)
        self._pending_mark = ""
        self._stats: dict[str, tuple[float, float]] = {}
        self._extra: list[str] = []          # reads added while running (fields picked to graph)
        self._t0 = 0.0
        self._status = Status("idle", "", cfg.port, 0, 0.0, 0, 0.0, "", "", None, DtcState(), (), None, ())

    # ---- control (any thread) ----
    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run_guarded, name="acquisition", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 10.0) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout)

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def set_decoder(self, decoder) -> None:
        self._decoder = decoder

    def mark(self, text: str = "mark") -> None:
        """Tag the next sample (CSV 'mark' column) and the event list."""
        with self._lock:
            self._pending_mark = text or "mark"
        self._event(f"Mark: {text or 'mark'}")

    def read_dtcs_now(self) -> None:
        self._jobs.put(("dtc",))

    def read_freeze_frame(self) -> None:
        self._jobs.put(("freeze",))

    def set_extra(self, requests: list[str]) -> None:
        """Also read these every cycle (on top of the configured list), from the next cycle on.
        They are recorded in <recording>_extra.csv so the main CSV keeps live_logger's columns."""
        base = set(self.cfg.requests())
        reqs = list(dict.fromkeys(r.strip().upper() for r in requests if r.strip().upper() not in base))
        bad = [(r, why) for r in reqs if (why := classify(r))]
        if bad:
            raise ValueError(f"refused requests: {bad}")
        with self._lock:
            changed, self._extra = reqs != self._extra, reqs
        if changed:
            self._event(f"Also reading every cycle: {' '.join(reqs)}" if reqs else "Extra reads stopped")

    @property
    def extra(self) -> list[str]:
        with self._lock:
            return list(self._extra)

    def read_ident(self) -> None:
        self._jobs.put(("ident",))

    def read_everything(self, requests: list[str]) -> None:
        """Pause the live cycle and read every request once (read services only)."""
        bad = [(r, why) for r in requests if (why := classify(r))]
        if bad:
            raise ValueError(f"refused requests: {bad}")
        self._jobs.put(("sweep", tuple(r.upper() for r in requests)))

    # ---- views (any thread) ----
    def snapshot(self) -> Status:
        with self._lock:
            st = self._status
            return replace(st, elapsed_s=(self._clock() - self._t0) if self._t0 and st.state != "stopped"
                           else st.elapsed_s, events=tuple(self._events), stats=dict(self._stats))

    def history(self) -> list[Sample]:
        with self._lock:
            return list(self._history)

    def link_log(self) -> list[str]:
        return list(self._link_log)

    # ---- acquisition thread ----
    def _set(self, **kw) -> None:
        with self._lock:
            self._status = replace(self._status, **kw)

    def _event(self, text: str) -> None:
        self._events.append((dt.datetime.now().strftime("%H:%M:%S"), text))

    def _run_guarded(self) -> None:
        try:
            self._run()
        except Exception as exc:  # noqa: BLE001 - last line: the UI must see it, not a frozen state
            self._event(f"Recorder failed: {exc!r}")
            self._set(state="failed", message=f"Recorder failed: {exc!r}")
            raise

    def _run(self) -> None:
        cfg = self.cfg
        reqs = cfg.requests()
        cfg.out_dir.mkdir(parents=True, exist_ok=True)
        stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
        base = cfg.out_dir / f"live_{stamp}_{cfg.label}"
        csv_path, raw_path, dtc_path = (base.with_suffix(".csv"), base.with_suffix(".log"),
                                        base.parent / (base.name + "_dtc.csv"))
        extra_path = base.parent / (base.name + "_extra.csv")
        cols = ["time", "t_s"]
        for r in reqs:
            cols.append(r)
            if r in ll.DECODED_PIDS:
                cols.append(r + "_dec")
        cols += ["battery_V", "mark"]

        self._t0 = self._clock()
        self._set(state="connecting", message=f"Opening {cfg.port}", csv_path=str(csv_path),
                  dtc_path=str(dtc_path) if cfg.dtc_every_s > 0 else "")
        with raw_path.open("w", encoding="utf-8") as lf, \
                csv_path.open("w", newline="", encoding="utf-8") as cf, ll.KeepAwake():
            def log(line: str) -> None:
                stamped = f"{dt.datetime.now():%H:%M:%S.%f}"[:-3] + " " + line
                lf.write(stamped + "\n")
                self._link_log.append(stamped)

            w = csv.DictWriter(cf, fieldnames=cols)
            w.writeheader()
            df = dtc_path.open("w", newline="", encoding="utf-8") if cfg.dtc_every_s > 0 else None
            dw = None
            if df:
                dw = csv.DictWriter(df, fieldnames=["time", "t_s", "0101", "mil", "03", "stored", "07", "pending"])
                dw.writeheader()
            xf = xw = None                     # <recording>_extra.csv, opened on first use
            elm: Elm | None = None
            next_dtc = self._clock()
            empty = 0
            try:
                while not self._stop.is_set():
                    try:
                        if elm is None:
                            self._set(state="connecting", message=f"Opening {cfg.port}")
                            elm = self._connect(log)
                            self._set(state="running", message="")
                            self._event(f"Connected on {cfg.port}")
                            if self._status.ident is None:
                                self._jobs.put(("ident",))
                        self._do_jobs(elm, dw, df)
                        if dw and self._clock() >= next_dtc:
                            next_dtc = self._clock() + cfg.dtc_every_s
                            self._read_dtcs(elm, dw, df)
                        t_cycle = self._clock()
                        sample, row, extra = self._cycle(elm, reqs)
                    except LINK_ERRORS as exc:
                        msg = link_error_text(exc)
                        log(f"link error: {exc!r}")
                        self._event(msg)
                        with self._lock:
                            reconnects = self._status.reconnects + 1
                        self._set(state="reconnecting", message=msg, reconnects=reconnects)
                        self._close(elm)
                        elm = None
                        self._stop.wait(RECONNECT_WAIT_S)
                        continue
                    w.writerow(row)
                    cf.flush()
                    if extra:
                        if xw is None:
                            xf = extra_path.open("w", newline="", encoding="utf-8")
                            xw = csv.writer(xf)
                            xw.writerow(["time", "t_s", "request", "payload"])
                        for r, pl in extra.items():
                            xw.writerow([row["time"], row["t_s"], r, pl])
                        xf.flush()
                    lf.flush()
                    with self._lock:
                        self._history.append(sample)
                        for k, x in sample.values.items():
                            lo, hi = self._stats.get(k, (x, x))
                            self._stats[k] = (min(lo, x), max(hi, x))
                        n = self._status.cycles + 1
                    self._set(cycles=n, latest=sample, cycle_s=self._clock() - t_cycle)
                    empty = 0 if any(sample.raw.get(r) for r in reqs) else empty + 1
                    if empty >= EMPTY_CYCLES_REINIT:
                        self._event("No answer from the car: re-initialising the adapter")
                        log("no answers: re-init")
                        self._set(state="reconnecting", message="No answer from the car (ignition off?)")
                        self._close(elm)
                        elm = None
                        empty = 0
                        self._stop.wait(2.0)
            finally:
                if elm:
                    try:
                        elm.cmd("ATD", timeout=2.0)
                    except LINK_ERRORS:
                        pass
                self._close(elm)
                if df:
                    df.close()
                if xf:
                    xf.close()
        self._set(state="stopped", message="", elapsed_s=self._clock() - self._t0)
        self._event("Recording stopped")

    def _send(self, elm: Elm, req: str, timeout: float = REQ_TIMEOUT_S) -> str:
        why = classify(req)
        if why:                      # unreachable for the built-in lists; kept as the last gate
            raise ValueError(f"refused {req}: {why}")
        return elm.cmd(req, timeout=timeout)

    def _connect(self, log) -> Elm:
        elm = self._elm_factory(self.cfg.port, self.cfg.baud, log)
        try:
            for c in ll.SETUP:
                self._send(elm, c, timeout=5.0)
        except BaseException:
            self._close(elm)
            raise
        return elm

    @staticmethod
    def _close(elm: Elm | None) -> None:
        if elm is None:
            return
        try:
            elm.ser.close()
        except Exception:  # noqa: BLE001 - already broken; closing is best effort
            pass

    def _cycle(self, elm: Elm, reqs: list[str]) -> tuple[Sample, dict, dict]:
        t_s = self._clock() - self._t0
        wall = f"{dt.datetime.now():%H:%M:%S.%f}"[:-3]
        raw: dict[str, str] = {}
        for r in reqs:
            raw[r] = payload(self._send(elm, r)) or ""
        with self._lock:
            extra_reqs = list(self._extra)
        extra = {r: payload(self._send(elm, r)) or "" for r in extra_reqs}
        raw.update(extra)
        volts = signals.battery_volts(self._send(elm, "ATRV", 1.0)) if self.cfg.battery else None
        values = signals.decode_obd(raw)
        dec = self._decoder
        if dec is not None:
            values.update(dec.values(raw))
        if volts is not None:
            values["battery"] = volts
        with self._lock:
            mark, self._pending_mark = self._pending_mark, ""
        row = {"time": wall, "t_s": f"{t_s:.1f}", "battery_V": "" if volts is None else f"{volts:.1f}",
               "mark": mark}
        for r in reqs:
            row[r] = raw[r]
            if r in ll.DECODED_PIDS:
                row[r + "_dec"] = ll.decode_obd(r, raw[r] or None)
        return Sample(t_s, wall, raw, values, mark), row, extra

    def _do_jobs(self, elm: Elm, dw, df) -> None:
        while True:
            try:
                job = self._jobs.get_nowait()
            except queue.Empty:
                return
            if job[0] == "dtc":
                self._read_dtcs(elm, dw, df)
            elif job[0] == "freeze":
                self._read_freeze(elm)
            elif job[0] == "ident":
                self._read_ident(elm)
            elif job[0] == "sweep":
                self._sweep(elm, list(job[1]))

    def _read_dtcs(self, elm: Elm, dw, df) -> None:
        t_s = self._clock() - self._t0
        d = {"time": f"{dt.datetime.now():%H:%M:%S}", "t_s": f"{t_s:.1f}"}
        for r in ll.DTC_REQS:
            d[r] = payload(self._send(elm, r)) or ""
        if not any(d[r] for r in ll.DTC_REQS):
            return                   # no answer at all: not a state, do not record "no codes"
        perm = " ".join(obd_info.decode_codes(payload(self._send(elm, "0A")) or ""))
        state = DtcState(d["time"], t_s, ll.decode_mil(d["0101"]), ll.decode_dtcs(d["03"]),
                         ll.decode_dtcs(d["07"]), perm, d["0101"])
        d["mil"], d["stored"], d["pending"] = state.mil, state.stored, state.pending
        if dw:
            dw.writerow(d)
            df.flush()
        with self._lock:
            prev = self._status.dtc
            changes = self._status.dtc_changes
        if (prev.mil, prev.stored, prev.pending, prev.permanent) !=                 (state.mil, state.stored, state.pending, state.permanent):
            changes = changes + (state,)
            self._event(f"DTC: {state.mil} | stored: {state.stored or '-'} | pending: {state.pending or '-'}"
                        + (f" | permanent: {state.permanent}" if state.permanent else ""))
        self._set(dtc=state, dtc_changes=changes)

    def _read_freeze(self, elm: Elm) -> None:
        raw: dict[str, str] = {}
        for r in FREEZE_FRAME_REQS:
            raw[r] = payload(self._send(elm, r)) or ""
        dtc = ""
        p = raw.get(FREEZE_DTC_REQ, "")
        if p.upper().startswith("420200") and len(p) >= 10:
            dtc = ll.decode_dtcs("4301" + p[6:10])
        as01 = {}
        for r, pl in raw.items():
            m = signals.freeze_frame_to_mode01(r, pl)
            if m:
                as01[m[0]] = m[1]
        ff = FreezeFrame(dt.datetime.now().strftime("%H:%M:%S"), dtc, signals.decode_obd(as01), raw)
        self._set(freeze=ff)
        self._event(f"Freeze frame read: {dtc or 'none stored'}")

    def _read_ident(self, elm: Elm) -> None:
        raw = {r: payload(self._send(elm, r)) or "" for r in obd_info.IDENT_REQS}
        self._set(ident=Ident(dt.datetime.now().strftime("%H:%M:%S"), raw))
        self._event("Identification read")

    def _sweep(self, elm: Elm, reqs: list[str]) -> None:
        stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
        when = dt.datetime.now().strftime("%H:%M:%S")
        out = self.cfg.out_dir / "snapshots" if self.cfg.out_dir != paths.LOGS else SNAP_DIR
        path = out / f"{stamp}_studio_full.json"
        result = {"label": "studio_full", "time": stamp, "port": self.cfg.port, "vbat": None,
                  "ref_pids": {}, "local_ids": {}, "dids": {}}
        replies: dict[str, str] = {}
        self._event(f"Reading everything: {len(reqs)} requests")
        self._set(message=f"Reading everything 0/{len(reqs)}", sweep=Sweep(when, 0, len(reqs), {}, False))
        complete = False
        try:
            result["vbat"] = self._send(elm, "ATRV", 1.0)
            for pid in REF_PIDS:
                result["ref_pids"][pid] = payload(self._send(elm, pid))
            for i, req in enumerate(reqs):
                if self._stop.is_set():
                    break
                raw = self._send(elm, req)
                p = payload(raw) or ""
                key, sub = store_key(req)
                result[key][sub] = {"ok": bool(p) and p.startswith("6" + req[1:]), "payload": p or None, "raw": raw}
                replies[req] = p
                if i % 8 == 7:
                    self._set(message=f"Reading everything {i + 1}/{len(reqs)}",
                              sweep=Sweep(when, i + 1, len(reqs), dict(replies), False))
            else:
                complete = True
            result["ref_pids_end"] = {pid: payload(self._send(elm, pid)) for pid in REF_PIDS}
        finally:
            # partial or not, what was read is kept (a link drop mid-sweep re-raises after this)
            result["complete"] = complete
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(result, indent=1), encoding="utf-8")
            except OSError as exc:
                self._event(f"Snapshot not saved: {exc}")
            n_ok = sum(1 for v in replies.values() if v and not v.startswith("7F"))
            self._set(message="", sweep=Sweep(when, len(replies), len(reqs), replies, complete, str(path)))
            self._event(f"Read everything {'done' if complete else 'interrupted'}: "
                        f"{n_ok} of {len(replies)} answered, saved {path.name}")
