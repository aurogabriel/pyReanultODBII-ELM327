# OBD2 Logan Scanner & Datalogger

> 🇧🇷 [Português](#português) | 🇺🇸 [English](#english)

## Ferramentas do carro: guia rápido / Car tools: quick start

> The Flet app described further down predates the measurements. The car's engine ECU is a
> **Valeo V42 on CAN 500k (7E0/7E8)**, not ISO 9141-2. Working tools are in `tools/`; findings
> are in [`docs/p0130_investigation.md`](docs/p0130_investigation.md).

**PC novo / new PC (uma vez / once):**

```
git clone https://github.com/aurogabriel/pyReanultODBII-ELM327
cd pyReanultODBII-ELM327
python tools/setup_pc.py --db "<caminho>\ecu 6897 ECU.zip" --ddt4all "<caminho>\ddt4all-master" --port COM6
```

- Copie à mão o zip do banco DDT e a pasta do ddt4all; não vão para o git. Só o `ddt_fit.py`
  precisa deles.
  *Copy the DDT zip and the ddt4all folder by hand; they are never in git. Only `ddt_fit.py`
  needs them.*
- Sem saber a porta? Ligue a ignição e use `--find-port` no lugar de `--port COM6`.
  *Port unknown? Ignition on, then `--find-port` instead of `--port COM6`.*
- Adaptador não pareado / adapter not paired ("OBDII", PIN 1234):
  `.venv\Scripts\python.exe tools\bt_pair.py pair OBDII 1234`

**Uso / use** (sempre com o Python do `.venv`, a partir de `tools/`; a porta e os caminhos vêm
do `local_config.json` / *always the `.venv` Python, from `tools/`; port and paths come from
`local_config.json`*):

```
cd tools
..\.venv\Scripts\python.exe elm_probe.py send ATZ ATE0 ATH1 ATS0 ATSP6 ATSH7E0 ATCRA7E8 0101 03   # link + MIL + DTCs
..\.venv\Scripts\python.exe live_logger.py --label cold_start --minutes 25                          # P0130 cold-start log
..\.venv\Scripts\python.exe renault_snapshot.py --label sweep --reads ..\car_data\2026-12\reads_V42_2A_56.txt
..\.venv\Scripts\python.exe ddt_fit.py decode V42_2A_56_V05_20121127T094220.json ..\logs\snapshots\<snap>.json
```

**Car Studio (UI):** ao vivo + gráficos + DTCs + todos os campos V42 + sessões gravadas /
*live view, charts, DTCs, every V42 field, recorded sessions*:

```
cd studio
..\.venv\Scripts\python.exe run.py
```

- Grava o mesmo CSV do `live_logger.py --drive` em `logs/` (mais `battery_V` e `mark`); os dois
  não podem usar a porta ao mesmo tempo. *Writes the same CSV as `live_logger.py --drive` to
  `logs/` (plus `battery_V` and `mark`); the two cannot share the port.*
- Logs de diagnóstico do app / *app diagnostics*: `%USERPROFILE%\.car-studio\` (`startup.log`,
  `crash.log`, `faults.log`).

**Regras / rules:**
- Só leitura por padrão: escrita, reset, programação e acesso de segurança nunca são enviados.
  Sessão, atuadores e apagar DTC exigem flag explícita.
  *Read-only by default: writes, resets, programming and security access are never sent;
  session, actuators and DTC clear need explicit flags.*
- **Não apague os DTCs:** o freeze frame é evidência. *Do not clear DTCs: the freeze frame is
  evidence.*
- Os logs brutos (`logs/`) têm o VIN e ficam fora do git. Antes de commitar, copie com
  `tools/sanitize_car_data.py` para `car_data/`.
  *Raw logs (`logs/`) contain the VIN and stay out of git; copy them to `car_data/` with
  `tools/sanitize_car_data.py` before committing.*

**Onde está o quê / where things are:**

| | |
|---|---|
| [`docs/p0130_investigation.md`](docs/p0130_investigation.md) | Linha do tempo, conclusões, hipóteses, próximos passos (comece aqui) / timeline, findings, hypotheses, next steps (start here) |
| [`docs/data_dictionary.md`](docs/data_dictionary.md) | Cada ID, byte e valor medido / every measured ID, byte and value |
| [`car_data/`](car_data/README.md) | Dados das sessões, VIN mascarado / session data, VIN masked |
| `tools/` | `elm_probe` (comandos), `live_logger` (log CSV), `renault_snapshot` (varreduras / sweeps), `ddt_fit` (definições DDT / DDT definitions), `sanitize_car_data`, `setup_pc`, `bt_pair` |

---

## English

Professional OBD-II datalogger for Renault Logan 2012 1.0 16v (ISO 9141-2/KWP2000) via Classic Bluetooth SPP dongle (Jieli chip ELM327 clone).

### SOLID Architecture

```
src/
├── transport/       # IObdTransport interface + SPP (Pyjnius) + Mock impl
├── protocol/        # ELM327 (init, send, parse '>' prompt)
├── pids/            # Registry + decoders + YAML definitions
├── scheduler/       # Priority read loop + adaptive pacing
├── storage/         # SQLite WAL + CSV export
├── diagnostics/     # Support scan + VIN + DTCs (mode 03/07) + freeze frame (02)
├── ui/              # Flet screens: Scan, Logger, History
├── config/          # PIDs defined in YAML
└── main.py          # Flet entry point
```

### Applied Principles

- **SRP**: each module has one responsibility. Decoder does not know about transport; transport does not know about protocol.
- **DIP**: scheduler depends on the abstract `IObdTransport`, not on the SPP implementation.
- **OCP**: new PIDs = add YAML entry + decoder, no changes to scheduler.
- **ISP**: small interfaces (`IObdTransport`, `IStorage`, `IPidDecoder`).
- **LSP**: `MockTransport` and `SppTransport` are interchangeable.

### Usage Flow

1. **Home screen**: lists paired devices; user selects one.
2. **Scan mode**: initializes ELM, discovers protocol, reads VIN, builds supported-PID bitmap (0100/0120/0140), reads each supported PID once, reads DTCs (mode 03+07), reads freeze frame (mode 02). Generates report.
3. **Logger mode**: uses PIDs discovered during scan, schedules by priority, writes to SQLite. "Stop" button exports CSV.

### Buildozer (Android)

```
android.permissions = BLUETOOTH, BLUETOOTH_ADMIN, BLUETOOTH_CONNECT, BLUETOOTH_SCAN, ACCESS_FINE_LOCATION, WRITE_EXTERNAL_STORAGE
android.api = 33
requirements = python3, flet, pyjnius, pyyaml
```

---

## Português

Datalogger profissional OBD-II para Renault Logan 2012 1.0 16v (ISO 9141-2/KWP2000) via dongle Bluetooth Classic SPP (chip Jieli clone ELM327).

## Arquitetura SOLID

```
src/
├── transport/       # Interface IObdTransport + impl SPP (Pyjnius) + Mock
├── protocol/        # Elm327 (init, send, parse de '>' prompt)
├── pids/            # Registry + decoders + YAML de definições
├── scheduler/       # Loop de leitura com prioridade + pacing adaptativo
├── storage/         # SQLite WAL + export CSV
├── diagnostics/     # Scan suporte + VIN + DTCs (modo 03/07) + freeze frame (02)
├── ui/              # Flet (telas: Scan, Logger, Histórico)
├── config/          # PIDs definidos em YAML
└── main.py          # Entry point Flet
```

## Princípios aplicados

- **SRP**: cada módulo uma responsabilidade. Decoder não conhece transporte, transporte não conhece protocolo.
- **DIP**: scheduler depende de `IObdTransport` abstrato, não da impl SPP.
- **OCP**: PIDs novos = adicionar entrada YAML + decoder, sem mudar scheduler.
- **ISP**: interfaces pequenas (`IObdTransport`, `IStorage`, `IPidDecoder`).
- **LSP**: `MockTransport` e `SppTransport` intercambiáveis.

## Fluxo de uso

1. **Tela inicial**: lista dispositivos pareados, usuário escolhe.
2. **Modo Scan**: inicializa ELM, descobre protocolo, lê VIN, faz bitmap de PIDs suportados (0100/0120/0140), lê 1x cada PID suportado, lê DTCs (modo 03+07), lê freeze frame (modo 02). Gera relatório.
3. **Modo Logger**: usa PIDs descobertos no scan, agenda por prioridade, grava em SQLite. Botão "parar" exporta CSV.

## Buildozer (Android)

```
android.permissions = BLUETOOTH, BLUETOOTH_ADMIN, BLUETOOTH_CONNECT, BLUETOOTH_SCAN, ACCESS_FINE_LOCATION, WRITE_EXTERNAL_STORAGE
android.api = 33
requirements = python3, flet, pyjnius, pyyaml
```
