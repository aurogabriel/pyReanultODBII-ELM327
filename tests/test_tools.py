"""Unit tests for the car tools: safety allowlist, ISO-TP reassembly, ident parse, read lists.

Run: python -m pytest tests/test_tools.py
"""
import json
import pathlib
import sys

import pytest

TOOLS = pathlib.Path(__file__).resolve().parent.parent / "tools"
sys.path.insert(0, str(TOOLS))

from elm_probe import classify, tier  # noqa: E402
from renault_snapshot import payload, read_list  # noqa: E402
import ddt_fit  # noqa: E402

FIXTURE = pathlib.Path(__file__).resolve().parent / "fixtures" / "snap_partial_20261207.json"


# ---- safety tiers ------------------------------------------------------------

@pytest.mark.parametrize("cmd", ["0100", "010C", "02 0C 00", "03", "07", "0A", "0902", "06 01",
                                 "2180", "21A0", "22F190", "222002", "1902FF", "3E00", "81", "82",
                                 "ATZ", "ATSH7E0", "ATCRA7E8", "ATSP6", "AT WM 81 26 F1 3E"])
def test_read_and_link_allowed(cmd):
    assert classify(cmd) is None


@pytest.mark.parametrize("cmd", ["2701", "2702AABB", "2EF19000", "3B8001", "3400", "3500", "3600",
                                 "3700", "1101", "1181", "8501", "FF", "ZZ", "012", "ATPP0CSV68",
                                 "AT PP 0C ON", "STDI"])
def test_never_sent(cmd):
    assert classify(cmd, allow_session=True, allow_actuators=frozenset({"3035", "3104"}),
                    allow_clear=True) is not None


@pytest.mark.parametrize("cmd", ["23FFFF61EC0001", "23FFFF70080001", "2300027BFC0001",
                                 "23 FF FF 61 EC 00 01"])
def test_memory_reads_only_at_definition_addresses(cmd):
    assert classify(cmd) is None


@pytest.mark.parametrize("cmd", ["23FFFF61EC0002", "23FFFF61ED0001", "2300000000FFFF", "23",
                                 "23FFFF61EC000100", "3D FFFF61EC 0001 00"])
def test_other_memory_access_refused(cmd):
    assert classify(cmd, allow_session=True, allow_actuators=frozenset({"2300", "23FF", "3DFF"}),
                    allow_clear=True) is not None


@pytest.mark.parametrize("cmd", ["10C0", "1081"])
def test_session_needs_flag(cmd):
    assert classify(cmd) is not None
    assert classify(cmd, allow_session=True) is None


@pytest.mark.parametrize("cmd", ["1085", "1002", "1003", "10", "10C001"])
def test_other_sessions_refused_even_with_flag(cmd):
    assert classify(cmd, allow_session=True, allow_actuators=frozenset({"10"}),
                    allow_clear=True) is not None


@pytest.mark.parametrize("cmd", ["04", "14FFFFFF"])
def test_clear_needs_flag(cmd):
    assert classify(cmd) is not None
    assert classify(cmd, allow_clear=True) is None


def test_actuator_needs_exact_prefix():
    allow = frozenset({"3035"})
    assert classify("303500") is not None                       # no permission at all
    assert classify("303500", allow_actuators=allow) is None     # injector 1 start (V42 layout)
    assert classify("303511", allow_actuators=allow) is None     # ... and its stop
    assert classify("303600", allow_actuators=allow) is not None  # injector 2 not granted
    assert classify("310400", allow_actuators=allow) is not None  # routine not granted
    assert classify("30", allow_actuators=frozenset({"30"})) is not None  # no blanket service grant
    assert classify("300100", allow_actuators=frozenset({"30"})) is not None


def test_session_flag_does_not_open_actuators():
    assert classify("303500", allow_session=True, allow_clear=True) is not None


def test_tier_names():
    assert [tier(c) for c in ("ATZ", "2180", "81", "10C0", "3035", "14", "2E00")] == \
        ["AT", "R", "L", "S", "A", "C", "X"]


# ---- ISO-TP reassembly (2026-12-07 captures, VIN masked) ------------------------

def test_payload_single_frame():
    assert payload("7E803410565") == "410565"
    assert payload("7E8037F2112") == "7F2112"


def test_payload_multi_frame_2180():
    reply = "\n".join(["7E8101A618033313634", "7E821520647 4C343135".replace(" ", ""),
                       "7E822343352002A4700", "7E823608001010188AA"])
    p = payload(reply)
    assert len(p) == 2 * 0x1A
    assert p == "6180333136345206474C343135343352002A4700608001010188"


