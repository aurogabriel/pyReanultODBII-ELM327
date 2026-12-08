"""Fake ELM327 on one end of a com0com pair, replaying replies captured from the car.

Replies are the 2026-12-07 captures (headers on, spaces off, as after ATS0 ATH1),
with the VIN masked. The 22xxxx live-data replies are synthetic (marked below):
they exist only to exercise the tools end to end, not as car data.

usage: python fake_elm.py COM32        (the tool under test then opens COM33)
"""
import sys

import serial

REPLIES = {
    "0104": ["7E803410457"],
    "0105": ["7E803410565"],
    "010B": ["7E803410B27"],
    "010C": ["7E804410C0C80"],
    "010F": ["7E803410F47"],
    "2180": ["7E8101A618033313634", "7E821520647 4C343135".replace(" ", ""),
             "7E822343352002A4700", "7E8236080010101 88AA".replace(" ", "")],
    "2181": ["7E81015618130303030", "7E8213030303030303030",
             "7E82230303030303022", "7E823DBAAAAAAAAAAAA"],
    "2183": ["7E8037F2112"],
    "22F187": ["7E8037F2212"],
    # synthetic, matching the reference PIDs above: rpm 800, coolant 61 C, IAT 31 C
    "222002": ["7E8056220020C80"],                 # 0x0C80 / 4 = 800 rpm
    "22240D": ["7E805622 40D0BE0".replace(" ", "")],  # (0x0BE0 - 2730) / 10 = 31 C
    "222001": ["7E80562200113E6"],                 # 0x13E6 * 0.1 - 273 = 236.4 C: deliberately wrong
}


def main():
    s = serial.Serial(sys.argv[1], 38400, timeout=0.05)
    buf = b""
    while True:
        buf += s.read(64)
        while b"\r" in buf:
            line, buf = buf.split(b"\r", 1)
            cmd = line.decode().strip().upper().replace(" ", "")
            if cmd.startswith("AT"):
                out = ["ELM327 v1.5"] if cmd in ("ATZ", "ATI") else (["12.6V"] if cmd == "ATRV" else ["OK"])
            else:
                out = REPLIES.get(cmd, ["NO DATA"])
            s.write(("\r".join(out) + "\r\r>").encode())


if __name__ == "__main__":
    main()
