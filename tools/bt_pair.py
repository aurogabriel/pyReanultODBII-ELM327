"""Discover and pair a classic-Bluetooth OBD dongle via WinRT.

usage:
  python bt_pair.py scan             # list unpaired classic BT devices nearby
  python bt_pair.py pair <id-substr> [PIN]   # pair (PIN tried if the device asks)
"""
import asyncio
import sys

from winrt.windows.devices.bluetooth import BluetoothDevice
from winrt.windows.devices.enumeration import (
    DeviceInformation,
    DevicePairingKinds,
    DevicePairingProtectionLevel,
)


async def scan():
    sel = BluetoothDevice.get_device_selector_from_pairing_state(False)
    devs = await DeviceInformation.find_all_async_aqs_filter(sel)
    out = []
    for d in devs:
        print(f"{d.name!r:30} paired={d.pairing.is_paired} can_pair={d.pairing.can_pair} id={d.id}")
        out.append(d)
    if not out:
        print("no unpaired classic BT devices found")
    return out


async def pair(substr: str, pin: str):
    devs = await scan()
    match = [d for d in devs if substr.lower() in (d.name + d.id).lower()]
    if len(match) != 1:
        print(f"need exactly one match for {substr!r}, got {len(match)}")
        return
    d = match[0]
    custom = d.pairing.custom

    def on_req(sender, args):
        print("pairing kind:", args.pairing_kind)
        if args.pairing_kind == DevicePairingKinds.PROVIDE_PIN:
            args.accept_with_pin(pin)
        else:
            args.accept()

    custom.add_pairing_requested(on_req)
    # fixed-PIN dongles need the legacy PIN-entry ceremony only
    kinds = DevicePairingKinds.PROVIDE_PIN | DevicePairingKinds.CONFIRM_ONLY
    res = await custom.pair_with_protection_level_async(kinds, DevicePairingProtectionLevel.DEFAULT)
    print("pair result status:", res.status)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "scan"
    if cmd == "scan":
        asyncio.run(scan())
    else:
        asyncio.run(pair(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else "1234"))
