# Data dictionary: Logan 2012 (MY2013) 1.0 16V D4D Hi-Flex

Everything here was measured on the car or is marked otherwise. Status values:

- **verified**: measured on the car and cross-checked against an independent reference.
- **measured**: seen on the car, meaning not yet cross-checked.
- **candidate**: comes from a definition or document, not yet confirmed on the car.
- **unknown**: not known.

Car logs live in `logs/`, which is git-ignored because they contain the VIN.

## 1. Modules

| Module | Bus / address | Status | Evidence |
|---|---|---|---|
| Engine ECU | CAN 500k 11-bit, 7E0 → 7E8 (Renault 7A) | measured | `elm_20261207_185115.log`; on 2026-12-08 the only CAN node answering `0100` with the receive filter open (`elm_20261208_123153.log`) |
| UCH (body) | K-line, KWP addr 26 (expected) | unknown | 2026-12-08: fast init to 26 gives `BUS INIT: ...ERROR`, as do the controls 2C/01 (`elm_20261208_123131.log`), so it is inconclusive. Not on CAN 745/765 (`NO DATA`). |
| Dash | K-line addr 51 or CAN 743/763 (expected) | unknown | 2026-12-08: fast init to 51 fails; CAN 743/763 `NO DATA` |
| Airbag, ABS | none fitted | measured by the owner | negative controls for K-line tests |
| L line (OBD pin 15) | — | measured 2026-12-08 | pin 15 to pin 5 with the ignition OFF: multimeter shows overload (open). **Not tied to ground**, unlike the Sandero 2010 manual p.165. Meter range not yet confirmed. |

## 2. Engine ECU identity

`2180` reply (26 bytes, "RenaultR2" layout), parsed the way ddt4all's `ecu_scanner.check_ecu`
parses it:

| Bytes | Raw | Meaning (V42 / Sim32 definitions agree) | Status |
|---|---|---|---|
| 2–6 | `3164R` | Renault ECU number (part 237103164R) | measured |
| 7 | `06` | diagnostic version 6 | measured |
| 8–10 | `GL4` | supplier code | measured |
| 11–15 | `1543R` | hardware number (part 237101543R) | measured |
| 16–17 | `002A` | soft (program) number | measured |
| 18–19 | `4700` | software version | measured |
| 20–23 | `6080 01 01` | calibration numbers | measured |

### ECU label (photographed 2026-12-08)

| Label text | Matches |
|---|---|
| `V42` | DDT family V42_2A (sweep result below) |
| `GL4` logo | supplier code in `2180` |
| `23710 1543R` | hardware number in `2180` |
| `2203 323159` | traceability `21 84` (`GL4FF22033231 59`) |
| `23710 1976R` | ECU number in `21F0` / `21FC` |
| `V29014250A` | probably the Valeo part number; not seen in any reply. `21F1` reads `VALEO`. |

**Verified:** the engine ECU is a Valeo **V42**. Both the label and the DID sweep say so.

The label number 1976R appears in `21F0`, while `2180` reports **3164R**. This is probably **not**
an after-sales reflash. `21F1` decodes, per V42, as NumberOfReprogrammings = 0, site `VALEO`,
date `12 07 23`. `21FF` carries `PLANTECOS` and `12 09 05`.

Most likely reading:
1. Valeo programmed 1976R on 2012-07-23.
2. The Renault plant programmed the vehicle software and calibration (3164R / 8201060715) at
   end of line on 2012-09-05.

This is an inference from the decoded field names, not from a Renault document.

### Which definition (as of 2026-12-08)

Leading candidate: **V42_2A_56_V05** (DDT4all database). It is not proven yet, because no
live value has been checked against OBD.

- **For V42:**
  - Supplier `GL4` and soft `002A` are exactly the V42_2A autoidents. Only the version
    differs: ours is 4700, the definitions have 0042/0044/0050/0080. That is ddt4all's
    "approximate" match.
  - `2180` is 26 bytes and `22F190` is 22 bytes, exactly V42's minbytes.
  - Hardware 237101543R is sold in Brazil as the engine ECU of Logan/Sandero 2011–14 and
    Duster 1.6. One listing calls it "V42". These are marketplace listings, not a Renault
    source.
- **Against Sim32:** every Sim32/Sim321 definition in the database uses supplier code `001`,
  not `GL4`. "SIM32" came only from secondary documents (a Scribd list, the Clio SETE manual).
- **Open:**
  - Our ECU answers `2182` (62 bytes), which V42 does not define.
  - It refuses `22F187`, `22F188`, `22F18C`, `22F191`, `22F194`, `22F195` with NRC 0x12,
    while V42 defines `22F187`.