def test_payload_multi_frame_2182_length():
    frames = ["7E8103E6182900000E8", "7E82100F0FFFFFFFFFF", "7E822FFF0FFFFFFFFFF"] + \
             [f"7E82{i}FFFFFFFFFFFFFF" for i in range(3, 9)]
    p = payload("\n".join(frames))
    assert len(p) == 2 * 0x3E and p.startswith("6182900000E800F0")


def test_payload_ignores_other_ids_and_noise():
    assert payload("SEARCHING...\n7E803410565\n7E9034105FF") == "410565"
    assert payload("NO DATA") is None


# ---- read lists -------------------------------------------------------------------

def test_read_list_rejects_non_reads(tmp_path):
    f = tmp_path / "r.txt"
    f.write_text("2180\n22F190  # VIN\n\n222002\n2180\n")
    assert read_list(str(f)) == ["2180", "22F190", "222002"]
    f.write_text("2180\n303500\n")
    with pytest.raises(ValueError):
        read_list(str(f))


# ---- ddt_fit helpers --------------------------------------------------------------

def test_ecu_ident_like_ddt4all():
    snap = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert ddt_fit.ecu_ident(snap) == {"diagversion": 6, "supplier": "GL41", "soft": "002A",
                                       "version": "4700"}


def test_ident_match_rules():
    ident = {"diagversion": 6, "supplier": "GL41", "soft": "002A", "version": "4700"}
    assert ddt_fit.ident_match(ident, [("GL4", "002A", "4700", "6")]) == "exact"
    assert ddt_fit.ident_match(ident, [("GL4", "002A", "0042", "6")]) == "supplier+soft"
    assert ddt_fit.ident_match(ident, [("GL4", "0027", "0000", "68")]) == "supplier"
    assert ddt_fit.ident_match(ident, [("001", "00D3", "0000", "4")]) == "none"
    assert ddt_fit.ident_match(None, [("GL4", "002A", "", "")]) == "?"


def test_answered_reads_both_services():
    snap = json.loads(FIXTURE.read_text(encoding="utf-8"))
    swept, ok = ddt_fit.answered_reads(snap)
    assert {"2180", "2183", "22F190", "22F187"} <= swept
    assert "2183" not in ok and "22F187" not in ok and "22F190" in ok


@pytest.mark.parametrize("name,unit,want", [
    ("Engine speed", "rpm", "rpm"),
    ("Régime moteur", "tr/min", "rpm"),
    ("Régime consigne régulation ralenti", "tr/min", None),
    ("Idle engine speed setpoint", "rpm", None),
    ("Engine speed - CAN", "rpm", None),
    ("Engine coolant temperature", "°C", "coolant"),
    ("Engine coolant temperature sensor voltage", "V", None),
    ("Intake air temperature", "°C", "iat"),
    ("Intake manifold temperature", "°C", None),
    ("Intake manifold pressure", "mbar", "map_mbar"),
    ("Pression collecteur absolue mesurée", "mb", "map_mbar"),
    ("Manifold pressure value from model", "hPa", None),
    ("Battery voltage", "V", "battery"),
    ("Battery voltage set-point", "V", None),
])
def test_classify_field(name, unit, want):
    assert ddt_fit.classify_field(name, unit) == want


@pytest.mark.parametrize("req,item,frozen", [
    ("22EF0F", "Intake Air Temperature ($EF0F)", True),            # freeze frame, 2026-12-08
    ("22EF0B", "Intake Manifold Absolute Pressure (OBD $EF0B)", True),
    ("22F40F", "Raw manifold air temperature sensor", False),        # live mirror of PID 0F
    ("222001", "Engine coolant temperature", False),
    ("222099", "Régime figé au défaut", True),
])
def test_frozen_fields_are_not_value_checked(req, item, frozen):
    assert ddt_fit.is_frozen(req, item) is frozen


def _snap(dids: dict[str, str | None], refs=None) -> dict:
    return {"ref_pids": refs or {}, "local_ids": {},
            "dids": {k: {"ok": v is not None, "payload": ("62" + k + v) if v else "7F2212"}
                     for k, v in dids.items()}}


def test_merged_reads_unions_sweeps():
    a = _snap({"2001": "0D31", "EF0F": "48"})
    b = _snap({"2001": None, "9999": None})
    swept, ok = ddt_fit.merged_reads([a, b])
    assert swept == {"222001", "22EF0F", "229999"}
    assert ok == {"222001": "6220010D31", "22EF0F": "62EF0F48"}


