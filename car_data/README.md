# Car data (VIN masked)

Measurements from the owner's Logan, copied from the git-ignored `logs/` with
`tools/sanitize_car_data.py`:
- The VIN is replaced by `X` in every form (ASCII, hex, reversed).
- Raw frames of replies that carried it are dropped.
- The copy is written only if a scan finds no 6-character piece of the VIN.

Everything else is unchanged.

To add a new session (run from `tools/`):

```
python sanitize_car_data.py --out ../car_data/<yyyy-mm> --vin-from ../logs/snapshots/<a snapshot with 2181>.json <files...>
```

## 2026-12

| File | What |
|---|---|
| `elm_20261207_*.log` | First session: bus probing, generic OBD, P0130, mode-02 freeze frame, 2180–2183 |
| `elm_20261208_121139.log` | Session 01, step 1: link check |
| `elm_20261208_121148.log` | Engine off: coolant / IAT / first V42 DIDs |
| `elm_20261208_12313x.log`, `..._123141.log` | K-line fast init at 26, 51, 2C, 01 (all fail) |
| `elm_20261208_123153.log` | CAN probes 745/765, 743/763 (no data) |
| `snapshots/20261208_121813_idle63C_v42.json` | V42_2A_56 DID sweep at idle, about 65 °C: 398 of 450 answered |
| `snapshots/20261208_122002_idle_21.json` | Service-21 sweep 00–FF |
| `snapshots/20261208_122529_idle_disc.json` | 1383 rival-only DIDs: 0 answered |
| `live_20261208_121303_warmup_from39C.csv` | Warm-up log 39 → 64 °C (OBD PIDs decoded; DIDs raw) |
| `live_20261208_182232_road1.csv`, `..._road1_dtc.csv` | Road test 1: cold start at 36 °C, 13 min, 6.9 km (`live_logger.py --drive`) |
| `live_20261208_194913_road2.csv`, `..._road2_dtc.csv` | Road test 2: started at about 78 °C, 18 min, 9.8 km |
| `elm_20261208_201547.log` | Service 19 `1902FF` (P0130 circuit open), service 23 refusals, A/C and fan DIDs, `ATRV` engine off |
| `elm_20261208_201627.log` | P0130 extended data (`1906…`) and the three LBUP snapshots (`190401300901`), catalyst record |
| `elm_20261208_201718.log` | `0131`, `0121`, `0130`: distance since clear, MIL distance, warm-ups |
| `elm_20261208_203510.log` | Extended session `10C0`: service-23 knock flag (`09`, set), ignition advance state; back with `1081`. Engine off |
| `elm_20261208_203814.log` | Routine 0A (O2 heater test) refused `7F 31 22`, engine off |
| `elm_20261208_204015.log` | Warm idle: knock DIDs (`FFFF`), routine 0A refused again, heater PWM about 95 % |
| `elm_20261208_204048.log` | Warm idle: service-23 knock flag again (`F9`, set) |
| `elm_20261208_204108.log` | Warm idle: both O2 sensors every 0.43 s for 38 s (worn catalyst) |
| `elm_20261208_204215.log` | Idle then steady 2400 rpm: rpm, knock noise, both O2 |
| `elm_20261208_205005.log` | CAN scan of 9 Renault addresses: only the engine ECU answers |
| `elm_20261208_205131.log` | `10C0` output tests (pump, fans, canister, throttle): all refused `7F 30 22`, engine off |
| `elm_20261208_205208.log` | Engine off: held 245 rpm, engine status stalled, crank signal not detected |
| `elm_20261208_205353.log` | Ignition on: output tests and routine 0A in `10C0`, all refused `7F 3x 22` |
| `elm_20261208_205418.log` | Fuel pump test in the default session: `7F 30 7F` |
| `elm_20261208_205627.log` | Phase recognition counters (not growing since session 01), distance since clear |
| `live_20261208_205918_cata.csv` (+ `_dtc.csv`) | Catalyst road test, 25 min: both O2 sensors every 1.5 s, speed, rpm, load, coolant, fuel status |
| `live_20261209_083345_cold_idle.csv` (+ `_dtc.csv`) | Cold start after an overnight soak, 19 min idle, wiggle test; O2, heater PWM and strategy, coolant, IAT, trims; P0130 goes pending in the first 2 min |
| `elm_20261209_083328.log` | Cold soak, ignition on: coolant and intake air 30 °C, battery 12.2 V |
| `elm_20261209_085303.log` | After the cold start: full `1902FF` list (only P0130-13 failed), P0130 extended data (64 occurrences) |
| `live_20261208_202110_ac_cycle.csv` | A/C cycle at warm idle: off 1.5 min, on 2 min, off |
| `decode_V42_idle63C.txt` | All 666 fields of the V42 sweep, decoded with the V42 definition |
| `fit_20261208_all3_v2.txt` | Definition ranking over the three snapshots (fixed scorer) |
| `reads_V42_2A_56.txt`, `reads_disc_20261208.txt` | Read lists used for the sweeps (DID numbers only) |
