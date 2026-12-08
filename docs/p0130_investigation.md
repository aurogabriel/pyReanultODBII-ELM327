# P0130 investigation: timeline, findings, hypotheses

**Car:** Renault Logan 2012 (MY2013), 1.0 16V D4D Hi-Flex, 174 882 km (ECU odometer, 2026-12-08).
**Fault:** P0130, "O2 Sensor - Upstream" (V42 DTC device 0x0130). It keeps coming back after
both lambda sensors were replaced.
**Owner's working view:** the lambda fault is a symptom, not the cause. The data so far neither
confirms nor rules this out (see §5).

Last updated: 2026-12-08. Detail for every value is in [data_dictionary.md](data_dictionary.md).

## 1. Where we want to get

1. **Root cause of P0130**, backed by measurements and not by elimination alone.
2. **A fix that holds:** no P0130 (stored or pending) over at least 10 cold starts and 1000 km
   after the repair. The ECU's own counters show it: distance since clear (F431) and occurrence
   counter (service 19 06).
3. **Knock sensor status** settled: working, or broken and replaced. This is a separate fault.
3b. **A/C cooling again**, with the cause found (§7). This is a separate fault.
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
| about 855 km before 2026-12-08 | DTCs last cleared | F431 |
| 42 km after that clear | P0130 freeze frame stored | EF31 |
| at that time | MIL on for 150 km in total since the clear; 31 warm-ups since the clear | F421, F430 |
| 2026-12-07 | First session: ECU on CAN 7E8; generic OBD; P0130 stored + pending, MIL on; mode-02 freeze frame read | `logs/elm_20261207_*` |
| 2026-12-08 | Session 01, listed below | `logs/*20261208*` |

Session 01 found:
- ECU identified as Valeo **V42** (label + DID sweep).
- About 400 manufacturer DIDs read.
- Warm-up logged from 39 to 64 °C.
- K-line test inconclusive; pin 15 open.
- `22EFxx` found to be the stored freeze frame.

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

## 5. Hypotheses to verify or discard

The order is not a ranking. Each row has the test that would confirm or discard it.

| ID | Hypothesis | For | Against | Test (cheapest first) |
|---|---|---|---|---|
| H1 | **Signal path fault:** connector, wiring, signal ground or ECU input of the upstream sensor | Recurs after two sensor replacements; intermittent | Signal looks fine when warm | (a) Service 19 failure type for P0130 (circuit vs plausibility). (b) Wiggle the harness while logging `222449` at idle. (c) Measure signal ground, sensor connector to ECU ground. |
| H2 | **Upstream heater circuit or strategy:** the sensor stays too cold for too long | Heater at 92 % PWM, strategy still "cold sensor" 5 min after a warm start; the fault is at 33 °C | No heater DTC (P0135, device 0x0135) | (a) Cold-start log of `22244B`, `222506`, `222507` and how long to "hot". (b) Heater resistance and 12 V supply at the connector. (c) Routine 0A (upstream heater test), with the owner's OK. |
| H3 | **Truly lean when cold:** intake leak that closes when warm, low fuel pressure, cold-start system, injector delivery | Freeze frame STFT +23 % at 33 °C, in closed loop | Warm idle MAP sensor ≈ model; warm trims ±4 % | (a) Cold-start log: STFT, MAP sensor vs model (`2224E1` / `2224D7`), injection times. (b) Smoke test of the intake, cold. (c) Fuel pressure gauge. (d) Cold-start tank pump/valve outputs 49/50 (owner's OK). |
| H4 | **Exhaust leak upstream of the sensor:** outside air makes the sensor read lean, worst cold before the metal expands | Classic cold-only false-lean pattern | None yet | (a) Cold engine: listen and look for soot at the manifold gasket and flex joint. (b) Cold-start log: lean reading that fades as the engine warms. |
| H5 | **Wrong replacement sensor:** type, heater resistance or connector not matching the original | Fault survived two replacements | Switches normally when warm | The brand and part number are unknown to the owner. They are usually etched on the sensor's metal body near the hex, not on the harness, and the upstream one needs cleaning to read. Functional tests instead: (a) heater resistance cold at the sensor connector; the spec for the original part is unknown (find the Renault part number first); (b) 4 wires matching the car connector; (c) cold-start log: time for `222506` to leave "cold sensor" and the `22244B` PWM; (d) routine 0A. |
| H6 | **Engine phase / cylinder recognition errors** disturb sequential injection at start | 27 653 recognition failures against 379 successes; 649 crank-sync losses; 336 rephasings; 159 stalls | No baseline: these may be normal for this strategy | Re-read `222162`, `222234`, `222235`, `222239`, `22223B` after a few drives and compute the rate. Compare with another V42 car if one is available. |
| H7 | **Alcohol learning wrong:** the ECU believes about 12–21 % ethanol against 27–32 % real | Estimate looks low | Scaling unverified; fault predates E30; warm trims fine | Read `222881`, `22287B`, `222872` before and after a refuel |
| H8 | **Knock sensor fault** (separate fault; a link to P0130 is not expected) | Owner report; counters `FFFF` on all four; advance about 1° at idle | No P0325 in mode 03 | (a) Service 23 flag "Breakdown of knock sensor" (approved, engine off). (b) Service 19 for P0325 history. (c) Log `22284D` at idle / 2500 / 3500 rpm and with light taps on the block: the noise must rise. (d) Connector, torque 20 Nm (SIM32 manual p.58; same block assumed), sensor resistance. |
| H9 | **ECU fault** (input stage) | — | Every other signal decodes plausibly | Only after H1–H5 are discarded: measure the sensor voltage at the ECU pin and compare with `222449` |

Side observations to explain, not yet linked to P0130:
- Radiator fan ran at about 63 °C. "A/C request detection: activated" while the A/C is off.
- Oil temperature 100 °C with coolant at 65 °C. Probably a model.

## 6. Next steps

| # | Step | Engine state | Time | Answers |
|---|---|---|---|---|
| 1 | Service 19: `1902AF`, then `1906 <DTC> FF`, `1904 <DTC> FF`, `190401300901` (LBUP), `190404200901` (catalyst) | ignition ON, engine OFF | 1 min | Failure type of P0130 (H1 vs H2/H3/H4), occurrence count, first-appearance km, P0325 history (H8) |
| 2 | Service 23: the 3 approved addresses | ignition ON, engine OFF | 1 min | H8 |
| 3 | Knock test: log `22284D` at idle / 2500 / 3500 rpm, plus taps | warm, neutral, parking brake | 5 min | H8 |
| 4 | Alcohol DIDs before and after a refuel | any | 2 × 1 min | H7, and the scaling |
| 5 | **Cold-start log** (overnight cold), default `live_logger.py` list | cold → fan on | 20 min | H2, H3, H4 |
| 5b | A/C cycle log, §7 | warm idle | 6 min | AC1–AC6; the fan at 63 °C |
| 6 | Owner info: dates of sensor replacement, exhaust work history | — | — | H5, timeline |
| 7 | Physical checks chosen from 1–6: wiggle test, heater resistance, smoke test, fuel pressure, exhaust leak | as needed | — | H1–H5 |
| 8 | Routine 0A (heater test) or other outputs, each with the owner's OK per command | engine OFF / idle | — | H2, H3 |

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

1. `git clone https://github.com/aurogabriel/pyReanultODBII-ELM327` and
   `git checkout feature/real-car-data`.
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
