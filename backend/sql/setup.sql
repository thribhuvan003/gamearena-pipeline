-- setup.sql (just setup): creates the pipeline's tables if they don't exist yet; safe to run again. Never touches the raw telemetry or the stats table.
-- The first four tables are plain SQL that also runs on PostgreSQL (the integration test uses it); session_facts and error_events are CockroachDB-only.

-- client_events: every warn/error event on the client side (a client connection's events, or client events with no connection ID), with what the pipeline made of it.
-- signature = event · state · code · normalized text; category = the first rule in pipeline/rules.py that matches, else 'uncategorized'.
-- period = when it happened in its connection's life: before_video, during_video, after_end (after the final disconnect), or no_connection.
CREATE TABLE IF NOT EXISTS client_events (
    id UUID PRIMARY KEY,
    session_id UUID NOT NULL,
    connection_id UUID NULL,
    recorded_at TIMESTAMPTZ NOT NULL,
    source TEXT NOT NULL,
    level TEXT NOT NULL,
    event TEXT NOT NULL,
    signature TEXT NOT NULL,
    category TEXT NOT NULL,
    period TEXT NOT NULL CHECK (period IN ('before_video', 'during_video', 'after_end', 'no_connection')),
    run_id UUID NULL
);
CREATE INDEX IF NOT EXISTS client_events_session ON client_events (session_id);
CREATE INDEX IF NOT EXISTS client_events_connection ON client_events (connection_id);
CREATE INDEX IF NOT EXISTS client_events_category ON client_events (category, recorded_at);

-- client_outcomes: one row per client connection. video_at = the client's media.first_decode (NULL = no video).
-- end_reason (first that applies): no_end_recorded, host_left, error (cause = that error's category), network_lost, client_vanished, server_closed, client_closed.
-- pattern = the connection's problem categories in first-seen order up to its end ('' = none). rejoin_of = the connection it replaced.
CREATE TABLE IF NOT EXISTS client_outcomes (
    connection_id UUID PRIMARY KEY,
    session_id UUID NOT NULL,
    started_at TIMESTAMPTZ NOT NULL,
    video_at TIMESTAMPTZ NULL,
    ended_at TIMESTAMPTZ NULL,
    end_reason TEXT NOT NULL CHECK (end_reason IN ('no_end_recorded', 'host_left', 'error', 'network_lost',
                                                   'client_vanished', 'server_closed', 'client_closed')),
    cause TEXT NULL,
    pattern TEXT NOT NULL,
    rejoin_of UUID NULL,
    run_id UUID NULL
);
CREATE INDEX IF NOT EXISTS client_outcomes_session ON client_outcomes (session_id);
CREATE INDEX IF NOT EXISTS client_outcomes_started ON client_outcomes (started_at);

-- processed_sessions: which sessions the pipeline has classified, up to which event. A session is processed again when newer events arrive.
CREATE TABLE IF NOT EXISTS processed_sessions (
    session_id UUID PRIMARY KEY,
    last_event_at TIMESTAMPTZ NOT NULL,
    closed_by TEXT NOT NULL CHECK (closed_by IN ('session_ended', 'inactive')),
    run_id UUID NULL
);
CREATE INDEX IF NOT EXISTS processed_sessions_last ON processed_sessions (last_event_at);

-- pipeline_runs: the run history: one row per run: when it started and finished, running/ok/failed, how many it tagged, and the error if any.
CREATE TABLE IF NOT EXISTS pipeline_runs (
    run_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at TIMESTAMPTZ NULL,
    status TEXT NOT NULL CHECK (status IN ('running', 'ok', 'failed')),
    sessions_tagged INT8 NOT NULL DEFAULT 0,
    error TEXT NULL
);

-- session_facts: one row per session with events: how many events, attempts and reconnects, its first and last failure and success, whether it sent session_ended, and its newest event. Counted from all its events and refreshed whenever new events arrive, so the dashboard never has to read every raw event.
CREATE TABLE IF NOT EXISTS session_facts (
    session_id UUID PRIMARY KEY,
    events INT8 NOT NULL,
    has_end BOOL NOT NULL,
    attempts INT8 NOT NULL,
    reconnects INT8 NOT NULL,
    first_failure TIMESTAMPTZ NULL,
    last_failure TIMESTAMPTZ NULL,
    first_success TIMESTAMPTZ NULL,
    last_success TIMESTAMPTZ NULL,
    last_event_at TIMESTAMPTZ NOT NULL,
    INDEX (last_event_at)
);

-- error_events: a copy of every error-level event (about 6% of all events) with only the fields the dashboard shows, keyed by the event's own id, so copying it again changes nothing.
CREATE TABLE IF NOT EXISTS error_events (
    id UUID PRIMARY KEY,
    session_id UUID NOT NULL,
    connection_id UUID NULL,
    recorded_at TIMESTAMPTZ NOT NULL,
    event STRING NOT NULL,
    code STRING NULL,
    error_code STRING NULL,
    phase STRING NULL,
    stage STRING NULL,
    message STRING NULL,
    detail STRING NULL,
    INDEX (recorded_at),
    INDEX (session_id),
    INDEX (connection_id)
);