- **Car session 01 (2026-12-08), idle at about 65 °C coolant:**
  - The ECU answers **398 of the 450** V42_2A_56 reads (394 with the exact length)
    (`snapshots/20261208_121813_idle63C_v42.json`).
  - It answers **0 of 1383** reads defined only by the rivals V50.1_2B_C1, EMS3155_0700_350,
    V42_2C_39 and V42_2C_20. All got NRC 0x12 and the link stayed up
    (`snapshots/20261208_122529_idle_disc.json`).
  - Checked against OBD: `222001` coolant 64.7/65 °C, `222002` rpm 803/790, `222003` speed 0/0,
    `22240B` MAP 36.5/37 kPa, `22F40F` IAT 38/38 °C. **Caveat:** these five DIDs are common to
    dozens of Renault ECU definitions, so they confirm the decoding, not the family.
  - **Resolved, not a BAD:** `22EF0F` (32 °C against 38 °C live) belongs to the **freeze
    frame**: the `22EFxx` block is the stored DTC's freeze frame (see §4). `22F40F`, the live
    value, reads 38 °C and matches OBD.
  - `21F1` contains the ASCII text `VALEO`. `21FF` contains `PLANTECOS_`. `2184` (traceability)
    is `GL4FF22033231 59` in ASCII.
  - **Verdict:** the definition is **V42_2A_56_V05**, with no BAD.
  - `ddt_fit.py fit` over all three snapshots ranks it first: coverage 0.873, 398 of 450 reads
    answered, 394 of exact length.
  - Next are V42_2A_80 (0.801; it defines 41 reads the ECU refuses), then V40 and EMS3110
    (≤ 0.76).
  - The first ranking had put V50 and EMS first. It was misleading for three reasons:
    - it weighted value checks on DIDs common to many definitions;
    - it compared freeze-frame fields with live PIDs;
    - it was fed only one sweep.

  Fixed 2026-12-08, with regression tests.

## 3. Service 21 (ReadDataByLocalIdentifier)

| LID | Length | Content | Status |
|---|---|---|---|
| 80 | 26 B | identification (§2) | measured |
| 81 | 21 B | VIN (17 ASCII) + CRC `22 DB` | measured |
| 82 | 62 B | Sim32 calls it "trame réseau MUX" (module absent flags) | measured, meaning candidate |
| 83 | NRC 0x12 | — | measured |
| 84 | 20 B | ASCII `GL4FF22033231 59` + spaces (traceability) | measured 2026-12-08 |
| F0, FC | 24 B | same layout as 80, with `1976R` instead of `3164R` and zeroed calibration bytes | measured 2026-12-08 |
| F1, FD | 24 B | `00000VALEO` + zeros + `12 07 23 12 42 5C BB 80` | measured 2026-12-08 |
| FE | 24 B | like 80, byte 21 `02` instead of `01` | measured 2026-12-08 |
| FF | 24 B | `60715PLANTECOS_` + `01 12 09 05 01 53 5C 6C 12` | measured 2026-12-08 |
| all others 00–FF | NRC | — | measured 2026-12-08 (`snapshots/20261208_122002_idle_21.json`) |

## 4. Service 22 (ReadDataByIdentifier)

| DID | Length | Content | Status |
|---|---|---|---|
| F190 | 22 B | CRC `DB 22` + VIN byte-reversed | measured |
| F187 F188 F18C F191 F194 F195 | NRC 0x12 | — | measured |
| F4xx | as OBD | **live** mirror of mode-01 PID xx: F40F 38 °C = PID 0F, F400 = `BE3EB811` = PID 00 | measured 2026-12-08 |
| EFxx | as OBD | **freeze frame** of the stored DTC, as OBD PID xx. On 2026-12-08: EF02 `0130` = P0130; EF03 `0200` = fuel system **closed loop**; EF04 38 % load; EF05 33 °C; EF06 STFT +23.4 %; EF07 LTFT −11.7 %; EF0B 40 kPa; EF0C 1007 rpm; EF0D 0 km/h; EF0F IAT 32 °C. EF05–EF0C match the mode-02 freeze frame read on 2026-12-07. | verified |
| V42 live DIDs | — | e.g. 2002 rpm, 2001 coolant, 240D IAT, 240B MAP, 2449/244A O2 up/down mV, 2804 injection period, 2854–2857 injection time cyl 1–4 | candidate |

## 5. Generic OBD (SAE J1979)

| Item | Value | Status |
|---|---|---|
| Supported PIDs 01–20 | `BE3EB811` | measured |
| OBD standard (PID 1C) | 0x1D = OBDBr-2 | measured |
| DTCs | P0130 stored and pending, MIL on | measured 2026-12-07 |
| Freeze frame | coolant 33 °C, ~1007 rpm, STFT +23.4 %, LTFT −11.7 %, MAP 40 kPa | measured |
| Mode 06 | MIDs 01, 21, A1 only | measured |
| PID 0E (timing advance) | The J1979 formula gives −32.5° at idle, which is implausible. The ECU uses Renault's `(x − 63)/2.666` (V42 F40E / 2807), giving about +1.5° at idle. | measured; the non-standard encoding is explained by V42 |

