"""Car Studio services. No screen tests (the WaterMeter studios' rule): the logic lives in
studio/car_studio/service and is tested here; the UI files get static checks only."""
import ast
import pathlib
import sys
import threading
import time

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "studio"))

from car_studio import paths  # noqa: E402

paths.use_tools()

import serial  # noqa: E402

from car_studio.service import acquisition as acq_mod, charts, metrics, sessions, signals  # noqa: E402
from car_studio.service.acquisition import AcqConfig, Acquisition, Sample  # noqa: E402
from elm_probe import classify  # noqa: E402

STUDIO = ROOT / "studio"
WARMUP_CSV = ROOT / "car_data/2026-12/live_20261208_121303_warmup_from39C.csv"
ROAD1_CSV = ROOT / "car_data/2026-12/live_20261208_182232_road1.csv"
ROAD2_CSV = ROOT / "car_data/2026-12/live_20261208_194913_road2.csv"

# Replies as the adapter sends them after the setup (headers on, spaces off). The mode 01/03/07
# lines are the 2026-12-07/08 captures; the 22xxxx lines match the committed V42 snapshot.
CAR = {
    "0101": "7E8064101815521 21".replace(" ", ""),
    "03": "7E804430101 30".replace(" ", ""),
    "07": "7E804470101 30".replace(" ", ""),
    "0103": "7E80441030200",
    "0104": "7E803410454",
    "0105": "7E803410568",
    "0106": "7E80441068200",
    "0107": "7E80441078000",
    "010B": "7E803410B25",
    "010C": "7E804410C0C80",
    "010D": "7E803410D5A",
    "0111": "7E803411123",
    "0114": "7E80441142E80",
    "222449": "7E8056224490092",
    "020200": "7E80542020001 30".replace(" ", ""),
    "020500": "7E80442050049",
    "020C00": "7E805420C000FBC",
    "ATRV": "14.1V",
}


class FakeElm:
    """Behaves like elm_probe.Elm over a real port: I/O on a closed port raises, every command
    must pass classify(). drop_after: raise SerialException on that call (Bluetooth drop)."""
    opened = 0

    def __init__(self, port, baud, log, drop_after=None, silent=False):
        FakeElm.opened += 1
        self.log = log
        self.closed = False
        self.calls = 0
        self.drop_after = drop_after
        self.silent = silent
        self.sent: list[str] = []
        outer = self

        class Ser:
            def close(self_inner):
                outer.closed = True
        self.ser = Ser()

    def cmd(self, text, timeout=10.0):
        if self.closed:
            raise serial.SerialException("Attempting to use a port that is not open")
        assert classify(text) is None, f"unsafe command reached the adapter: {text}"
        self.calls += 1
        self.sent.append(text)
        if self.drop_after is not None and self.calls >= self.drop_after:
            raise serial.SerialException("ReadFile failed (OSError(22, 'semaphore timeout'))")
        if text.upper().startswith("AT") and text.upper() != "ATRV":
            return "OK"
        if self.silent:
            return "NO DATA"
        return CAR.get(text.upper(), "7E8037F2212" if text.startswith("22") else "NO DATA")


