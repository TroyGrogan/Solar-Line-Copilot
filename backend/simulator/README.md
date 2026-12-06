# Line simulator

A solar module line (stringer → laminator → IV tester) served as a Modbus TCP device with `pymodbus`. It stands in for the PLCs a real line would have.

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m sim.server --speed 10           # serve on port 5020
.venv/bin/python -m sim.peek --watch 1              # in another terminal: read it
.venv/bin/pytest                                    # tests
```

Options: `--speed N` (simulated seconds per real second; at 10 a shift passes in 48 min), `--seed N` (repeatable runs), `--drift-now` (start a laminator temperature drift immediately, for demos), `--first-serial N` (serials restart at 1 on every start; use this to continue numbering), `--port`. Each except `--drift-now` also reads an env var: `SIM_SPEED`, `SIM_SEED`, `SIM_FIRST_SERIAL`, `SIM_PORT`.

## What it simulates

| | |
|---|---|
| **Flow** | The stringer starts a module (serial `SN-000001`, `SN-000002`, …) about every 40 s; the laminator takes ~42 s, the IV tester ~38 s. Conveyors between stations hold 4 modules. A station with nothing to work on is *starved*; one whose output conveyor is full is *blocked*. Both show as idle. |
| **Faults** | Each station faults at random, about once per 2 h of running, for 2–10 min. Fault codes are listed below. |
| **Temperature drift** | About once a shift the laminator's platen drifts 3–6 °C above its 147.5 °C setpoint for 30–60 min (spec is 145–150 °C). |
| **Interlock** | Above 152.5 °C the laminator stops itself (fault 3). Maintenance takes 20–45 min, which fixes the drift; it restarts once below 149.5 °C. |
| **Quality** | Every module records the hottest platen reading during its lamination. At the IV tester it loses 1 W of Pmax per °C above 150. Modules measuring under the 400 W nameplate are rejected, so a drift shows up as a reject spike a few minutes later. A small random defect rate applies at every station. |

The code is in `sim/line.py` (the model, no Modbus), `sim/registers.py` (the register map), `sim/server.py` (serving) and `sim/peek.py` (reading).

## Register map

Holding registers (function code 3), device id 1. Every register is an unsigned 16-bit word.

- **Decimals are scaled integers.** ×10 means 152.4 °C is stored as `1524`.
- **32-bit values use two registers, high word first.**
- Read each block in one request: 30 registers from its base address.

**Line block, base 0**

| Offset | Field | Words | Scale | Meaning |
|---|---|---|---|---|
| 0 | `sim_time` | 2 | 1 | Simulated Unix time in seconds. Timestamp readings with this, not the wall clock, so speed-ups don't distort durations. |
| 2 | `speed` | 1 | 1 | Simulated seconds per real second |
| 3 | `heartbeat` | 1 | 1 | +1 per simulated second, wraps at 65535. If it stops changing, the data is stale. |

**Station blocks: Stringer `STR-01` base 100, Laminator `LAM-01` base 200, IV tester `IVT-01` base 300**

| Offset | Field | Words | Scale | Meaning |
|---|---|---|---|---|
| 0 | `state` | 1 | 1 | 0 idle, 1 running, 2 fault |
| 1 | `fault_code` | 1 | 1 | 0 none, else see below |
| 2 | `cycles` | 2 | 1 | Modules completed (good + reject) |
| 4 | `good` | 2 | 1 | |
| 6 | `reject` | 2 | 1 | |
| 8 | `last_cycle_s` | 1 | 10 | Length of the last completed cycle |
| 10 | `last_serial` | 2 | 1 | Last completed module; 123 means `SN-000123` |
| 12 | `last_result` | 1 | 1 | 0 none yet, 1 pass, 2 reject |

**Laminator extras**: 20 `platen_temp_c` (×10), 21 `setpoint_c` (×10), 22 `last_peak_c` (×10, hottest platen reading during the last module's cycle).

**IV tester extras**: 20 `pmax_w` (×10), 21 `voc_v` (×100), 22 `isc_a` (×100), all for the last tested module.

**Fault codes**: Stringer 1 cell feed jam, 2 soldering head error · Laminator 1 vacuum pump fault, 2 lid sensor fault, 3 platen over-temperature interlock · IV tester 1 flash lamp fault, 2 contact probe error.

## Why polling, and its tradeoffs

Modbus is request/response: the server never pushes, so the collector polls. That is simple, works with every PLC, and keeps the collector in control of load. The costs:

- **Events between polls can be missed.** If two modules finish between polls, only the last serial is visible. The counters still add up, so the collector can see that `cycles` jumped by 2 and log a gap. Cycles take ~40 s and the collector polls every second (simulated), so at sensible speeds this doesn't happen. A real line that needs every serial would add a FIFO of recent serials or use an event-driven protocol (OPC UA subscriptions, MQTT).
- **Latency is at most one poll interval.**
- **Staleness looks like stillness.** A frozen PLC returns the same values forever; the heartbeat register is how the collector tells the two apart.
