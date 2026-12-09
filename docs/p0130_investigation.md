# P0130 investigation: timeline, findings, hypotheses

**Car:** Renault Logan 2012 (MY2013), 1.0 16V D4D Hi-Flex, 174 882 km (ECU odometer, 2026-12-08
morning), about 174 898 km after the evening road tests.
**Fault:** P0130, "O2 Sensor - Upstream" (V42 DTC device 0x0130). It keeps coming back after
both lambda sensors were replaced.
**Owner's working view:** the lambda fault is a symptom, not the cause. The data so far neither
confirms nor rules this out (see §5).

Last updated: 2026-12-09, morning (cold-start test). Before that: 2026-12-08, evening (session 02: two road tests, the ECU's P0130 record, A/C test,
extended-session reads, routine and output tests, fast O2 and knock logs, CAN scan, phase counters).
Detail for every value is in [data_dictionary.md](data_dictionary.md).

**Where it stands (2026-12-09 morning):**
- **P0130 is set on a cold start, before the sensor lights off** (F28). Cold soak, 30 °C: the ECU
  goes into closed loop 11–28 s after the start while the upstream sensor still rests at the bias
  voltage (360–470 mV); it starts switching about 53 s after the heater comes on. The code went
  from not pending to pending within the first 2 min. **Main lead now: sensor / heater light-off
  too slow (H2, H5).** Next: heater resistance and supply, sensor part number (A3, O1).
- **Wiring and connector are not the cause** (F29): heavy wiggling with the engine running gave a
  clean signal in all 40 samples (H1 weakened).
- **Thermostat confirmed stuck open** (F30): upper radiator hose warm at 56 °C coolant; coolant
  and intake air both 30 °C after the night, so the coolant sensor is fine.

Earlier summary (2026-12-08 evening):
- **P0130 is an electrical "circuit open" fault.** At each failure the ECU saw the upstream
  signal resting at about 360–440 mV, the voltage it puts on the wire itself when nothing drives
  it. H1 (wiring/connector) and H2 (sensor not hot enough to produce a signal) fit; a truly lean
  mixture (H3) or an exhaust leak (H4) would read low, not rest there.
- **The engine never reaches working temperature: thermostat stuck open** (new, F12). This keeps
  the exhaust and the sensor cold and may be what lets H2 happen.
- **The A/C is low on refrigerant** (leak likely). Compressor, clutch, relay and the ECU's control
  work (§7).
- **Knock sensor: the ECU flags it as broken** (F19, F21): RAM flag "Breakdown of knock sensor" = 1,
  counters stuck at `FFFF`, and the knock noise falls as rpm rises. A separate fault (H8), no code.
- **The catalyst works at steady cruise** (F27): on the road at a steady 60–70 km/h the downstream
  O2 sits flat at about 620 mV while the upstream switches. The parked test that made it look worn
  (F20) was done with a cool catalyst and no load. Not a P0130 lead.
- **The upstream sensor itself is healthy when warm** (F20): 48–903 mV, about 0.4 Hz at idle.
- **The ECU refuses every routine and output test** (F22, F23), with the ignition on and the
  engine off or running: a condition we do not meet, probably security access, which is never
  sent. These tests need a workshop tool with the Renault protocol (CLIP or equivalent).
- **Phase recognition counters are not growing** (F26): H6 is history, not an active fault.
- **Only the engine ECU is on CAN** (F25); the body module (UCH) and the rest need the K-line.

## 1. Where we want to get

1. **Root cause of P0130**, backed by measurements and not by elimination alone.
2. **A fix that holds:** no P0130 (stored or pending) over at least 10 cold starts and 1000 km
   after the repair. The ECU's own counters show it: distance since clear (F431) and occurrence
   counter (service 19 06).
3. **Knock sensor status** settled: working, or broken and replaced. This is a separate fault.
3b. **A/C cooling again**, with the cause found (§7). This is a separate fault.
3c. **Engine at working temperature** (85–95 °C on the road) after the thermostat is replaced
   (F12). Possibly linked to P0130 (H10).
4. Secondary: a working diagnostic toolset for this car, covering live data, verified actuator
   tests and, if worth the effort, the body modules on the K-line (dash lamps).

## 2. Timeline