def wait_for(pred, timeout=10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(0.02)
    return False


@pytest.fixture
def fast(monkeypatch):
    monkeypatch.setattr(acq_mod, "RECONNECT_WAIT_S", 0.05)
    FakeElm.opened = 0


def _cfg(tmp_path, **kw):
    base = dict(port="COM99", dids=["222449", "22244B"], dtc_every_s=0.01, label="t", out_dir=tmp_path)
    base.update(kw)
    return AcqConfig(**base)


# ---------------------------------------------------------------- signals

def test_obd_decoding_on_captured_payloads():
    v = signals.decode_obd({"010C": "410C033B", "0105": "41054F", "0114": "41144780", "0103": "41030200",
                            "0106": "41068200", "010E": "410E42", "010D": "410D00"})
    assert v["rpm"] == pytest.approx(206.75)
    assert v["coolant"] == 39
    assert v["o2_up_v"] == pytest.approx(0.355)
    assert v["fuel_status"] == 2
    assert v["stft"] == pytest.approx(1.5625)
    assert v["advance"] == pytest.approx((0x42 - 63) / 2.666)     # Renault formula, not J1979
    assert v["speed"] == 0


def test_obd_decoding_ignores_wrong_or_negative_replies():
    assert signals.decode_obd({"010C": "7F0112", "0105": "", "0114": "410C0C80"}) == {}


def test_battery_and_freeze_frame_helpers():
    assert signals.battery_volts("14.1V") == 14.1
    assert signals.battery_volts("?") is None
    assert signals.freeze_frame_to_mode01("020C00", "420C000FBC") == ("010C", "410C0FBC")
    assert signals.freeze_frame_to_mode01("020C00", "7F0212") is None


def test_o2_prefers_the_v42_did():
    assert signals.o2_upstream_mv({"o2_up_v": 0.2, "222449": 146.0}) == 146.0
    assert signals.o2_upstream_mv({"o2_up_v": 0.2}) == pytest.approx(200.0)
    assert signals.o2_upstream_mv({}) is None


# ---------------------------------------------------------------- acquisition

def test_refuses_unsafe_requests(tmp_path):
    for bad in ("2E200101", "04", "3B01", "1101", "2701"):
        with pytest.raises(ValueError):
            Acquisition(_cfg(tmp_path, dids=[bad]))


def test_records_csv_dtc_mark_and_freeze_frame(tmp_path, fast):
    elms = []
    a = Acquisition(_cfg(tmp_path), elm_factory=lambda p, b, log: elms.append(FakeElm(p, b, log)) or elms[-1])
    a.start()
    try:
        assert wait_for(lambda: a.snapshot().cycles >= 2)
        a.mark("M1")
        a.read_freeze_frame()
        assert wait_for(lambda: a.snapshot().freeze is not None and any(s.mark for s in a.history()))
    finally:
        a.stop()
    st = a.snapshot()
    assert st.state == "stopped"
    assert st.latest.values["rpm"] == 800 and st.latest.values["battery"] == 14.1
    assert st.dtc.stored == "P0130" and st.dtc.pending == "P0130" and st.dtc.mil == "MIL on, 1 DTC"
    assert len(st.dtc_changes) == 1                       # repeated reads of the same state: one change
    assert st.freeze.dtc == "P0130" and st.freeze.values["rpm"] == pytest.approx(0x0FBC / 4)
    import csv
    rows = list(csv.DictReader(open(st.csv_path, encoding="utf-8")))
    assert rows and rows[0]["010C"] == "410C0C80" and rows[0]["010C_dec"] == "800"
    assert list(rows[0])[-2:] == ["battery_V", "mark"]
    assert any(r["mark"] == "M1" for r in rows)
    assert "P0130" in open(st.dtc_path, encoding="utf-8").read()
    assert all(classify(c) is None for e in elms for c in e.sent)
    assert elms[-1].closed


def test_bluetooth_drop_reconnects_and_keeps_recording(tmp_path, fast):
    made = []

    def factory(p, b, log):
        made.append(FakeElm(p, b, log, drop_after=40 if not made else None))
        return made[-1]
    a = Acquisition(_cfg(tmp_path, dtc_every_s=0), elm_factory=factory)
    a.start()
    try:
        assert wait_for(lambda: a.snapshot().reconnects >= 1 and len(made) >= 2)
        n = a.snapshot().cycles
        assert wait_for(lambda: a.snapshot().cycles >= n + 2)
        assert a.snapshot().state == "running"
    finally:
        a.stop()
    assert made[0].closed
    assert any("Adapter not answering" in t for _, t in a.snapshot().events)


def test_busy_port_is_reported_and_retried(tmp_path, fast):
    calls = []

    def factory(p, b, log):
        calls.append(1)
        raise serial.SerialException("could not open port 'COM6': PermissionError(13, 'Acesso negado.', None, 5)")
    a = Acquisition(_cfg(tmp_path), elm_factory=factory)
    a.start()
    try:
        assert wait_for(lambda: len(calls) >= 2)
        assert "Port busy" in a.snapshot().message
    finally:
        a.stop()


def test_silent_car_reinitialises_adapter(tmp_path, fast):
    made = []
    a = Acquisition(_cfg(tmp_path, dtc_every_s=0),
                    elm_factory=lambda p, b, log: made.append(FakeElm(p, b, log, silent=True)) or made[-1])
    a.start()
    try:
        assert wait_for(lambda: len(made) >= 2, timeout=15)
    finally:
        a.stop()
    assert made[0].closed


# ---------------------------------------------------------------- sessions, metrics, charts

def test_loads_committed_live_logger_csv():
    samples, changes = sessions.load(WARMUP_CSV)
    assert len(samples) == 80 and changes == []
    assert samples[0].values["coolant"] == 39 and samples[-1].values["coolant"] == 64
    ms = {m.label: m for m in metrics.compute(samples)}
    assert "First closed loop" in ms and "Coolant start → end" in ms
    assert ms["Coolant start → end"].value.startswith("39 → 64")
    assert "Switching (closed loop)" in ms


def test_list_sessions_finds_committed_and_skips_dtc_files(tmp_path):
    (tmp_path / "live_20261208_101010_x_dtc.csv").write_text("time\n")
    (tmp_path / "live_20261208_101010_x.csv").write_text("time,t_s\n")
    got = sessions.list_sessions((tmp_path,))
    assert [g.label for g in got] == ["x"]


def _s(t, **v):
    return Sample(t, "", {}, v)


def test_distance_skips_gaps_and_crossings_count_closed_loop_only():
    s = [_s(0, speed=100), _s(36, speed=100), _s(500, speed=100), _s(536, speed=100)]
    assert metrics.distance_km(s) == pytest.approx(2.0)
    o2 = [_s(0, fuel_status=2, o2_up_v=0.1), _s(5, fuel_status=2, o2_up_v=0.8),
          _s(10, fuel_status=4, o2_up_v=0.1), _s(15, fuel_status=2, o2_up_v=0.8), _s(20, fuel_status=2, o2_up_v=0.1)]
    n, mins = metrics.o2_crossings(o2)
    assert n == 2 and mins == pytest.approx(10 / 60)


def test_fuel_cut_metric():
    s = [_s(0, fuel_status=4, load=5, o2_up_v=0.04), _s(5, fuel_status=4, load=5, o2_up_v=0.06),
         _s(10, fuel_status=2, load=40, o2_up_v=0.5)]
    m = {x.label: x for x in metrics.compute(s)}
    assert m["During decel fuel cut"].value.startswith("40 / 50 / 60 mV")


def test_chart_renders_png_and_handles_no_data():
    samples, _ = sessions.load(WARMUP_CSV)
    png = charts.render(("o2", "trims", "temps", "inj"), samples)   # inj has no data: left out
    assert png and png[:8] == b"\x89PNG\r\n\x1a\n"
    assert charts.render(("inj",), samples) is None
    assert charts.render(("o2",), []) is None


def test_charts_render_concurrently():
    samples, _ = sessions.load(WARMUP_CSV)
    errors = []

    def go():
        try:
            for _ in range(3):
                assert charts.render(tuple(charts.PANELS), samples)
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)
    ts = [threading.Thread(target=go) for _ in range(4)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert not errors


def test_ddt_decoder_on_committed_snapshot():
    import json
    import local_config
    from car_studio.service.ddt_decoder import DdtDecoder
    dec, why = DdtDecoder.load(local_config.get("db"), local_config.get("ddt4all"))
    if dec is None:
        pytest.skip(why)
    snap = json.loads((ROOT / "car_data/2026-12/snapshots/20261208_121813_idle63C_v42.json").read_text(encoding="utf-8"))
    raw = {"22" + k: v["payload"] for k, v in snap["dids"].items() if v["ok"]}
    vals = dec.values(raw)
    assert vals["222449"] == 146 and vals["22244A"] == 366 and vals["222001"] == pytest.approx(64.7)
    assert [f.text for f in dec.decode("222506", raw["222506"])] == ["cold sensor"]
    assert dec.decode("222449", "7F2231") == []


# ---------------------------------------------------------------- static checks (studio lessons)

def _py_files():
    return [p for p in STUDIO.rglob("*.py") if "__pycache__" not in p.parts]


def test_every_figure_function_is_serialized():
    """matplotlib is not reentrant: a function that creates a figure must hold the lock."""
    for p in _py_files():
        tree = ast.parse(p.read_text(encoding="utf-8"))
        for fn in ast.walk(tree):
            if not isinstance(fn, ast.FunctionDef):
                continue
            makes = any(isinstance(n, ast.Attribute) and n.attr in ("subplots", "figure")
                        for n in ast.walk(fn))
            if makes:
                names = [d.id if isinstance(d, ast.Name) else getattr(d, "attr", "") for d in fn.decorator_list]
                assert "serialized" in names, f"{p.name}:{fn.name} draws without @serialized"


def test_no_expand_child_in_wrap_row():
    """Row(wrap=True) with an expand=True child renders as a grey box (Flutter Wrap)."""
    for p in (STUDIO / "car_studio/ui").glob("*.py"):
        for call in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            if not (isinstance(call, ast.Call) and getattr(call.func, "attr", "") == "Row"):
                continue
            if not any(k.arg == "wrap" and getattr(k.value, "value", False) is True for k in call.keywords):
                continue
            for n in ast.walk(call.args[0] if call.args else call):
                if isinstance(n, ast.keyword) and n.arg == "expand" and getattr(n.value, "value", None) is True:
                    pytest.fail(f"{p.name}:{call.lineno} expand=True inside Row(wrap=True)")


def test_no_bare_checkbox_in_wrap_row():
    """A Checkbox directly inside Row(wrap=True) takes a whole line (seen 2026-12-08 on Graphs)."""
    for p in (STUDIO / "car_studio/ui").glob("*.py"):
        for call in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            if not (isinstance(call, ast.Call) and getattr(call.func, "attr", "") == "Row"):
                continue
            if not any(k.arg == "wrap" and getattr(k.value, "value", False) is True for k in call.keywords):
                continue
            items = call.args[0].elts if call.args and isinstance(call.args[0], ast.List) else []
            for n in items:
                bad = (isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "Checkbox") or                       (isinstance(n, ast.Attribute) and n.attr in ("only_answered",))
                assert not bad, f"{p.name}:{call.lineno} checkbox directly in Row(wrap=True)"


def test_buttons_are_relabelled_through_content():
    """Flet 0.85 ignores button.text = ...; labels must change through .content."""
    for p in (STUDIO / "car_studio/ui").glob("*.py"):
        for node in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Assign):
                for t in node.targets:
                    assert not (isinstance(t, ast.Attribute) and t.attr == "text"), f"{p.name}:{node.lineno}"


