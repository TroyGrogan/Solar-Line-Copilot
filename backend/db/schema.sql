-- Solar Line Copilot schema. Safe to run repeatedly: the collector applies it on startup.
-- All timestamps are the line's simulated time (the simulator's sim_time register), in UTC.

-- Work orders: what the line is building, pulled from the ERP by erp.sync. The collector assigns
-- each finished module to the oldest open order. created_at is the ERP's clock, not the line's.
CREATE TABLE IF NOT EXISTS work_orders (
    id          text PRIMARY KEY,                  -- e.g. WO-2612-001
    product     text NOT NULL,                     -- e.g. SLC-400M
    quantity    integer NOT NULL CHECK (quantity > 0),
    status      text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'complete')),
    created_at  timestamptz NOT NULL
);
ALTER TABLE work_orders ADD COLUMN IF NOT EXISTS erp_id text;                              -- the ERP's internal id
ALTER TABLE work_orders ADD COLUMN IF NOT EXISTS quantity_built integer NOT NULL DEFAULT 0;  -- as the ERP last reported it

-- Time series: every station's counters and key reading at each poll.
CREATE TABLE IF NOT EXISTS readings (
    ts             timestamptz NOT NULL,
    station        text NOT NULL,                  -- STR-01, LAM-01, IVT-01
    state          text NOT NULL CHECK (state IN ('idle', 'running', 'fault')),
    fault_code     smallint NOT NULL,
    cycles         integer NOT NULL,
    good           integer NOT NULL,
    reject         integer NOT NULL,
    platen_temp_c  real,                           -- laminator only
    PRIMARY KEY (station, ts)
);

-- Machine states as intervals: one row per state change. ended_at is NULL for the current state.
-- Availability = running time / planned time, straight from this table.
CREATE TABLE IF NOT EXISTS machine_states (
    id          bigserial PRIMARY KEY,
    station     text NOT NULL,
    state       text NOT NULL CHECK (state IN ('idle', 'running', 'fault')),
    fault_code  smallint NOT NULL,
    started_at  timestamptz NOT NULL,
    ended_at    timestamptz,
    CHECK (ended_at IS NULL OR ended_at >= started_at)
);
CREATE INDEX IF NOT EXISTS machine_states_station_started ON machine_states (station, started_at);
CREATE UNIQUE INDEX IF NOT EXISTS machine_states_one_open ON machine_states (station) WHERE ended_at IS NULL;

-- Traceability: one row per module per station it completed. A serial's rows, in time order, are its path.
CREATE TABLE IF NOT EXISTS module_steps (
    serial        text NOT NULL,                   -- SN-000123
    station       text NOT NULL,
    completed_at  timestamptz NOT NULL,
    result        text NOT NULL CHECK (result IN ('pass', 'reject')),
    cycle_s       real NOT NULL,
    work_order    text REFERENCES work_orders (id),
    lam_peak_c    real,                            -- laminator: hottest platen reading during this module's cycle
    pmax_w        real,                            -- IV tester measurements
    voc_v         real,
    isc_a         real,
    PRIMARY KEY (serial, station)
);
CREATE INDEX IF NOT EXISTS module_steps_station_completed ON module_steps (station, completed_at);

-- Alerts from analytics: one row per episode, from when its condition began to when it cleared.
CREATE TABLE IF NOT EXISTS alerts (
    id            bigserial PRIMARY KEY,
    rule          text NOT NULL,                   -- platen_out_of_spec, station_fault, reject_rate, anomaly:<signal>
    kind          text NOT NULL CHECK (kind IN ('rule', 'anomaly')),
    severity      text NOT NULL CHECK (severity IN ('info', 'warn', 'crit')),
    station       text NOT NULL,
    title         text NOT NULL,
    detail        text NOT NULL,
    started_at    timestamptz NOT NULL,
    ended_at      timestamptz,                     -- NULL while the condition lasts
    peak          real,                            -- worst value seen: °C, reject rate, z-score or fault code
    acknowledged  boolean NOT NULL DEFAULT false,
    UNIQUE (rule, station, started_at),
    CHECK (ended_at IS NULL OR ended_at >= started_at)
);
CREATE INDEX IF NOT EXISTS alerts_started ON alerts (started_at);

-- Document library from rag (python -m rag.ingest): each document, its chunks for retrieval,
-- and the specs extracted from it. Re-ingest replaces all three in one transaction.
CREATE TABLE IF NOT EXISTS documents (
    id            text PRIMARY KEY,
    title         text NOT NULL,
    type          text NOT NULL CHECK (type IN ('datasheet', 'sop')),
    origin        text NOT NULL CHECK (origin IN ('internal', 'public')),
    file          text NOT NULL,
    pages         int,                             -- PDF pages used; NULL for markdown
    summary       text NOT NULL DEFAULT '',
    ingested_at   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS doc_chunks (
    doc_id        text NOT NULL REFERENCES documents (id) ON DELETE CASCADE,
    chunk         int NOT NULL,
    page          int,                             -- PDF page, or
    section       text,                            -- markdown heading
    text          text NOT NULL,
    PRIMARY KEY (doc_id, chunk)
);

CREATE TABLE IF NOT EXISTS doc_specs (
    doc_id        text NOT NULL REFERENCES documents (id) ON DELETE CASCADE,
    model         text NOT NULL,                   -- '' when it applies to every model on the sheet
    param         text NOT NULL,                   -- pmax, vmp, imp, voc, isc, efficiency, tc_pmax, tc_voc, tc_isc
    value         double precision NOT NULL,
    unit          text NOT NULL,
    page          int,
    section       text,
    evidence      text NOT NULL,                   -- the source line the value was read from
    PRIMARY KEY (doc_id, model, param)
);

-- The ERP sync's last attempt: one row. Wall-clock times, since the ERP lives in real time.
CREATE TABLE IF NOT EXISTS erp_sync (
    id            integer PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    system        text NOT NULL,                   -- which ERP, e.g. NetSuite-style mock
    attempted_at  timestamptz NOT NULL,
    synced_at     timestamptz,                     -- the last attempt that succeeded
    error         text                             -- why the last attempt failed; NULL when it succeeded
);
