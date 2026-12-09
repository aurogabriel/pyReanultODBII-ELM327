"""Read-only ELM327 probe for the Logan 2012 1.0 16V D4D.

Talks to an ELM327 (clone) over its serial / Bluetooth SPP COM port, refuses any
command that could write to, reset or change the state of an ECU, and logs every
exchange with timestamps.

usage:
  python elm_probe.py --port COM7 probe            # fixed identification sequence
  python elm_probe.py --port COM7 send ATRV 0100   # send given commands in order
  python elm_probe.py --list                       # list COM ports
"""
from __future__ import annotations

import argparse
import datetime as dt
import pathlib
import re
import sys
import time

import serial
from serial.tools import list_ports

import local_config

LOG_DIR = pathlib.Path(__file__).resolve().parent.parent / "logs"

# Safety tiers. Every command sent to the car goes through classify().
#
# R (read, always allowed): OBD modes 01 02 03 06 07 09 0A; KWP/UDS 17 18 19 21 22;
#   3E tester present.
# L (link, always allowed): 81/82 KWP2000 StartCommunication / StopCommunication.
#   Link setup and teardown only: no diagnostic session, nothing written.
# S (session): 10 xx DiagnosticSessionControl. Needs allow_session, and only the sessions in
#   ALLOWED_SESSIONS (default 1081, extended diagnostic 10C0). Programming (1085) is never sent.
# A (actuator / routine): 30 InputOutputControlByLocalIdentifier, 2F
#   InputOutputControlByIdentifier, 31/32 Start/StopRoutineByLocalIdentifier.
#   Each needs an explicit prefix in allow_actuators, e.g. "3035" (output 0x35)
#   or "3104" (routine 0x04). Only prefixes taken from a verified definition.
# C (clear DTCs: 04, 14): needs allow_clear. Clearing erases the freeze frame and
#   readiness, which is evidence.
# X (never): everything else, notably 27 security access, 2E/3B writes,
#   34-37 download/upload, 11 ECU reset.
READ_SERVICES = {"01", "02", "03", "06", "07", "09", "0A", "17", "18", "19", "21", "22", "3E"}
LINK_SERVICES = {"81", "82"}
SESSION_SERVICES = {"10"}
ALLOWED_SESSIONS = {"1081", "10C0"}
ACTUATOR_SERVICES = {"30", "2F", "31", "32"}
CLEAR_SERVICES = {"04", "14"}

# Service 23 ReadMemoryByAddress: read-only, but it reads the ECU's address space directly. An
# unvalidated address could fault the MCU (reset, so a stall with the engine running), and a
# peripheral register can clear flags on read. Only the exact requests the V42_2A_56 DDT
# definition itself issues are allowed (owner-approved 2026-12-08). Any other address is refused.
MEMORY_READS = {
    "23FFFF61EC0001",  # Breakdown of knock sensor (bit 7 of the reply's byte 2)
    "23FFFF70080001",  # Fuel ignition advance state
    "2300027BFC0001",  # Initial Value Fuel ignition advance state
}

# AT commands change only the adapter's volatile state, never the ECU.
# ATPP (programmable parameters) writes the adapter's EEPROM: blocked.
AT_BLOCKED = re.compile(r"^AT\s*PP", re.I)

PROBE_SEQUENCE = [
    # adapter identity
    "ATZ", "ATE0", "ATL0", "ATS1", "ATH1", "ATI", "AT@1", "ATRV", "ATDP",
    # CAN 11 bit 500k (pins 6/14): expected home of the SIM32 engine ECU
    "ATSP6", "0100", "ATDPN", "0120", "0900", "0902", "03", "07",
    # KWP2000 fast init on K-line (pin 7): UCH; generic OBD probably unanswered
    "ATSP5", "0100", "ATDPN",
    # KWP2000 5-baud init
    "ATSP4", "0100", "ATDPN",
    # ISO 9141-2
    "ATSP3", "0100", "ATDPN",
    # back to automatic
    "ATSP0", "0100", "ATDPN",
]


def tier(cmd: str) -> str:
    """'AT', 'R', 'L', 'S', 'A', 'C' or 'X' (see the table above)."""
    c = cmd.strip().upper().replace(" ", "")
    if c.startswith("AT"):
        return "AT"
    if not re.fullmatch(r"[0-9A-F]+", c) or len(c) % 2:
        return "X"
    svc = c[:2]
    if svc == "23":
        return "R" if c in MEMORY_READS else "X"
    for t, group in (("R", READ_SERVICES), ("L", LINK_SERVICES), ("S", SESSION_SERVICES),
                     ("A", ACTUATOR_SERVICES), ("C", CLEAR_SERVICES)):
        if svc in group:
            return t
    return "X"


