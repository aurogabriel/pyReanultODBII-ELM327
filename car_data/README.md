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
| `decode_V42_idle63C.txt` | All 666 fields of the V42 sweep, decoded with the V42 definition |
| `fit_20261208_all3_v2.txt` | Definition ranking over the three snapshots (fixed scorer) |
| `reads_V42_2A_56.txt`, `reads_disc_20261208.txt` | Read lists used for the sweeps (DID numbers only) |