## 5b. Anomaly candidates (2026-12-08, not diagnoses)

These come from the V42 decode of `snapshots/20261208_121813_idle63C_v42.json`, and only about
six of its fields are cross-checked against OBD. "Baseline" means a known-good value from
another car or the same car later. None of these has one yet.

| # | Observation | Source | Why it may matter / what would test it |
|---|---|---|---|
| 1 | DTCs cleared 855 km ago (F431); P0130 freeze frame stored at 42 km after the clear (EF31); MIL-on distance 150 km (F421); 31 warm-ups (F430) | standard OBD mirrors | The fault comes back quickly and intermittently. |
| 2 | At the freeze frame: closed loop, STFT **+23.4 %**, LTFT −11.7 %, 33 °C, 1007 rpm, load 38 % | EF block | The ECU was adding fuel because the upstream signal read lean. It was either truly lean or wrongly reported lean. The service-19 failure type decides which. |
| 3 | Alcohol estimate: 2881 "alcohol rate" 20.6 %, 287B "final alcohol adaptive" 12.4 %, 2872 "exotic fuel" factor 0.314 | V42 decode, scaling unverified | If the true ethanol fraction is higher than the ECU believes, it under-fuels, mostly when cold. The owner uses regular gasoline: E27 until 2025-07-31, **E30 from 2025-08-01** (CNPE), with a temporary E32 reported for 2026 (start date not confirmed). **The owner says P0130 first
appeared well before 2025, so the E30 change is not the trigger.** The open question is only
whether the alcohol learning itself is wrong. Tests: (a) service-19 "first appearance mileage" of P0130 against the date of the E30 change; (b) read 2881 / 287B / 2872 before and after a refuel, which also checks the unverified scaling; (c) a cold-start log. |
| 4 | Cylinder recognition: failure counter 2234 = **27653** against 379 recognitions (2235); 10172 no-decision (2239); 649 crankshaft-sync losses (2162); 336 rephasings (223B); 159 stalls (2231) | V42 decode | Wrong phase timing of sequential injection would change the mixture at start. Test: re-read after a few drives to get the rate; compare with another V42 car. |
| 5 | Upstream O2 heater at 92.5 % PWM, strategy "cold sensor / start strategy applied" 5 min after a warm start | 244B, 2506, 2507 | How long the heater strategy takes to finish on a cold start. Routine 0A tests the heater. |
| 6 | Radiator fan ran at about 63 °C. At sweep time all fan requests were "no"; 2229 "A/C request detection: activated" while 201E says A/C off; A/C pressure 4.8 bar | owner + V42 | Unexplained. Log 204A during a run. |
| 6b | **Knock sensor (owner reports it does not work and was disconnected for a while).** Knock counters 2847–284A = `FFFF` on all four cylinders, which looks like an invalid or saturated value. Mean knock noise 284D = 95. Ignition advance 2807 ≈ 1.1° at idle. No P0325 in mode 03. V42 has a "Breakdown of knock sensor" flag, but only via service 23 (`23 FFFF61EC 0001`), which the allowlist does not permit. | V42 decode | No known direct mechanism links it to P0130, so it is treated as a separate fault. Test: log 284D at idle / 2500 / 3500 rpm plus a light tap on the block. The noise must rise with rpm and react to taps. Also: service 19 for P0325 history. |
| 7 | Oil temperature 100 °C while coolant is 65 °C | 2007 | Probably a model, not a sensor. Low priority. |
| 8 | Not anomalies: MAP sensor 364 hPa vs model 371 hPa (no large intake leak at warm idle); misfire counters 0/0/0/0; injection time spread 2.3 % between cylinders; O2 switching 100–820 mV in the warm-up log | V42 + live log | These weaken the "intake leak at warm idle" and "dead sensor" readings. Neither has been tested cold. |

## 6. Actuators and routines

These come from V42_2A_56, which now fits the ECU: label + read set, with no BAD. They are
still **untested on the car**. Each one needs the owner's explicit OK per command, and the
checklist of the plan's phase 6.

| Request | Meaning in the definition |
|---|---|
| `30 <out> 00` / `01` / `11` | Output control: start temporary / status / stop |
| out 01 | electronic throttle |
| out 02 | fuel pump relay |
| out 03, 04 | fan relay 1, 2 |
| out 20 (32) | canister purge valve |
| out 27 (39) | A/C relay |
| out 35–38 (53–56) | fuel injector 1–4 |
| out 49 (73), 50 (80) | flex additional (cold-start) tank pump, its PWM valve |
| `31 <rid> 00` / `01` | Routine start / status: 04 fuel-feed inhibition, 07 static test, 08 catalyst test, 0A upstream O2 heater test |

The output numbers are listed in the definition as decimal; the request byte is hex, given
first.
