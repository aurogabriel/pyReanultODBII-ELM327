# Car session 01: identify the engine ECU definition and map the modules

**Goal:** decide whether the DDT definition V42_2A_56 really describes this ECU, by comparing
its live values with standard OBD PIDs, and find which other modules answer.

**Everything in this session is read-only.** The tools refuse any write, session change,
actuator or DTC clear unless a flag that is not used here is given.

**Time:** about 30 min.

## Before going to the car

- [ ] Laptop charged. Adapter paired as COM6 (`python tools/bt_pair.py scan` if it is missing).
- [ ] Read list present: `logs/reads_V42_2A_56.txt`. If not, regenerate it:
  ```
  python tools/ddt_fit.py --db "<...>/ecu 6897 ECU.zip" --ddt4all "<...>/ddt4all-master/src" reads V42_2A_56_V05_20121127T094220.json logs/reads_V42_2A_56.txt
  ```
- [ ] Multimeter (step 5 only).
- [ ] A torch and the phone, to photograph the ECU label (step 6).

All commands are run from `tools/`.

## Step 1: link check (ignition ON, engine OFF)

```
python elm_probe.py --port COM6 send ATZ ATE0 ATH1 ATSP6 ATSH7E0 ATCRA7E8 2180 22F190
```

**Pass:**
- `2180` answers with 4 frames starting `7E8 10 1A 61 80`.
- `22F190` answers `7E8 10 16 62 F1 90`.

**If it fails:** turn the ignition off and on, then repeat once. Stop if it still fails.

## Step 2: V42 DID sweep at warm idle

1. Start the engine. Let it idle until the radiator fan has switched on and off once. Leave
   the A/C and the headlights off, and do not touch the pedal.
2. Run:
   ```
   python renault_snapshot.py --port COM6 --label warm_idle_v42 --reads ../logs/reads_V42_2A_56.txt
   ```
   It sends about 450 requests and takes about 2 min.

**Pass:** the last line reports `N of 450 requests answered` with N > 20.

## Step 3: service-21 sweep at warm idle

Same engine state.
```
python renault_snapshot.py --port COM6 --label warm_idle_21
```

It sends 256 requests and takes about 1 min.

**Pass:** at least 80, 81 and 82 answer, as on 2026-12-07.

## Step 4: score the definitions (can be done at home)

```
python ddt_fit.py --db "<...>/ecu 6897 ECU.zip" --ddt4all "<...>/src" fit ../logs/snapshots/<stamp>_warm_idle_v42.json --top 5
```

**Pass (V42 accepted):** the top line is a V42_2A definition, with `OK` and **no `BAD`** for
rpm, coolant, iat and map. Record the result in `docs/data_dictionary.md` §2.

**Fail:**
- If any of rpm, coolant, iat or map shows `BAD`, V42's layout is wrong for this ECU, and its
  actuator list must not be used.
- If too few DIDs answered, the ECU is not V42-like at all.

In either case, keep both snapshots for the correlation step.

## Step 5: L line (pin 15), ignition OFF

Measure the resistance between OBD pin 15 and pin 5 (signal ground). Write down the value.
- Under 5 Ω: pin 15 is tied to ground, as the Sandero 2010 manual p.165 shows. Skip the
  5-baud init (`ATSP3`/`ATSP4`) from now on.
- Otherwise, write down the value. The 5-baud init can still be tried later.

## Step 6: photograph the ECU label

The label should show the manufacturer and the hardware number. The hardware number is
expected to be **237101543R**, because the ECU reports "1543R". Take a sharp photo.

## Step 7: K-line module inventory (ignition ON, engine OFF)

For each address, in this order: **26** (UCH), **51** (dash), then the negative controls
**2C** (airbag) and **01** (ABS). The car has neither of the last two.
```
python elm_probe.py --port COM6 send ATZ ATE0 ATH1 ATSP5 ATSH8126F1 ATWM8126F13E ATIB10 ATSTFF ATAT0 ATFI 81 2180 82
```

For the other addresses, replace `26` in `ATSH81xxF1` and `ATWM81xxF13E`.

**Pass:**
- Address 26 answers `81` with `C1 ...` and `2180` with `61 80 ...`.
- 2C and 01 give `NO DATA` or `BUS INIT: ...ERROR`.

**If 2C or 01 "answer":** the clone's K-line output cannot be trusted. Stop the K-line work
until the G474 interface exists.

## Step 8: CAN probes for body modules (ignition ON, engine OFF)

```
python elm_probe.py --port COM6 send ATZ ATE0 ATH1 ATSP6 ATSH745 ATCRA765 2180 ATSH743 ATCRA763 2180 ATCRA
```

**Result:** any answer means that module is on CAN. Write it in the module table.

## Afterwards

- Copy the log and snapshot file names into `docs/data_dictionary.md`, next to each result.
- Do **not** clear the DTCs. The P0130 freeze frame is evidence.