def test_refused_rival_reads_sink_a_rival(monkeypatch):
    """Regression for 2026-12-08: a rival defining the common DIDs plus reads the ECU refuses
    must rank below the definition whose own read set answers."""
    monkeypatch.setattr(ddt_fit, "load_def", lambda *a: None)
    monkeypatch.setattr(ddt_fit, "decode_all", lambda ecu, snap: [])
    own = _snap({"2001": "0D31", "2002": "0C8D", "2854": "00025D"})
    rival_sweep = _snap({f"30{i:02X}": None for i in range(20)})
    ours = {"name": "ours", "protocol": "CAN", "send_id": "7E0", "autoidents": [],
            "reads": {"222001": 2, "222002": 2, "222854": 3}}
    rival = {"name": "rival", "protocol": "CAN", "send_id": "7E0", "autoidents": [],
             "reads": {"222001": 2, "222002": 2, **{f"2230{i:02X}": 1 for i in range(20)}}}
    r_ours = ddt_fit.fit_one(None, None, ours, [own, rival_sweep])
    r_rival = ddt_fit.fit_one(None, None, rival, [own, rival_sweep])
    assert r_ours["coverage"] == 1.0 and r_ours["tested"] == 1.0
    assert r_rival["coverage"] < 0.2
    assert r_ours["score"] > r_rival["score"]
    # without the rival's sweep, its unswept reads must be flagged, not silently ignored
    assert ddt_fit.fit_one(None, None, rival, [own])["tested"] < ddt_fit.MIN_TESTED


FAKE_VIN = "9ABCD12E3FG456789"   # synthetic, not the car's


def test_sanitize_masks_every_vin_form():
    import sanitize_car_data as s
    h = FAKE_VIN.encode().hex().upper()
    rev = FAKE_VIN[::-1].encode().hex().upper()
    snap = {"local_ids": {"81": {"ok": True, "payload": "6181" + h + "22DB",
                                 "raw": "7E8101361814142\n7E821" + h[10:24]}},
            "dids": {"F190": {"ok": True, "payload": "62F190DB22" + rev, "raw": "x"},
                     "2001": {"ok": True, "payload": "6220010D31", "raw": "7E80562200101"}}}
    clean = s.sanitize_json(snap, FAKE_VIN)
    text = json.dumps(clean)
    assert not s.leaks(text, FAKE_VIN)
    assert clean["dids"]["2001"] == snap["dids"]["2001"]          # unrelated data untouched
    assert clean["local_ids"]["81"]["raw"].startswith("[raw frames removed")
    assert clean["local_ids"]["81"]["payload"].endswith("22DB")   # CRC kept


def test_sanitize_log_drops_split_vin_frames():
    import sanitize_car_data as s
    h = " ".join(f"{b:02X}" for b in FAKE_VIN.encode())
    log = ("12:00 >> 0902\n12:00 << 7E8 10 14 49 02 01 " + h[:8] + "\n12:00 << 7E8 21 " + h[9:29] +
           "\n12:01 >> 010C\n12:01 << 7E8 04 41 0C 0C 80\n")
    clean = s.sanitize_log(log, FAKE_VIN)
    assert not s.leaks(clean, FAKE_VIN)
    assert "7E8 04 41 0C 0C 80" in clean and clean.count("[VIN frame removed]") == 2


def test_sanitize_leak_scan_catches_fragments():
    import sanitize_car_data as s
    assert s.leaks("serial " + FAKE_VIN[3:10], FAKE_VIN)
    assert s.leaks(FAKE_VIN[::-1].encode().hex()[4:20], FAKE_VIN)
    assert not s.leaks("6220010D31 7E80562200101", FAKE_VIN)


def test_obd_refs_from_fixture():
    snap = json.loads(FIXTURE.read_text(encoding="utf-8"))
    refs = ddt_fit.obd_refs(snap)
    assert refs["rpm"] == 800.0 and refs["coolant"] == 61 and refs["iat"] == 31 and refs["map_kpa"] == 39


def test_drive_dtc_decoders_on_captured_replies():
    # 2026-12-07 captures: 03 -> 7E8 04 43 01 01 30, 07 -> 47 01 01 30, 0101 -> 41 01 81 55 21 21
    from live_logger import decode_dtcs, decode_mil
    assert decode_dtcs("43010130") == "P0130"
    assert decode_dtcs("47010130") == "P0130"
    assert decode_dtcs("4302013003250000") == "P0130 P0325"
    assert decode_dtcs("4300") == ""
    assert decode_dtcs(None) == "" and decode_dtcs("7F0312") == ""
    assert decode_mil("4101815521 21".replace(" ", "")) == "MIL on, 1 DTC"
    assert decode_mil("4101000000") == "MIL off, 0 DTC"
    assert decode_mil("") == ""


def test_drive_requests_are_read_only():
    from live_logger import DRIVE_PIDS, DTC_REQS, DEFAULT_DIDS
    assert all(classify(r) is None for r in DRIVE_PIDS + DTC_REQS + DEFAULT_DIDS)