def test_responsive_tile_fractions_close_12():
    from car_studio.ui.widgets import BREAKPOINTS, TILE_COL
    assert set(TILE_COL) == set(BREAKPOINTS)
    assert all(12 % n == 0 for n in TILE_COL.values())


# ---------------------------------------------------------------- port finder, full read

class _P:
    def __init__(self, device, description, hwid):
        self.device, self.description, self.hwid = device, description, hwid


# hwids as Windows lists them on the dev PC (2026-12-08)
_PORTS = [
    _P("COM4", "Serial Padrão por link Bluetooth (COM4)",
       r"BTHENUM\{00001101-0000-1000-8000-00805F9B34FB}_LOCALMFG&0002\7&1595214A&0&E8EECCA0F5A7_C00000000"),
    _P("COM5", "Serial Padrão por link Bluetooth (COM5)",
       r"BTHENUM\{00001101-0000-1000-8000-00805F9B34FB}_LOCALMFG&0000\7&1595214A&0&000000000000_00000000"),
    _P("COM6", "Serial Padrão por link Bluetooth (COM6)",
       r"BTHENUM\{00001101-0000-1000-8000-00805F9B34FB}_LOCALMFG&0002\7&1595214A&0&D05C89F8F4D0_C00000000"),
    _P("COM32", "com0com - serial port emulator (COM32)", r"COM0COM\PORT\CNCB1"),
]
_NAMES = {"D05C89F8F4D0": "OBDII", "E8EECCA0F5A7": "soundcore Space One"}