def classify(cmd: str, allow_session: bool = False, allow_actuators: frozenset[str] = frozenset(),
             allow_clear: bool = False) -> str | None:
    """Return a refusal reason, or None if the command may be sent."""
    c = cmd.strip().upper().replace(" ", "")
    if not c:
        return "empty"
    if c.startswith("ST"):
        return "STN commands not allowlisted"
    t = tier(c)
    if t == "AT":
        return "ATPP writes adapter EEPROM" if AT_BLOCKED.match(c) else None
    if t in ("R", "L"):
        return None
    if t == "S":
        if c not in ALLOWED_SESSIONS:
            return f"session {c} not allowed (only {', '.join(sorted(ALLOWED_SESSIONS))})"
        return None if allow_session else "session change needs --allow-session"
    if t == "C":
        return None if allow_clear else "DTC clear needs --allow-clear (erases freeze frame)"
    if t == "A":
        if len(c) < 4:
            return "actuator/routine command without an identifier"
        allowed = {a.upper().replace(" ", "") for a in allow_actuators}
        if any(c.startswith(a) and len(a) >= 4 for a in allowed):
            return None
        return f"actuator/routine {c[:4]} needs --allow-actuator {c[:4]}"
    if not re.fullmatch(r"[0-9A-F]+", c) or len(c) % 2:
        return "not a hex request"
    if c.startswith("23"):
        return "memory read allowed only at the V42 definition's own addresses (MEMORY_READS)"
    return f"service 0x{c[:2]} is never sent (write/reset/security/programming)"


class Elm:
    def __init__(self, port: str, baud: int, log) -> None:
        self.ser = serial.Serial(port, baud, timeout=0.1)
        self.log = log

    def cmd(self, text: str, timeout: float = 10.0) -> str:
        self.ser.reset_input_buffer()
        t0 = time.monotonic()
        self.ser.write((text + "\r").encode("ascii"))
        buf = bytearray()
        while time.monotonic() - t0 < timeout:
            chunk = self.ser.read(256)
            if chunk:
                buf += chunk
                if buf.rstrip().endswith(b">"):
                    break
        dt_ms = (time.monotonic() - t0) * 1000
        reply = buf.decode("ascii", "replace").replace("\r", "\n").rstrip(">").strip()
        reply = re.sub(r"\n+", "\n", reply)
        timed_out = not buf.rstrip().endswith(b">")
        self.log(f">> {text}")
        for line in reply.splitlines() or [""]:
            self.log(f"<< {line}")
        self.log(f"   ({dt_ms:.0f} ms{', TIMEOUT' if timed_out else ''})")
        return reply


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default=local_config.get("port"),
                    help="COM port (default: local_config.json)")
    ap.add_argument("--baud", type=int, default=38400)
    ap.add_argument("--list", action="store_true")
    ap.add_argument("action", nargs="?", choices=["probe", "send"])
    ap.add_argument("commands", nargs="*")
    ap.add_argument("--allow-session", action="store_true", help="permit 10xx session changes")
    ap.add_argument("--allow-actuator", action="append", default=[], metavar="PREFIX",
                    help="permit one 30/2F/31/32 command prefix, e.g. 3035; repeatable")
    ap.add_argument("--allow-clear", action="store_true", help="permit 04/14 DTC clear")
    a = ap.parse_args()

    if a.list:
        for p in list_ports.comports():
            print(p.device, "|", p.description, "|", p.hwid)
        return 0
    if not a.action:
        ap.error("an action is required: probe or send")
    if not a.port:
        ap.error(f"no COM port: {local_config.HINT}")

    cmds = PROBE_SEQUENCE if a.action == "probe" else a.commands
    perms = dict(allow_session=a.allow_session, allow_actuators=frozenset(a.allow_actuator),
                 allow_clear=a.allow_clear)
    refused = [(c, r) for c in cmds if (r := classify(c, **perms))]
    if refused:
        for c, r in refused:
            print(f"REFUSED {c!r}: {r}")
        return 2

    LOG_DIR.mkdir(parents=True, exist_ok=True)
    path = LOG_DIR / f"elm_{dt.datetime.now():%Y%m%d_%H%M%S}.log"
    with path.open("w", encoding="utf-8") as f:
        def log(line: str) -> None:
            stamp = dt.datetime.now().strftime("%H:%M:%S.%f")[:-3]
            f.write(f"{stamp} {line}\n")
            f.flush()
            print(f"{stamp} {line}", flush=True)

        log(f"port={a.port} baud={a.baud} action={a.action}")
        elm = Elm(a.port, a.baud, log)
        for c in cmds:
            # bus requests can take seconds (protocol search, 5-baud init)
            elm.cmd(c, timeout=5.0 if c.upper().startswith("AT") else 15.0)
    print(f"log: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
