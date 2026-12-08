"""Find the OBD adapter's COM port without asking.

Windows gives every paired Bluetooth SPP device two COM ports. The hardware id of the outgoing
one ends in the device's address ('...&D05C89F8F4D0_C00000000'); the incoming one carries
000000000000 and never reaches the adapter. The pairing name ('OBDII') sits in the registry
under BTHPORT\\Parameters\\Devices\\<address>\\Name, readable without admin rights.

Order:
  1. a Bluetooth port whose pairing name looks like an OBD adapter: chosen without opening it,
     so it works with the adapter unpowered;
  2. otherwise probe (ATZ -> 'ELM327', as setup_pc.py --find-port): the configured port first,
     then outgoing Bluetooth ports of unknown name, then wired ports. Incoming ports and paired
     devices known to be something else (headphones...) are never opened: opening an outgoing
     port makes Windows try to connect to that device.
"""
from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from typing import Callable, Iterable

OBD_NAME = re.compile(r"OBD|ELM|V-?LINK|VGATE|KONNWEI|ICAR|VEEPEAK|SCAN", re.I)
_BT_ADDR = re.compile(r"&([0-9A-F]{12})_[0-9A-F]+$", re.I)
_VIRTUAL = re.compile(r"com0com|virtual", re.I)


@dataclass(frozen=True)
class PortInfo:
    device: str
    description: str
    bt_address: str | None = None     # None: not a Bluetooth SPP port
    bt_name: str | None = None

    @property
    def bluetooth(self) -> bool:
        return self.bt_address is not None

    @property
    def incoming(self) -> bool:
        return self.bt_address == "000000000000"

    @property
    def obd_named(self) -> bool:
        return bool(self.bt_name and OBD_NAME.search(self.bt_name))

    @property
    def label(self) -> str:
        if self.incoming:
            return f"{self.device} · Bluetooth (incoming)"
        if self.bt_name:
            return f"{self.device} · {self.bt_name}"
        desc = re.sub(r"\s*\(COM\d+\)\s*$", "", self.description or "")
        return f"{self.device} · {desc}" if desc else self.device


def bt_address(hwid: str | None) -> str | None:
    if not hwid or "BTHENUM" not in hwid.upper():
        return None
    m = _BT_ADDR.search(hwid)
    return m.group(1).upper() if m else None


def registry_bt_name(address: str) -> str | None:
    if sys.platform != "win32" or not address or address == "000000000000":
        return None
    try:
        import winreg
        key = rf"SYSTEM\CurrentControlSet\Services\BTHPORT\Parameters\Devices\{address.lower()}"
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key) as k:
            raw, _ = winreg.QueryValueEx(k, "Name")
    except OSError:
        return None
    if isinstance(raw, bytes):
        raw = raw.split(b"\0", 1)[0].decode("utf-8", "replace")
    return str(raw).strip() or None


def list_ports_info(comports: Callable[[], Iterable] | None = None,
                    name_of: Callable[[str], str | None] = registry_bt_name) -> list[PortInfo]:
    if comports is None:
        from serial.tools import list_ports
        comports = list_ports.comports
    out = []
    for p in comports():
        addr = bt_address(getattr(p, "hwid", ""))
        out.append(PortInfo(p.device, getattr(p, "description", "") or "", addr,
                            name_of(addr) if addr else None))
    return sorted(out, key=lambda i: (len(i.device), i.device))


def probe_order(ports: list[PortInfo], configured: str | None) -> list[PortInfo]:
    """Ports worth opening, best first. Never incoming or non-OBD named Bluetooth ports."""
    usable = [p for p in ports if not p.incoming and not (p.bt_name and not p.obd_named)]
    rank = {}
    for p in usable:
        if p.device == configured:
            rank[p.device] = 0
        elif p.bluetooth:
            rank[p.device] = 1
        elif not _VIRTUAL.search(p.description):
            rank[p.device] = 2
        else:
            rank[p.device] = 3
    return sorted(usable, key=lambda p: (rank[p.device], p.device))


def probe_elm(device: str, opener=None) -> bool:
    """True when the port answers ATZ with ELM327 (setup_pc.py --find-port's test)."""
    import serial
    opener = opener or serial.Serial
    try:
        with opener(device, 38400, timeout=2, write_timeout=2) as s:
            s.reset_input_buffer()
            s.write(b"ATZ\r")
            reply = s.read(64).decode("ascii", "replace")
    except (serial.SerialException, OSError):
        return False
    return "ELM327" in reply


def find(ports: list[PortInfo], configured: str | None = None,
         probe: Callable[[str], bool] = probe_elm) -> tuple[str | None, str]:
    """(device, how it was found) or (None, why not)."""
    named = [p for p in ports if p.obd_named and not p.incoming]
    if named:
        best = next((p for p in named if p.device == configured), named[0])
        return best.device, f"Adapter {best.bt_name} on {best.device}"
    for p in probe_order(ports, configured):
        if probe(p.device):
            return p.device, f"ELM327 answered on {p.device}"
    return None, "No adapter found: pair it (PIN 1234) and turn the ignition on"