def _ports(names=_NAMES):
    from car_studio.service import port_finder as pf
    return pf.list_ports_info(lambda: _PORTS, lambda a: names.get(a))


def _no_probe(dev):
    raise AssertionError(f"opened {dev}")


def test_finder_picks_obd_by_pairing_name_without_opening_ports():
    from car_studio.service import port_finder as pf
    ports = _ports()
    by = {p.device: p for p in ports}
    assert by["COM5"].incoming and by["COM6"].bt_name == "OBDII" and by["COM32"].bt_address is None
    assert by["COM6"].label == "COM6 · OBDII"
    assert pf.find(ports, configured="COM4", probe=_no_probe) == ("COM6", "Adapter OBDII on COM6")


def test_finder_probes_without_touching_headphones_or_incoming_ports():
    from car_studio.service import port_finder as pf
    ports = _ports({"E8EECCA0F5A7": "soundcore Space One"})          # adapter paired with no name
    tried = []
    dev, how = pf.find(ports, configured="COM32", probe=lambda d: tried.append(d) or d == "COM6")
    assert dev == "COM6" and "ELM327" in how
    assert tried == ["COM32", "COM6"]                                 # configured first, then BT
    assert "COM4" not in tried and "COM5" not in tried
    assert pf.find(ports, None, probe=lambda d: False)[0] is None


def test_read_everything_saves_a_ddt_fit_readable_snapshot(tmp_path, fast):
    import json
    reqs = ["222449", "22244B", "22F190"]
    a = Acquisition(_cfg(tmp_path, dtc_every_s=0), elm_factory=lambda p, b, log: FakeElm(p, b, log))
    a.start()
    try:
        assert wait_for(lambda: a.snapshot().cycles >= 1)
        a.read_everything(reqs)
        assert wait_for(lambda: a.snapshot().sweep is not None and a.snapshot().sweep.path)
        assert wait_for(lambda: a.snapshot().cycles >= 3)            # live cycle resumes
    finally:
        a.stop()
    sw = a.snapshot().sweep
    assert sw.complete and sw.done == 3 and sw.replies["222449"] == "6224490092"
    snap = json.loads(pathlib.Path(sw.path).read_text(encoding="utf-8"))
    assert snap["dids"]["2449"] == {"ok": True, "payload": "6224490092", "raw": "7E8056224490092"}
    assert snap["dids"]["F190"]["ok"] is False and snap["complete"] is True


