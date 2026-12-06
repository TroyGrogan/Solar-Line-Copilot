# Analytics

Turns what the collector stored into numbers and alerts: OEE per shift, quality rules, and anomaly detection.

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
export PYTHONPATH=../simulator DATABASE_URL=postgresql://solar:solar@localhost:5432/solar_line
.venv/bin/python -m analytics.main                # alert worker: keeps the alerts table current
.venv/bin/python -m analytics.report              # this shift's OEE, downtime and alerts
.venv/bin/python -m analytics.report --previous   # the shift before
```

`PYTHONPATH=../simulator` is there because fault names come from the register map. Shifts start at 06:00, 14:00 and 22:00 in `PLANT_TZ` (for example `America/Chicago`), or in the machine's own zone if it's unset.

## OEE

`analytics.oee.oee(conn, start, end)` computes OEE on request from `machine_states` and `module_steps`. Nothing is stored. It returns the line and each station:

| | Formula | Source |
|---|---|---|
| Availability | (planned − fault time) / planned | fault intervals in `machine_states` |
| Performance | ideal cycle × modules / run time | `module_steps` count |
| Quality | good / modules | `module_steps` results |
| OEE | A × P × Q | for a station: ideal cycle × good / planned |

- **Station:** fault time is only the station's own faults. Time spent idle because a neighbour stopped (starved or blocked) counts as run time, so it shows up as lost performance.
- **Line:** scored at its bottleneck, the laminator (42 s ideal cycle). With buffers between stations, a short stringer jam is absorbed by the laminator's buffer and costs no output. It costs output only once it starves or blocks the laminator, and then it shows as the laminator's lost performance. A first version counted any station's fault as line downtime, and that gave a line performance of 107%: the laminator kept running from its buffer through the "downtime". Line quality is the yield of what the laminator made: modules that passed IV test, out of those plus the rejects at the laminator and after. Stringer rejects show in the stringer's own row.
- **Planned time** is the window clipped to the data: from the first recorded state to the latest reading. A shift in progress is scored on the time so far.
- **Downtime** comes back broken down by station and fault reason, longest first. That's what the copilot needs to answer "why was OEE low?".

Ideal cycle times and spec limits are in `analytics/plant.py`. On a real line they come from machine specs and SOPs.

## Alerts

`python -m analytics.main` evaluates the rules below as data arrives and writes each alert to the `alerts` table. An alert row covers one episode: from when its condition began (`started_at`) to when it cleared (`ended_at`, NULL while active). `peak` holds the worst value seen.

| Rule | Severity | Fires when |
|---|---|---|
| `platen_out_of_spec` | crit | Laminator platen outside 145–150 °C for over a minute |
| `reject_rate` | warn | A station rejects ≥ 5% of modules over 30 min, and at least 3 |
| `station_fault` | warn (crit for the interlock) | A station has been faulted for over 5 min |
| `anomaly:platen_temp_c` | warn | Platen reading at \|z\| ≥ 4 for over a minute |
| `anomaly:pmax_w`, `voc_v`, `isc_a` | warn | Mean of the last 10 modules at \|z\| ≥ 4 for over 2 min |

**Anomaly detection** is a rolling z-score against the signal's own last 8 hours. The baseline uses the median and the median absolute deviation (MAD) rather than the mean and standard deviation. That makes it robust: a past drift barely moves it. Scoring starts once there's 30 minutes of history. Per-module signals are scored on the mean of the last 10 modules, which finds a 2 W drop in Pmax that single modules (σ 1.2 W) hide. It reports "unusual", not "broken", and it doesn't predict failures. The rules decide what's out of spec.

I chose a z-score over a trained model such as IsolationForest because each alert can explain itself ("z +4.3 against a median of 147.5 °C"). It also needs no training data and no extra dependencies.

**What it catches in the simulator.** Over 20 simulated days with random faults and drifts:

- The anomaly detector flagged all 45 laminator drifts. It fired 4–8 minutes before the platen left spec (median 7). It fired a median 17 minutes before the reject spike at IV test; 13 milder drifts never caused one.
- Voc and Isc, which nothing in the simulator disturbs, raised no anomalies.
- The stringer's reject-rate rule fired about once every two days from ordinary scatter.

**Restarts.** On start, the worker replays the last 8 hours to rebuild baselines and rolling windows without writing anything. Then it reconciles with the alerts still open in the database: one that is still active keeps its row, and one that has cleared is closed. Alerts are keyed by rule, station and start, so a restart never duplicates them. That's why it simply exits on a database error and lets Docker restart it. It doesn't backfill alerts from before it first started.

## Code

| File | |
|---|---|
| `analytics/plant.py` | Stations, ideal cycles, spec limits, shifts |
| `analytics/oee.py` | `compute` (pure) and `oee` (queries + compute) |
| `analytics/alerts.py` | `Engine` and its monitors: pure, fed one tick at a time |
| `analytics/store.py` | Reads ticks, writes alerts |
| `analytics/main.py` | The worker loop |
| `analytics/report.py` | Shift report on the command line |

## Tests

```bash
.venv/bin/pytest
```

The tests drive the real simulator through the collector's tracker, so they check the rules against the same cause and effect the live line produces. Database tests need `TEST_DATABASE_URL` and are skipped without it:

```bash
TEST_DATABASE_URL=postgresql://solar:solar@localhost:5432/solar_line .venv/bin/pytest
```