| When | Event | Source |
|---|---|---|
| well before 2025 | P0130 first appears | owner |
| unknown | Upstream **and** downstream lambda sensors replaced; P0130 returns | owner |
| unknown | Knock sensor disconnected for a while; owner believes it does not work | owner |
| unknown, recent | A/C stops cooling; constant hiss while on (before, only briefly at switch-on) | owner |
| 2012-07-23 | ECU programmed by Valeo with software 237101976R (label number) | `21F1`, `21F0` |
| 2012-09-05 | Software/calibration 237103164R / 8201060715 programmed at the plant (inferred) | `21FF`, `2180` |
| 2025-08-01 | Brazilian gasoline goes from E27 to E30 (CNPE). A temporary E32 is reported for 2026. | public sources |
| about 855 km before 2026-12-08 (≈ 174 027 km) | DTCs last cleared | F431 |
| 174 044 km (17 km after the clear) | P0130 first appearance since the clear, per the ECU's own record. The freeze-frame figure below says 42 km; the two sources differ and neither is explained yet. | `1906…87` |
| 42 km after that clear | P0130 freeze frame stored | EF31 |
| at that time | MIL on for 150 km in total since the clear; 31 warm-ups since the clear | F421, F430 |
| 2026-12-07 | First session: ECU on CAN 7E8; generic OBD; P0130 stored + pending, MIL on; mode-02 freeze frame read | `logs/elm_20261207_*` |
| 2026-12-08 | Session 01, listed below | `logs/*20261208*` |
| 2026-12-08 18:22 | Road test 1: cold start at 36 °C, 13 min, 6.9 km, up to 108 km/h | `live_20261208_182232_road1.csv` |
| 2026-12-08, ≈ 174 888 km | P0130 "last disappeared" (the ECU's test passed), during road test 1 | `1906…85` |
| 2026-12-08 19:49 | Road test 2: started at about 78 °C, 18 min, 9.8 km, up to 100 km/h | `live_20261208_194913_road2.csv` |
| 2026-12-08 20:15 | Service 19: DTC list, P0130 extended data and the 3 LBUP snapshots; service 23 tried | `elm_20261208_2015*`–`2017*` |
| 2026-12-08 20:21 | A/C cycle test at warm idle | `live_20261208_202110_ac_cycle.csv` |
| 2026-12-08 20:35 | Extended session `10C0`: the 3 service-23 reads, engine off; routine 0A tried engine off | `elm_20261208_203510.log`, `elm_20261208_203814.log` |
| 2026-12-08 20:40 | Engine at idle, warm (78–83 °C): routine 0A tried again; knock DIDs; service-23 knock flag again; fast O2 log (0.43 s); rev to 2400 rpm with knock noise and both O2 | `elm_20261208_204015.log`, `_204048`, `_204108`, `_204215` |
| 2026-12-08 20:50 | CAN scan; output tests in `10C0` (refused); held-rpm check | `elm_20261208_205005.log`, `_205131`, `_205208` |
| 2026-12-08 20:53 | Ignition confirmed on: output tests and routine 0A again (refused); pump test in the default session | `elm_20261208_205353.log`, `_205418` |
| 2026-12-08 20:56 | Phase recognition counters re-read | `elm_20261208_205627.log` |
| 2026-12-08 20:59 | Catalyst road test, 25 min | `live_20261208_205918_cata.csv` |
| 2026-12-09 08:33 | Cold soak: A0 read (ignition on), cold start, 19 min idle with wiggle test; service 19 afterwards | `live_20261209_083345_cold_idle.csv`, `elm_20261209_083328.log`, `elm_20261209_085303.log` |

Session 01 found:
- ECU identified as Valeo **V42** (label + DID sweep).
- About 400 manufacturer DIDs read.
- Warm-up logged from 39 to 64 °C.
- K-line test inconclusive; pin 15 open.
- `22EFxx` found to be the stored freeze frame.

Session 02 (evening) found:
- P0130 failure type **"circuit open"** and the ECU's three snapshots of it (F9, F10).
- The upstream sensor working normally through two road tests (F11).
- The engine never reaching working temperature: thermostat stuck open (F12).
- The A/C low on refrigerant, with the compressor engaging (§7).
- The car's own data corrected two rules of the trip analysis: the V42 reports overrun fuel cut
  as PID 03 = 1, not 4 (F13); a warm-engine gate of 75 °C hid every check on this engine.

## 3. What is established

| # | Finding | Confidence |
|---|---|---|
| F1 | The engine ECU is a Valeo V42 (DDT V42_2A_56). It answers 398 of 450 V42 reads and 0 of 1383 rival-only reads. The label says V42 / 237101543R. | verified |
| F2 | Decoding of rpm, coolant, speed, MAP, IAT and downstream O2 agrees with OBD. The other ~650 decoded fields are trusted only through the definition. | verified for 6 fields |
| F3 | P0130 freeze frame: **closed loop**, STFT **+23.4 %**, LTFT −11.7 %, coolant 33 °C, IAT 32 °C, 1007 rpm, load 38 %, MAP 40 kPa, 0 km/h. The ECU was adding fuel because the upstream signal read lean. | verified (mode 02 = `22EFxx`) |
| F4 | On a warm start (39 °C) the upstream sensor switches normally: 100–820 mV, 36 crossings of 450 mV in 67 samples. Closed loop from about 45 °C, trims within ±4 %. **Not reproduced: a cold start.** | measured |
| F5 | Warm idle: MAP sensor 364 hPa against model 371 hPa; misfire counters 0/0/0/0; injection time spread 2.3 % across cylinders | measured (V42 decode) |
| F6 | The fault recurs quickly (42 km after a clear) and intermittently (MIL on for only 150 of 855 km) | verified (OBD mirrors) |
| F7 | Only the engine ECU answers diagnostics on CAN. K-line fast init fails at every address, including the negative controls, so it is inconclusive. OBD pin 15 is open (not grounded). | measured |
| F8 | PID 0E is encoded with Renault's formula `(x − 63)/2.666`, not J1979's. Advance at idle is about +1 to +1.5°. | explained |
| F9 | **P0130 = device 0x0130, failure type 0x13 "circuit open"** (`1902FF` → `59 02 FF 01 30 13 E8`; type names from the V42 definition). Status 0xE8: warning lamp requested, confirmed, failed since clear; **not** failed in the current cycle. Extended data (`1906013013xx`): occurrence counter **60**; first appearance 174 044 km; last disappearance 174 888 km (road test 1); distance with the failure present now: 0. No other DTC in the list. | verified (service 19) |
| F10 | **The ECU's three P0130 snapshots** (`190401300901`, "LBUP diagnostic"): the upstream signal **rests at 361 / 356 / 439 mV** with the heater commanded at **98 / 90 / 100 %**. Conditions: (1) 57 °C, 836 rpm, standing; (2) **31 °C**, 751 rpm, standing; (3) 73 °C, 1810 rpm, 10 km/h. Battery 13.4–14.2 V. A working sensor swings 0–900 mV; resting near 450 mV is the ECU's own bias, i.e. no signal reaching it. | verified (decoded with the V42 definition) |
| F11 | **The upstream sensor works through two road tests** (31 min, 16.7 km): 62 + 96 crossings of 450 mV in closed loop; **0 mV on all 19 overrun fuel cuts**; ~900 mV at full load. Fuel trims −3 to 0 % (short + long). Cold start at 36 °C: closed loop after 0.5 min, signal live after about 1.3 min, STFT −2 to +6 %. The freeze-frame condition (STFT +23 % at 33 °C) was **not reproduced**. | measured |
| F12 | **The engine never reaches working temperature: thermostat stuck open** (or opening far too early). Road test 1: peak 68 °C, then **cooled to 62 °C at 50–80 km/h**. Road test 2: peak 82 °C, then **82 → 66 °C at 75 km/h under full load**; at a standstill it warms, on the move it cools. At warm idle with the radiator fan on (A/C test): 75 → 68 °C in 2 min. Restart after 5 min off: 78 → 67 °C in 9 s (radiator water reaching the engine at once). Not yet excluded: a coolant sensor reading low (test: cold-soak comparison with IAT, §6). | measured, 4 independent signs |
| F13 | The V42 reports overrun fuel cut and full-load enrichment as **PID 03 = 1** ("open loop, conditions not met"), not 4. Tools that expect 4 miss every deceleration. | measured |
| F14 | Readiness (PID 01): catalyst, O2 sensor, misfire and comprehensive components **not complete**. Catalyst DTC record (`190404200901`): status 0x50, test not completed since the clear. | verified |
| F15 | Upstream heater strategy (`222506`) stays **"cold sensor" for 7.7 min** after a 36 °C start while the signal already switches, then "start strategy applied"; it never showed "hot" in 13 min. Heater PWM `22244B` **94–98 % throughout** both road tests. The normal value for this ECU is not known. | measured |
| F16 | The downstream O2 (`22244A`) switches across 0–820 mV: 51 crossings against 96 upstream in road test 2. A good catalyst keeps it steadier. Possible catalyst wear was suspected; **not supported by F27** (flat at steady cruise). Samples every 4.7 s alias the switching. | measured, weak; superseded by F27 |
| F17 | Battery 12.5 V engine off right after driving (`ATRV`); 13.4–14.2 V running in the P0130 snapshots. | measured |
| F18 | Service 23 (the 3 approved addresses) is refused in the default session: `7F 23 7F` (service not supported in active session). In the extended session `10C0` (positive `50 C0`; back with `1081` → `50 81`) all three answer. | measured |
| F19 | Service 23 in `10C0`: `61EC` "Breakdown of knock sensor" byte `09` engine off and `F9` at idle. The ECU is big-endian, so bitoffset 7 is the **least significant bit: 1 = knock sensor broken**, both times. The other bits of the byte are not defined. `7008` "Fuel ignition advance state" and `7BFC` its initial value: `00`. | measured; bit convention from ddt4all `ecu_data.py` |
| F20 | **Fast O2 log at warm idle** (83 °C, closed loop, 0.43 s per sample, 38 s): upstream 87–874 mV, 30 crossings of 450 mV (about 0.4 Hz): **healthy**. Downstream sits at about 80 mV and spikes to about 730 mV, with 24 crossings, in step with the upstream one. At a steady 2400 rpm it still follows (about 100 ↔ 700 mV). A good catalyst keeps the downstream signal steady, so this looked like low oxygen storage. **Revised by F27: parked, no load, after a cool run; the catalyst was not at working temperature.** | measured; conclusion withdrawn |
| F21 | Knock DIDs at warm idle: counters `222847`–`22284A` all `FFFF`; mean knock noise `22284D` 78–93 at 800 rpm and **41–57 at 2400 rpm**. A working sensor's noise rises with rpm. | measured |
| F22 | **Routine 0A (upstream heater test) is refused** with `7F 31 22` (conditions not correct), engine off and at warm idle, inside `10C0`. Status `310A01` → `71 0A 00` (not activated). The unknown condition was not chased; security access (27) is never sent. Heater PWM `22244B` was 0 engine off and `F2`–`F3` (about 95 %) at idle. | measured |
| F23 | **Every output test is refused** in `10C0` with `7F 30 22` (conditions not correct), engine off, ignition on, 12.4–12.5 V: fuel pump relay `3002`, fans `3003` / `3004`, canister `3020`, throttle `3001`. Nothing moved. **Repeated with the ignition confirmed ON** (the first run may have been in the ECU's after-run with the key off): same `7F 30 22`, and routine 0A again `7F 31 22`; status replies `70 xx 00` (not active). In the default session the same request gives `7F 30 7F` (not supported in this session), so `10C0` is the right session and the refusal is a condition. With routine 0A (F22) this means the V42 blocks all its tests under a condition we do not meet: probably security access (27), which is never sent. The tool itself sent each command correctly. | measured |
| F24 | Engine off, the ECU still reports **245 rpm** (`010C`, `22F40C` and `222002` all `03D5`), constant. Engine status `222010` "engine stalled", crank signal `222161` "not detected", sync `222014` / `222016` not synchronized. **A held last value, not phantom rotation**; it explains nothing. | measured |
| F25 | CAN scan, ignition on: only the engine ECU (7E0/7E8) answers. 740, 742, 743, 744, 745 (UCH), 74B, 74D, 7E1 and 7E2: NO DATA to `3E01` and `2180`. The body module and the rest are on the K-line, which this adapter does not reach (pin 15 open). This clone also rejects `ATFCSM1`. | measured |
| F26 | Phase recognition counters re-read (ignition on, about 16 km and 7–8 starts after session 01; distance since clear `0131` = 871 km): crank-sync losses `222162` **649** (same), recognition failures `222234` **27 655** (+2), successes `222235` **379** (same), no decision `222239` **10 174** (+2), rephasings `22223B` **336** (same); `222233` 535, `222237` 0. **The counts are old; the fault is not active now.** | measured |
| F27 | **Catalyst road test** (24.8 min, up to 109 km/h, `live_20261208_205918_cata.csv`, 1.5 s per sample): in the two steady 45 s windows (60–70 km/h, closed loop) the upstream crossed 450 mV 11 and 13 times while the **downstream crossed 4 and 0 times, mean 615–619 mV, SD 35–88 mV**: the catalyst stores oxygen. Over the whole trip, with speed changes, the ratio of crossings is about 0.6, which transients and the slow sampling inflate. Coolant again fell to **64 °C at 60–100 km/h** and came back to 84 °C only in town traffic (F12). P0130 still stored and pending, no new code. | measured |
| F28 | **Cold start 2026-12-09** (overnight soak; coolant 30 °C, intake air 30 °C, battery 12.2 V engine off; samples every 2.4 s). Start at 39 s, heater PWM `22244B` 191→231 (about 90 %). **Closed loop at 50 s and from 67 s (coolant 32–34 °C) while the upstream O2 rests at 356–468 mV**; first real switching (229 ↔ 708 mV) at about 92 s, i.e. ~53 s after the heater came on. Pending DTCs (mode 07): **none at 08:33:48, P0130 at 08:35:49**. Heater strategy `222506` "cold sensor" through the whole 19 min. A healthy heated sensor usually lights off in 20–30 s. | measured |
| F29 | **Wiggle test, engine at idle, sensor live** (08:35:49–08:37:25, 40 samples): the owner's helper moved the upstream connector and wire hard; signal 107–869 mV throughout, no rest at bias, no drop to 0. | measured |
| F30 | Thermostat: upper radiator hose warm at **56 °C** (5 min after the start). Idle warm-up 30 → 89 °C in 19 min; radiator fan not on by 89–90 °C. Dashboard gauge: 2 of 10 bars from 55 to 81 °C, 4 bars at 85 °C. | owner + measured |
| F31 | Service 19 after the cold start: P0130-13 status **0xAE** (failed this operation cycle, pending, confirmed, MIL); occurrence counter `84` **0x40 = 64** (60 on 2026-12-08 20:15); last disappear `85` **174 943 km**; first appear `87` 174 044 km (same). The full `1902FF` list (36 monitored DTCs) has **only P0130-13 failed**; P0325 (knock) and P0420 (catalyst) not failed, P0420 test not completed. The `80` reply was lost to a late frame; `190401300901` now returns no snapshot. | measured |

## 4. Discarded or weakened

| Item | Status | Why |
|---|---|---|
| E30 fuel change as the trigger | **discarded** | P0130 predates 2025 (owner) |
| Dead lambda sensor | weakened | Replaced, and it switches normally when warm. A cold-only fault is still open. |
| Large intake air leak at warm idle | weakened | MAP sensor agrees with the model at warm idle. Not tested cold. |
| Misfire | weakened | Counters at 0 on all four cylinders, at warm idle only |
| One injector far off the others | weakened | Injection time spread 2.3 % (ECU command, not flow) |
| SIM32 ECU | discarded | Label and sweep both say V42 |
| ECU reflashed after sale | discarded | `21F1`: 0 reprogrammings |
| `22EF0F` IAT disagreement | discarded | It is the freeze frame, not a live value |
| H3, truly lean when cold | **weakened (2026-12-08)** | The failure is "circuit open" with the signal at the bias voltage (F9, F10). A lean mixture drives the signal **low** (≈ 100 mV), not to 360–440 mV. A cold start at 36 °C gave STFT −2 to +6 % (F11). |
| H4, exhaust leak upstream of the sensor | **weakened (2026-12-08)** | Same reason: an air leak reads lean (low voltage), not bias. Sensor reached 0 mV on every fuel cut (F11). |
| Low battery / charging as a trigger | weakened | 13.4–14.2 V in all three P0130 snapshots (F10) |

## 5. Hypotheses to verify or discard

The order is not a ranking. Each row has the test that would confirm or discard it.

| ID | Hypothesis | For | Against | Test (cheapest first) |
|---|---|---|---|---|
| H1 | **Signal path fault:** connector, wiring, signal ground or ECU input of the upstream sensor. **Weakened by F29** (wiggle test clean). | Recurs after two sensor replacements; intermittent (60 occurrences, passes on other days); **failure type "circuit open" with the signal at the bias voltage** (F9, F10) | Signal fine through two road tests (F11) | ~~(a) failure type~~ done: circuit open. (b) **Wiggle the harness while logging `222449` at ~1 Hz at idle, cold and warm** (§6 step A2). (c) Measure signal ground, sensor connector to ECU ground. |
| H2 | **Sensor not hot enough to produce a signal:** heater circuit, heater supply, ageing element or the heater strategy. A cold zirconia element gives no voltage, which the ECU cannot tell from an open circuit. **Main lead (F28): the code sets on a cold start before the sensor lights off.** | Heater commanded 90–100 % in all three P0130 snapshots, yet the signal rested at bias (F10); two snapshots at idle with a cool engine (31 and 57 °C); strategy "cold sensor" for 7.7 min and never "hot" (F15) | No heater DTC (P0135, device 0x0135); sensor healthy at warm idle (F20) | (a) Cold-start log of `22244B`, `222506`, `222507`, `222449` at ~1 Hz: time from start to a live signal (§6 A1). (b) **Heater resistance (cold) and 12 V supply at the connector.** ~~(c) Routine 0A~~: refused by the ECU (F22). |
| H3 | **Truly lean when cold:** intake leak that closes when warm, low fuel pressure, cold-start system, injector delivery. **Weakened** (§4). | Freeze frame STFT +23 % at 33 °C, in closed loop | The failure signature is bias voltage, not lean (F10); STFT −2 to +6 % on a 36 °C start (F11) | Only if H1, H2 and H10 are cleared: smoke test cold, fuel pressure gauge. |
| H4 | **Exhaust leak upstream of the sensor.** **Weakened** (§4). | Classic cold-only false-lean pattern | Same as H3; 0 mV on all 19 fuel cuts | Look for soot at the manifold gasket and flex joint during any physical check. |
| H5 | **Wrong replacement sensor:** type, heater resistance or connector not matching the original | Fault survived two replacements | Switches normally when warm | The brand and part number are unknown to the owner. They are usually etched on the sensor's metal body near the hex, not on the harness, and the upstream one needs cleaning to read. Functional tests instead: (a) heater resistance cold at the sensor connector; the spec for the original part is unknown (find the Renault part number first); (b) 4 wires matching the car connector; (c) cold-start log: time for `222506` to leave "cold sensor" and the `22244B` PWM; (d) routine 0A. |
| H6 | **Engine phase / cylinder recognition errors** disturb sequential injection at start | 27 653 recognition failures against 379 successes; 649 crank-sync losses; 336 rephasings; 159 stalls | No baseline; **almost frozen since session 01** (F26: +2 failures, 0 sync losses, 0 rephasings in about 16 km). **Weakened.** | ~~Re-read and compute the rate~~ done (F26). Compare with another V42 car only if P0130 is still unexplained. |
| H7 | **Alcohol learning wrong:** the ECU believes about 12–21 % ethanol against 27–32 % real | Estimate looks low | Scaling unverified; fault predates E30; warm trims fine | Read `222881`, `22287B`, `222872` before and after a refuel |
| H8 | **Knock sensor fault** (separate fault; a link to P0130 is not expected). **Strong.** | Owner report; counters `FFFF` on all four; advance about 1° at idle; **ECU flag "Breakdown of knock sensor" = 1** (F19); **noise falls from about 85 to about 48 when rpm rises to 2400** (F21) | No P0325 in mode 03 or service 19 | ~~(a) service-23 flag~~ done: set. ~~(b) service 19~~ done: no P0325. (c) Taps on the block at idle (noise must react) and 3500 rpm; part done (F21). (d) Connector, torque 20 Nm (SIM32 manual p.58; same block assumed), sensor resistance. |
| H9 | **ECU fault** (input stage) | — | Every other signal decodes plausibly | Only after H1–H5 are discarded: measure the sensor voltage at the ECU pin and compare with `222449` |
| H10 | **Overcooled engine (thermostat stuck open, F12) lets the sensor cool below its working temperature**, mostly at idle, so the signal falls to bias and the ECU flags "circuit open". It would act through H2, and explain why the fault comes and goes with weather and driving. | Engine never above ~82 °C, cools on the road; two of three snapshots at idle with a cool engine; heater at its limit (F15) | A healthy heater should keep the sensor live even with a cool exhaust; snapshot 3 was at 73 °C and 1810 rpm | (a) Replace the thermostat; repeat the road test: 85–95 °C expected. (b) Then watch the ECU's own record: occurrence counter (`190601301384`, now 60) and readiness (O2 / catalyst should complete). |

Side observations to explain, not yet linked to P0130:
- Radiator fan ran at about 63 °C. "A/C request detection" (`222229`) still reads **activated** with
  the A/C off (2026-12-08 evening), while "A/C request" (`222092`) and the fan request from the A/C
  (`22204A`) read no. So the A/C does not explain a fan at 63 °C. With the thermostat open, any
  extra fan running cools the engine further (F12).
- Oil temperature 100 °C with coolant at 65 °C. Probably a model.
- Road test 1 ended with a brief stall or restart (rpm 229 at 13.0 min).

## 6. Next steps

### 6.1 Status of the earlier plan (2026-12-08 evening)

| # | Step | Status | Result |
|---|---|---|---|
| 1 | Service 19 for P0130 | **done** | F9, F10. `1902AF` gives NO DATA; `1902FF` works. `1904013013FF` gives NO DATA; the snapshots come from `190401300901`. Extended records `81`, `82` are refused (`7F 19 12`); `80`, `84`–`87` answer. Only P0130 is listed, so **no P0325 history** (H8). |
| 2 | Service 23, the 3 approved addresses | **done** | In `10C0` (F18, F19): knock sensor flagged broken. |
| 3 | Knock test | **partly** | Idle and 2400 rpm done (F21); taps and 3500 rpm left → D1 |
| 3b | Output tests (pump, fans, canister, throttle) | **done: refused** | `7F 30 22` with ignition on (F23) → W1 |
| 3c | Phase counters | **done** | F26: not growing |
| 4 | Alcohol DIDs around a refuel | pending | → E1 |
| 5 | Cold-start log | **partly**: road test 1 started at 36 °C | F11, F15. Not an overnight cold soak; sampled every 4.6 s. → A1 |
| 5b | A/C cycle log | **done** | §7: low refrigerant charge |
| 6 | Owner info | pending | → O1 |
| 7 | Physical checks | pending | → A2, A3, B2, C1 |
| 8 | Routine 0A (heater test) | **done: refused** | `7F 31 22` engine off and at idle (F22) |
| 9 | CAN scan for other modules | **done** | F25: engine ECU only |

### 6.2 Plan to close everything open

Commands run from `tools/` with `..\.venv\Scripts\python.exe`. Do not run two of them at once:
only one program can hold the adapter.

**A. P0130 (H1, H2, H10).** Do A0, A1 and A2 on the same morning, before the car has run since the
night (cold soak).

| # | Step | How | Answers |
|---|---|---|---|
| A0 | **Done (F28): coolant = intake air = 30 °C.** Cold-soak sensor check, ignition ON, engine OFF | `elm_probe.py send ATZ ATE0 ATL0 ATS0 ATH1 ATSP6 ATCAF1 ATSH7E0 ATCRA7E8 ATRV 0105 010F 0131` | Coolant (0105) and intake air (010F) should agree with each other and with the outside air within a few °C. Coolant far lower → **coolant sensor fault** instead of the thermostat (F12). Also resting battery and the distance since clear. |
| A1 | **Done (F28).** Cold start, fast log from the first second, then 20 min of idle, parked | Start the logger before cranking: `live_logger.py --label cold_idle --minutes 25 --dtc-every 120 --pids 0103 0105 010F 010C 0106 0107 --dids 222449 22244B 222506 222507 22204A` (about 2–3 s per cycle) | **Time from start to a live O2 signal** and to "hot" heater strategy (H2); whether idle alone reaches 85–95 °C and when the radiator fan starts (F12; fan at 63 °C?); trims cold (H3) |
| A2 | **Done (F29): clean.** Wiggle test, cold, in the first minutes of A1 while the exhaust is still cool | Engine idling, parking brake on. A helper moves the **upstream sensor connector and its wire** slowly, section by section, while saying where; the log runs as in A1 | Signal dropping to **≈ 360–440 mV** (bias) or to 0 while moving one spot → **H1 found**. Note the clock time of each spot. |
| A3 | Heater resistance (cold) and 12 V heater supply at the sensor connector; signal ground continuity to the ECU | Multimeter, engine off, connector unplugged; supply with ignition ON | H2 (heater open / high resistance, no supply), H1 (ground). The spec needs the sensor's part number (O1). |
| A4 | ~~Routine 0A~~ | Refused by the ECU (F22); A3 measures the heater instead | — |
| A5 | **After the thermostat is replaced:** repeat a road test, then read `1902FF`, `190601301384` (occurrence counter, 60 now) and PID 01 readiness | as road test 2; elm_probe as in step 1 | H10: coolant should hold 85–95 °C; O2/catalyst monitors should complete; the counter should stop growing |

**B. Cooling (F12).**

| # | Step | How | Answers |
|---|---|---|---|
| B1 | **Done: thermostat** (F28, F30). Coolant sensor vs thermostat | A0 | Which part to replace |
| B2 | **Done: warm at 56 °C** (F30). Upper radiator hose by hand during A1 | Warm within the first minutes → coolant already flowing through the radiator → thermostat open | Confirms F12 without the ECU |
| B3 | **Done** (F30). Dashboard gauge vs `0105` | Note the gauge during A1 | Cluster and ECU agree? |

**C. A/C (§7).** C1: workshop with a manifold gauge set (low **and** high side) and a leak
search (UV dye or nitrogen). No ECU step left.

**D. Knock sensor (H8).**

| # | Step | How | Answers |
|---|---|---|---|
| D1 | Knock noise vs rpm and taps | Warm, neutral, parking brake: `live_logger.py --label knock --minutes 4 --pids 010C --dids 22284D 222847 222848 222849 22284A`; hold idle, 2500 and 3500 rpm for 30 s each, then light taps on the block near the sensor at idle | The noise must rise with rpm and react to taps; flat → sensor or wiring dead |
| D2 | ~~Service 23 flag~~ | **done**: flag set (F19) | H8 |

**E. Alcohol learning (H7).** E1: `live_logger.py --label alcohol --minutes 1 --pids 0105 --dids 222881 22287B 222872` just before and about 10 km after a refuel.

**F. Phase recognition counters (H6).** ~~F1~~ **done (F26): not growing.** It was: re-read `222162`, `222234`, `222235`, `222239`,
`22223B` now (after about 17 km since session 01) and compare with the session-01 sweep to get a
rate per km. Ignition ON is enough:
`elm_probe.py send ATZ ATE0 ATL0 ATS0 ATH1 ATSP6 ATCAF1 ATSH7E0 ATCRA7E8 222162 222234 222235 222239 22223B`.

**G. Catalyst (F16).** G1: steady 80 km/h for 3 min with a fast list of both O2 sensors:
`live_logger.py --label cata --minutes 5 --dtc-every 0 --pids 0103 010D --dids 222449 22244A` (about 1 s per
cycle). Downstream nearly flat → catalyst fine; downstream following upstream → worn catalyst.
**Done (F27): steady cruise shows a working catalyst.** The parked result (F20) is withdrawn.

**O. Owner information.** O1: dates and brand/part number of the two sensor replacements (etched on
the sensor body near the hex), thermostat and cooling history, exhaust work, A/C history (last
recharge, any leak repair).

**W. Workshop tool (F23).** W1: the tests the ECU refuses to this tool, with a Renault tool
(CLIP or equivalent): upstream heater test (routine 0A), catalyst test (routine 08), radiator fans 1
and 2, fuel pump, canister, throttle. Also the K-line modules (UCH, ABS, airbag, cluster).
Not needed to close P0130; useful for the fans (F12) and as a second view of the catalyst.

### 6.3 What is left, in order

| When | Steps | Needs |
|---|---|---|
| ~~Next morning, cold soak~~ | **Done 2026-12-09** (F28–F31) | — |
| **Next, engine cold** | A3: heater resistance and 12 V supply at the upstream connector; O1: part number etched on the sensor | Multimeter |
| Engine warm, laptop charged | Radiator fan: idle until it starts, log `0105` and `22204A` | — |
| Any warm idle | D1 rest: light taps on the block near the knock sensor, and 3500 rpm | Warm engine, a helper |
| Next refuel | E1 before and about 10 km after | — |
| With a multimeter | A3: heater resistance cold, 12 V heater supply, signal ground; knock sensor resistance and connector (H8 d) | Multimeter, engine off |
| Owner | O1: sensor brand/part number and dates, thermostat, exhaust and A/C history | — |
| Workshop | Thermostat (then A5), A/C leak search and recharge (C1), knock sensor (H8), W1 | Parts / workshop |

Rules for every step:
- **Never** clear DTCs or reset adaptations. They are the evidence.
- Writes (`2E`, `3B`), security access (`27`), resets (`11`) and programming are never sent.

## 7. A/C fault (separate from P0130)

**Symptom (owner, 2026-12-08):**
- The A/C does not cool.
- It hisses **constantly** while on. Before, it hissed only briefly when switched on.

**Hiss location (owner):** the dashboard, which is the expansion valve / evaporator area.
- A constant hiss there usually means refrigerant reaching the valve as a liquid–vapour mix
  instead of solid liquid. That favours **AC1** (low charge) or **AC4** (valve).
- A steady flow noise also suggests the compressor runs, which weakens **AC2**.
- **AC6** does not explain a new hiss.
- This is an indication, not a measurement.

**What the engine ECU sees:**
- The refrigerant pressure sensor, the A/C request and the compressor relay.
- It does **not** see outlet air temperature, the compressor clutch itself, or the expansion
  valve.

**Data so far** (warm idle, A/C off, `snapshots/20261208_121813_idle63C_v42.json`):

| DID | Value | Note |
|---|---|---|
| `22222A` relative A/C pressure | 4.8 bar | Static pressure. Roughly the R134a saturation pressure near 20 °C. That value is from memory: check against an R134a table, and check the refrigerant on the under-hood label. |
| `22200D` pressure sensor voltage | 0.81 V | In range |
| `222093` pressure test | "test conditions satisfied and correct cooling gas load" | **Weak evidence.** Static pressure stays at saturation while any liquid remains, so it only rules out a nearly empty system, not a low charge. |
| `222092` / `22201E` | A/C request no / state deactivated | A/C was off |
| `222229` A/C request detection | **activated** | Contradicts the line above. It may explain the radiator fan running at about 63 °C. |
| `222094` / `222095` | no compressor inhibitions | |
| `222042` / `222043` | no climate control unit / with pressure sensor | configuration |

**Hypotheses** (unranked):

| ID | Hypothesis | Pattern to look for in the log and on the car |
|---|---|---|
| AC1 | **Low refrigerant charge** (leak). Constant hiss = gas/liquid mix through the expansion valve. | Compressor engaged, but high-side pressure rises little |
| AC2 | **Compressor not engaging:** request, relay, clutch or clutch air gap | Request "yes" but pressure stays at the static value; clutch hub not turning |
| AC3 | **Compressor worn internally** | Clutch engaged, pressure rises only a little, hiss present |
| AC4 | **Expansion valve stuck or blocked**, or moisture freezing in it | Pressure behaviour abnormal or unstable; cooling comes and goes |
| AC5 | **Condenser airflow:** fan not running with the A/C, or a dirty condenser | High-side pressure keeps climbing; fan request from A/C absent; possible high-pressure cut |
| AC6 | **Cabin side:** blend door or blower; the refrigerant circuit is fine | Normal pressure rise, compressor and fan fine, but the outlet air is not cold |

Expected running pressures depend on ambient temperature and engine speed. Typical R134a
high-side values at idle are often quoted around 10–18 bar gauge for 25–30 °C ambient. This is
not verified for this car: use the Renault service data or the gauge-set chart.

**Test (read-only, about 6 min)**

Conditions: warm engine at idle, neutral, parking brake on. Windows open, blower on maximum,
temperature knob fully cold, fresh air. Write down the ambient temperature.

```
python live_logger.py --port COM6 --label ac_cycle --minutes 6 --pids 0105 010C --dids 22222A 22200D 222092 22201E 222229 222094 222095 222098 22204A
```

1. A/C **off** for 1 min.
2. A/C **on** for 3 min. Meanwhile, by eye and ear:
   - does the compressor clutch hub (front plate of the pulley) **turn**?
   - does the radiator fan run?
   - where does the hiss come from: dashboard (evaporator/expansion valve) or engine bay?
   - outlet air temperature, with a thermometer in the centre vent if available.
3. A/C **off** for 1 min.
4. Speak the times (on/off) so they can be matched to the log.

Read the result:

| If | Then |
|---|---|
| `222092` never turns "yes" | The request does not reach the ECU (button, wiring, pressure inhibition) |
| Request "yes" and idle raised (`222098`), but `22222A` stays near the static value | AC2: the compressor is not running |
| Pressure rises, but less than expected | AC1 or AC3: needs a gauge set (low and high side) |
| Pressure keeps climbing and no fan request from A/C in `22204A` | AC5 |
| Pressure plausible, compressor and fan OK, air not cold | AC4 or AC6 |

**Result (2026-12-08 20:21, warm idle, `live_20261208_202110_ac_cycle.csv`):**

| Phase | `22222A` pressure | Other |
|---|---|---|
| A/C off, 1.5 min | 4.7 bar, steady | Request no; "engine compressor inhibitions" yes for the first 9 s after the restart, then no |
| A/C on (20:22:35), 2 min | **7.1 bar at once, then flat at 7.0** | Request yes, state activated, **fan 1 requested by the A/C**; idle speed unchanged (~800 rpm), idle-up request 0 rpm |
| A/C off (20:24:41) | 5.4 → 5.0 bar | back towards static |

Owner, during the test: the **compressor clutch hub turns**; the air comes out **warm**; the hiss
comes from the **dashboard**.

Reading:
- **AC2 discarded:** the clutch engages, and the request, relay command and ECU side work.
- **AC5 weakened:** the A/C requests the fan, and the pressure does not climb.
- **AC1, low charge (leak), most likely.** The high side reaches only 7 bar, where a full charge
  climbs gradually towards roughly 10–18 bar at idle. The engine load does not change when the
  compressor engages. The hiss at the expansion valve and the warm air fit.
- AC3 (worn compressor) and AC4 (valve) cannot be told apart from AC1 with the high side alone.
  The gauge set (C1) separates them.
- With the radiator fan on, the coolant fell from 75 to 68 °C at idle: one more sign of F12.

**Next, outside the ECU:**
- A manifold gauge set reading low **and** high side. The ECU sees only one side.
- Leak search with UV dye or soapy water on the joints, and on the condenser and compressor
  seals.
- Do not top up with a DIY can before measuring. Overcharge also stops the A/C from cooling,
  and it hides the leak.

Also check in service 19: DTCs for the A/C pressure sensor (device `0x0530`) and the compressor
relay (`0x0645`).

**Actuator:** the compressor relay (`30 27 00` start / `30 27 11` stop) needs the owner's OK. It is
useful only if the button request does not reach the ECU.

## 8. Evidence files

- **VIN-masked copies are committed** in [`car_data/2026-12/`](../car_data/README.md). The
  README there lists them.
- The originals stay in the git-ignored `logs/`, because they contain the VIN.
- The ranking file is `fit_20261208_all3_v2.txt` (fixed scorer, all three snapshots).

## 9. Continuing on another PC

1. `git clone https://github.com/aurogabriel/pyReanultODBII-ELM327` (everything is on `main`).
2. **Copy by hand** (not in git):
   - the DDT database `ecu 6897 ECU.zip` (third-party: never commit it);
   - the ddt4all folder (`ddt4all-master`).
   Only `ddt_fit.py` needs these two. Logging and sweeps work without them.
3. Pair the adapter ("OBDII", PIN 1234): `python tools/bt_pair.py scan`, then
   `pair OBDII 1234`. This needs the winrt packages, so run it after step 4, or let step 4 find
   the port.
4. Run the one-time setup with any Python 3.10+:
   ```
   python tools/setup_pc.py --db "<path>/ecu 6897 ECU.zip" --ddt4all "<path>/ddt4all-master" --port COM6
   ```
   Use `--find-port` instead of `--port` to probe for the ELM327; the adapter must be powered.
   The setup:
   - creates `.venv/` and installs `tools/requirements.txt`;
   - finds ddt4all's `src` by itself;
   - checks that the database decodes the committed sweep (coolant 64.7 °C);
   - writes the git-ignored `local_config.json` and runs the tests.

   **No code is edited.** Every tool then reads its `--db`, `--ddt4all` and `--port` defaults
   from `local_config.json`.
5. From then on use `.venv\Scripts\python.exe`, e.g. `cd tools` and then
   `..\.venv\Scripts\python.exe elm_probe.py send ATZ 0100`.
6. New raw logs land in `logs/`. Copy them to `car_data/` with `tools/sanitize_car_data.py`
   before committing.
7. Read this document first, then [data_dictionary.md](data_dictionary.md). §6 lists the
   next steps.