def test_read_everything_refuses_non_reads(tmp_path):
    a = Acquisition(_cfg(tmp_path))
    with pytest.raises(ValueError):
        a.read_everything(["222449", "2E244900"])


def test_full_read_list_without_database_is_the_committed_list():
    from car_studio.service.acquisition import full_read_list
    reqs = full_read_list(None)
    assert len(reqs) == 450 and all(classify(r) is None for r in reqs)


# ---------------------------------------------------------------- workshop features

FAKE_VIN = "93YTESTVIN1234567"          # synthetic, 17 chars: never the car's


def _vin_payload(v=FAKE_VIN):
    return "490201" + v.encode().hex().upper()


def test_readiness_on_captured_0101():
    from car_studio.service import obd_info
    r = obd_info.readiness("4101815521 21".replace(" ", ""))
    assert r.mil_on and r.dtc_count == 1 and r.spark_ignition
    by = {m.name: m for m in r.monitors}
    assert by["Misfire"].supported and not by["Misfire"].complete
    assert not by["Fuel system"].supported
    assert by["Catalyst"].supported and not by["Catalyst"].complete
    assert by["O2 sensor"].supported and not by["O2 sensor heater"].supported
    assert obd_info.readiness("7F0112") is None


def test_codes_descriptions_and_permanent_mode():
    from car_studio.service import obd_info
    assert obd_info.decode_codes("43010130") == ["P0130"]
    assert obd_info.decode_codes("4A0201300325") == ["P0130", "P0325"]
    assert obd_info.decode_codes("4A00") == [] and obd_info.decode_codes("7F0A11") == []
    assert obd_info.describe("P0130")[0] == "O2 sensor circuit malfunction (bank 1 sensor 1)"
    assert obd_info.describe("P0130")[1] == "Fuel and air metering"
    assert obd_info.describe("P1234")[1] == "Powertrain, manufacturer specific"
    assert obd_info.describe("U0100")[1] == "Network"


def test_identification_decoders_and_vin_mask():
    from car_studio.service import obd_info
    assert obd_info.vin(_vin_payload()) == FAKE_VIN
    assert obd_info.mask_vin(FAKE_VIN) == "93YTESTVIN1XXXXXX"
    assert obd_info.mask_vin(None) == "—"
    calid = "490401" + b"8201060715\0\0\0\0\0\0".hex()
    assert obd_info.calibration_ids(calid) == ["8201060715"]
    assert obd_info.cvns("490601A1B2C3D4") == ["A1B2C3D4"]
    assert obd_info.word("41310357", "31") == 0x357 and obd_info.byte("41301F", "30") == 31
    assert obd_info.obd_standard("411C06") == "EOBD (Europe)"


def test_health_verdicts():
    from car_studio.service import health
    from car_studio.service.acquisition import DtcState
    assert health.codes(DtcState("10:00", 0, "MIL on, 1 DTC", "P0130", "P0130")).status == "critical"
    assert health.codes(DtcState("10:00", 0, "MIL off, 0 DTC", "", "P0171")).status == "warning"
    assert health.codes(DtcState("10:00", 0, "MIL off, 0 DTC", "", "")).status == "good"
    assert health.codes(None).status == "unknown"
    assert health.battery(14.1, 800).status == "good"
    assert health.battery(12.5, 800).status == "critical"     # running and not charging
    assert health.battery(12.6, 0).status == "good"
    assert health.fuel_trims({"stft": 23.4, "ltft": -11.7}).status == "warning"
    assert health.fuel_trims({"stft": 23.4, "ltft": 0}).status == "critical"
    flat = [Sample(t, "", {}, {"fuel_status": 2, "o2_up_v": 0.1}) for t in range(0, 130, 5)]
    v = health.o2_upstream(flat)
    assert v.status == "critical" and "lean" in v.summary
    sw = [Sample(t, "", {}, {"fuel_status": 2, "o2_up_v": 0.1 if (t // 5) % 2 else 0.8}) for t in range(0, 130, 5)]
    assert health.o2_upstream(sw).status == "good"


def test_ident_job_permanent_codes_and_min_max(tmp_path, fast, monkeypatch):
    extra = {"0902": "7E8101449020139335954\n7E82145535456494E31\n7E822323334353637".replace(" ", ""),
             "0131": "7E80441310357", "0A": "7E8044A010130"}
    monkeypatch.setitem(CAR, "0131", extra["0131"])
    monkeypatch.setitem(CAR, "0A", extra["0A"])
    monkeypatch.setitem(CAR, "0902", extra["0902"])
    a = Acquisition(_cfg(tmp_path), elm_factory=lambda p, b, log: FakeElm(p, b, log))
    a.start()
    try:
        assert wait_for(lambda: a.snapshot().ident is not None and a.snapshot().dtc.time and a.snapshot().cycles >= 2)
    finally:
        a.stop()
    st = a.snapshot()
    from car_studio.service import obd_info
    assert obd_info.vin(st.ident.raw["0902"]) == FAKE_VIN
    assert obd_info.word(st.ident.raw["0131"], "31") == 0x357
    assert st.dtc.permanent == "P0130" and st.dtc.raw_0101.startswith("4101")
    assert st.stats["rpm"] == (800, 800)


def test_report_has_codes_and_never_the_full_vin(tmp_path):
    from car_studio.service import report
    from car_studio.service.acquisition import DtcState, FreezeFrame, Ident
    d = report.ReportData(plate="ABC1D23", odometer_km="174882", notes="<script>x</script>",
                          dtc=DtcState("10:00", 0, "MIL on, 1 DTC", "P0130", "P0130", "", "4101815521 21".replace(" ", "")),
                          freeze=FreezeFrame("10:01", "P0130", {"rpm": 1007.0, "coolant": 33.0}, {}),
                          ident=Ident("10:00", {"0902": _vin_payload(), "0131": "41310357"}),
                          latest={"rpm": 800.0}, stats={"rpm": (790.0, 810.0)})
    html_text = report.build_html(d)
    assert "P0130" in html_text and "O2 sensor circuit malfunction" in html_text
    assert FAKE_VIN not in html_text and "93YTESTVIN1XXXXXX" in html_text
    assert "<script>x</script>" not in html_text            # notes are escaped
    assert "Readiness monitors" in html_text and "855 km" in html_text      # 0x0357 since clear
    p = report.save(d, tmp_path)
    assert p.name.endswith("_ABC1D23.html") and p.read_text(encoding="utf-8") == p.read_text(encoding="utf-8")


def test_ecu_database_install(tmp_path, monkeypatch):
    import zipfile
    from car_studio.service import ecu_database as db
    from car_studio.service.ddt_decoder import DEFINITION
    monkeypatch.setattr(db, "DB_DIR", tmp_path / "app" / "ddt")
    monkeypatch.setattr(db, "DDT4ALL_DIR", tmp_path / "app" / "ddt4all")
    good = tmp_path / "ecu.zip"
    with zipfile.ZipFile(good, "w") as zf:
        zf.writestr(f"ecus/{DEFINITION}", "{}")
    bad = tmp_path / "other.zip"
    with zipfile.ZipFile(bad, "w") as zf:
        zf.writestr("x.json", "{}")
    assert db.check_db_zip(good) is None and "no V42" in db.check_db_zip(bad)
    seen = []
    dest = db.install_db(good, seen.append)
    assert dest.read_bytes() == good.read_bytes() and seen[-1] == 1.0
    assert not list(dest.parent.glob("*.part"))
    with pytest.raises(ValueError):
        db.install_db(bad)
    repo = tmp_path / "ddt4all-master" / "ddt4all-master" / "src" / "ddt4all" / "core" / "ecu"
    repo.mkdir(parents=True)
    (repo / "ecu_file.py").write_text("# stub")
    src = db.install_ddt4all(tmp_path / "ddt4all-master")
    assert (src / "ddt4all" / "core" / "ecu" / "ecu_file.py").is_file()
    (tmp_path / "empty").mkdir()
    with pytest.raises(ValueError):
        db.install_ddt4all(tmp_path / "empty")


def test_link_error_messages_say_what_to_do():
    from car_studio.service.acquisition import link_error_text
    seen = "could not open port 'COM6': OSError(22, 'O tempo limite do semáforo expirou.', None, 0)"   # 2026-12-08
    assert "turn the ignition on" in link_error_text(serial.SerialException(seen))
    assert "busy" in link_error_text(serial.SerialException("could not open port 'COM6': PermissionError(13, 'Acesso negado.', None, 5)"))
    assert "not found" in link_error_text(serial.SerialException("could not open port 'COM9': FileNotFoundError(2, 'x')"))


# ---------------------------------------------------------------- fields picked to graph (All values)

def test_extra_reads_are_recorded_apart_and_merged_on_load(tmp_path, fast):
    a = Acquisition(_cfg(tmp_path, dids=["22244B"]), elm_factory=lambda p, b, log: FakeElm(p, b, log))
    with pytest.raises(ValueError):
        a.set_extra(["2E244901"])                          # a write is never polled
    a.set_extra(["222449", "22244b", "222449"])            # already configured / duplicates dropped
    assert a.extra == ["222449"]
    a.start()
    try:
        assert wait_for(lambda: a.snapshot().cycles >= 3)
    finally:
        a.stop()
    st = a.snapshot()
    assert st.latest.raw["222449"].startswith("622449")
    import csv
    main = list(csv.DictReader(open(st.csv_path, encoding="utf-8")))
    assert "222449" not in main[0]                         # live_logger's columns stay as they were
    csv_path = pathlib.Path(st.csv_path)
    extra_path = csv_path.with_name(csv_path.stem + "_extra.csv")
    extra = list(csv.DictReader(open(extra_path, encoding="utf-8")))
    assert len(extra) >= 3 and {r["request"] for r in extra} == {"222449"}
    assert [i.path for i in sessions.list_sessions([tmp_path])] == [csv_path]
    samples, _ = sessions.load(csv_path)
    assert samples and all(s.raw.get("222449", "").startswith("622449") for s in samples)


def test_graph_keys_map_to_the_ecu_reads_behind_them():
    from car_studio.ui.context import watch_requests
    assert watch_requests(["rpm", "battery", "222449", "222001:Engine speed", "222001:Other", "21f0"]) == \
        ["222449", "222001", "21F0"]


def test_value_key_matches_decoded_values():
    import local_config
    from car_studio.service.ddt_decoder import DdtDecoder
    dec, why = DdtDecoder.load(local_config.get("db"), local_config.get("ddt4all"))
    if dec is None:
        pytest.skip(why)
    for req in dec.read_requests():
        for name, _ in dec.fields_of(req):
            key = dec.value_key(req, name)
            assert key == req or key == f"{req}:{name}"
            assert dec.label(key)
    assert dec.value_key("222449", "x") == "222449"


def test_all_values_mounts_one_page_of_answered_fields():
    """6.9k mounted controls made every switch to All values stutter (~280 ms of diff)."""
    from car_studio.ui.context import AppState, Ctx
    from car_studio.ui.pages_ecu import AllValuesPage
    st = AppState()
    st.load_decoder()
    if st.decoder is None:
        pytest.skip(st.decoder_msg)
    p = AllValuesPage(Ctx(None, st, lambda f: f, lambda m: None))
    p.shown()
    assert len(p.table.controls) <= p.PAGE_ROWS
    assert all(p._has_value(p.rows[k][1]) for k in p.rows if p.rows[k][0] in p._matches)
    p.filter.value = "222051"                     # asked for: listed even without a value
    p._apply_filter(first_page=True)
    assert [r.data.split()[0] for r in p._matches] == ["222051"]


# ---------------------------------------------------------------- trip analysis

def _drive(lean_driving=0.0, o2_stuck=None, cut_mv=50.0, volts=14.1, codes_at=None, gap=None, end_s=1200):
    """A 20-minute trip sampled every 2 s: cold idle, road with a deceleration every 2 min, warm
    idle. Faults are injected through the arguments."""
    from car_studio.service.acquisition import DtcState
    out = []
    t = 0.0
    while t <= end_s:
        if gap and gap[0] < t < gap[1]:
            t += 2
            continue
        cool = min(90.0, 40 + t / 600 * 50)
        idle = t < 120 or t >= 900
        decel = not idle and int(t) % 120 < 10
        closed = t >= 150 and not decel
        v = {"coolant": cool, "battery": volts, "ltft": 1.0, "stft": 2.0 if int(t / 2) % 2 else -2.0}
        if idle:
            v.update(speed=0, rpm=800 + (20 if int(t / 2) % 2 else 0), load=25, map=35)
        elif decel:
            v.update(speed=60, rpm=2000, load=10, map=25)
        else:
            v.update(speed=80, rpm=2500, load=50, map=60)
            v["stft"] += lean_driving
        v["fuel_status"] = 2 if closed else 4 if decel else 1
        mv = (800 if int(t / 2) % 2 else 100) if closed else cut_mv if decel else 450
        if o2_stuck and o2_stuck[0] <= t <= o2_stuck[1]:
            mv = o2_stuck[2]
        v["o2_up_v"] = mv / 1000
        out.append(Sample(t, "", {}, v))
        t += 2
    changes = [DtcState(time="00:00:05", t_s=5, mil="MIL off")]
    if codes_at:
        changes.append(DtcState(time="00:11:40", t_s=codes_at, mil="MIL off", pending="P0130"))
    return out, changes


def test_trip_healthy_drive_finds_nothing():
    from car_studio.service import trip
    samples, changes = _drive()
    t = trip.analyse(samples, changes)
    by = {f.system: f for f in t.findings}
    assert t.status == "good", [(f.system, f.status, f.title) for f in t.findings]
    assert all(f.status == "good" for f in t.findings), [(f.system, f.status, f.title) for f in t.findings]
    assert "7 of 7 decelerations" in by["O2 sensor response to fuel cut"].evidence
    summary = dict(t.summary)
    assert summary["Max speed"] == "80 km/h" and summary["Decelerations with fuel cut"] == "7"


def test_trip_flags_injected_faults_with_where_and_codes():
    from car_studio.service import trip
    samples, changes = _drive(lean_driving=16.0, o2_stuck=(400, 620, 200), cut_mv=600, volts=13.0,
                              codes_at=700, gap=(1000, 1040))
    t = trip.analyse(samples, changes)
    by = {f.system: f for f in t.findings}
    assert t.status == "critical"
    assert [f.status for f in t.findings] == sorted((f.status for f in t.findings), key=trip.ORDER.get)
    o2 = by["O2 sensor activity (upstream)"]
    assert o2.status == "critical" and "P0134" in o2.could_set
    assert any(400 <= e.t0 <= 430 and e.t1 >= 600 for e in o2.episodes)     # warm (75 °C) from 420 s
    cut = by["O2 sensor response to fuel cut"]
    assert cut.status == "warning" and len(cut.episodes) == 5 and "5 of 7" in cut.title   # 2 fell in the stuck window
    trims = by["Fuel mixture (fuel trims)"]
    assert trims.status == "warning" and trims.could_set == ("P0171",)
    assert "under load only" in trims.advice and "P0130" in trims.advice     # the stored code is named
    assert by["Charging system"].status == "warning" and by["Charging system"].could_set == ("P0562",)
    codes = by["Trouble codes during the trip"]
    assert codes.status == "critical" and "P0130 at 11.7 min" in codes.title and "80 km/h" in codes.title
    assert by["Recording quality"].status == "warning"
    assert "System too lean" in trims.code_lines()[0]
    png = charts.render(("o2", "trims"), samples, None, 800, 120, changes,
                        [(e.t0, e.t1, f.status, e.note) for f in t.findings for e in f.episodes])
    assert png and png[:4] == b"\x89PNG"


def test_trip_says_unknown_when_the_drive_lacks_the_conditions():
    from car_studio.service import trip
    samples, changes = sessions.load(WARMUP_CSV)       # 5 min of idle, 39 -> 64 °C
    by = {f.system: f for f in trip.analyse(samples, changes).findings}
    assert by["O2 sensor response to fuel cut"].status == "unknown"      # never moved
    assert by["Cooling system"].status == "unknown"                       # never reached 80 °C
    assert by["O2 sensor activity (upstream)"].status == "good"          # closed loop: the ECU judged it ready
    assert trip.analyse([], []).findings == []


def test_trip_on_the_first_real_road_test():
    """2026-12-08 18:22, 13 min / 6.9 km from cold: the engine peaked at 68 °C and cooled on the
    road (thermostat open?); the V42 flags overrun fuel cut as fuel status 1, not 4."""
    from car_studio.service import trip
    samples, changes = sessions.load(ROAD1_CSV)
    t = trip.analyse(samples, changes)
    by = {f.system: f for f in t.findings}
    assert dict(t.summary)["Decelerations with fuel cut"] == "7"
    assert by["O2 sensor response to fuel cut"].status == "good"
    assert by["O2 sensor activity (upstream)"].status == "good"
    cool = by["Cooling system"]
    assert cool.status == "warning" and "P0128" in cool.could_set and cool.episodes
    assert t.status == "warning"


def test_trip_overheat_and_thermostat():
    from car_studio.service import trip
    hot = [Sample(t, "", {}, {"coolant": 95 + t / 60, "rpm": 800}) for t in range(0, 1000, 5)]
    assert trip.check_coolant(hot).status == "critical"
    cold = [Sample(t, "", {}, {"coolant": 40 + t / 100, "rpm": 2000, "speed": 70}) for t in range(0, 1200, 5)]
    f = trip.check_coolant(cold)
    assert f.status == "warning" and "P0128" in f.could_set


def test_trip_fuel_cut_fails_on_every_deceleration():
    from car_studio.service import trip
    samples, _ = _drive(cut_mv=600)
    f = trip.check_o2_fuel_cut(samples)
    assert f.status == "critical" and len(f.episodes) == 7


def test_trip_on_the_second_road_test_starting_warm():
    """2026-12-08 19:49, 18 min / 9.8 km, started at ~78 °C: peaked at 82 °C, then fell to 66 °C at
    75 km/h under full load. Revving at a standstill must not count as idle."""
    from car_studio.service import trip
    samples, changes = sessions.load(ROAD2_CSV)
    by = {f.system: f for f in trip.analyse(samples, changes).findings}
    cool = by["Cooling system"]
    assert cool.status == "warning" and "P0128" in cool.could_set
    assert any(e.t1 - e.t0 >= 180 for e in cool.episodes)
    assert by["Idle stability"].status == "good"
    assert by["O2 sensor response to fuel cut"].status == "good"
