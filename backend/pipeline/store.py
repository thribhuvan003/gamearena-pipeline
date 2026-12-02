# store.py: writes the pipeline's tables: the client-level results (client_events, client_outcomes, processed_sessions), the run history (pipeline_runs),
# and the per-session facts and error copies the current dashboard reads (session_facts, error_events; CockroachDB only).

# Add a 'running' row to the run history and return its ID.
START_RUN_SQL = """
INSERT INTO pipeline_runs (status)
VALUES ('running')
RETURNING run_id
"""


def start_run(conn):                                         # Adds a 'running' row to pipeline_runs and returns its run_id
    return conn.execute(START_RUN_SQL).fetchone()[0]


# Replace these sessions' results: drop what an earlier round wrote for them, then insert the new rows (so reprocessing never duplicates).
DELETE_SQL = [
    "DELETE FROM client_events WHERE session_id = ANY(%(ids)s::UUID[])",
    "DELETE FROM client_outcomes WHERE session_id = ANY(%(ids)s::UUID[])",
    "DELETE FROM processed_sessions WHERE session_id = ANY(%(ids)s::UUID[])",
]

INSERT_EVENTS_SQL = """
INSERT INTO client_events (id, session_id, connection_id, recorded_at, source, level, event, signature, category, period, run_id)
SELECT id, session_id, connection_id, recorded_at, source, level, event, signature, category, period, %(run_id)s::UUID
FROM unnest(%(id)s::UUID[], %(session_id)s::UUID[], %(connection_id)s::UUID[], %(recorded_at)s::TIMESTAMPTZ[],
            %(source)s::TEXT[], %(level)s::TEXT[], %(event)s::TEXT[], %(signature)s::TEXT[], %(category)s::TEXT[], %(period)s::TEXT[])
     AS t(id, session_id, connection_id, recorded_at, source, level, event, signature, category, period)
"""

INSERT_OUTCOMES_SQL = """
INSERT INTO client_outcomes (connection_id, session_id, started_at, video_at, ended_at, end_reason, cause, pattern, rejoin_of, run_id)
SELECT connection_id, session_id, started_at, video_at, ended_at, end_reason, cause, pattern, rejoin_of, %(run_id)s::UUID
FROM unnest(%(connection_id)s::UUID[], %(session_id)s::UUID[], %(started_at)s::TIMESTAMPTZ[], %(video_at)s::TIMESTAMPTZ[],
            %(ended_at)s::TIMESTAMPTZ[], %(end_reason)s::TEXT[], %(cause)s::TEXT[], %(pattern)s::TEXT[], %(rejoin_of)s::UUID[])
     AS t(connection_id, session_id, started_at, video_at, ended_at, end_reason, cause, pattern, rejoin_of)
"""

INSERT_PROCESSED_SQL = """
INSERT INTO processed_sessions (session_id, last_event_at, closed_by, run_id)
SELECT session_id, last_event_at, closed_by, %(run_id)s::UUID
FROM unnest(%(session_id)s::UUID[], %(last_event_at)s::TIMESTAMPTZ[], %(closed_by)s::TEXT[]) AS t(session_id, last_event_at, closed_by)
"""

EVENT_COLUMNS = ("id", "session_id", "connection_id", "recorded_at", "source", "level", "event", "signature", "category", "period")
OUTCOME_COLUMNS = ("connection_id", "session_id", "started_at", "video_at", "ended_at", "end_reason", "cause", "pattern", "rejoin_of")


def columns(rows, names):                                    # [{...}, {...}] -> {name: [value, value]} for an unnest insert
    return {name: [row[name] for row in rows] for name in names}


def save_sessions(conn, ready, client_events, outcomes, run_id):   # Replaces the results of these sessions in one go; ready = [(session_id, last_event_at, closed_by)]
    ids = [session_id for session_id, _, _ in ready]
    for sql in DELETE_SQL:
        conn.execute(sql, {"ids": ids})
    if client_events:
        conn.execute(INSERT_EVENTS_SQL, {**columns(client_events, EVENT_COLUMNS), "run_id": run_id})
    if outcomes:
        conn.execute(INSERT_OUTCOMES_SQL, {**columns(outcomes, OUTCOME_COLUMNS), "run_id": run_id})
    conn.execute(INSERT_PROCESSED_SQL, {
        "session_id": ids,
        "last_event_at": [last_event_at for _, last_event_at, _ in ready],
        "closed_by": [closed_by for _, _, closed_by in ready],
        "run_id": run_id,
    })


# Sessions with events newer than the newest event session_facts already has, minus 1 day in case an event is stored well after its recorded time (just facts all catches anything older); oldest first.
CHANGED_SESSIONS_SQL = """
SELECT session_id
FROM session_telemetry_events
WHERE recorded_at > (SELECT coalesce(max(last_event_at) - INTERVAL '1 day', '-infinity'::TIMESTAMPTZ) FROM session_facts)
GROUP BY session_id
ORDER BY max(recorded_at)
"""

# Drop these sessions' copied errors before copying them again, so an error removed from the raw events disappears here too.
DELETE_ERRORS_SQL = """
DELETE FROM error_events WHERE session_id = ANY(%(ids)s::UUID[])
"""

# On a full rebuild, drop facts and copied errors of sessions that no longer have any raw events.
DELETE_GONE_SQL = [
    "DELETE FROM session_facts f WHERE NOT EXISTS (SELECT 1 FROM session_telemetry_events e WHERE e.session_id = f.session_id)",
    "DELETE FROM error_events x WHERE NOT EXISTS (SELECT 1 FROM session_telemetry_events e WHERE e.session_id = x.session_id)",
]

# Every session with events, for a full rebuild.
ALL_SESSIONS_SQL = """
SELECT DISTINCT session_id FROM session_telemetry_events
"""

# Count the facts of these sessions again from all their events and save them.
SAVE_FACTS_SQL = """
UPSERT INTO session_facts (session_id, events, has_end, attempts, reconnects,
                           first_failure, last_failure, first_success, last_success, last_event_at)
SELECT e.session_id,
       count(*),
       bool_or(e.event_type = 'session_ended'),
       count(*) FILTER (WHERE coalesce(e.payload->>'event', e.event_type::STRING) = 'pipeline.connect.attempt'),
       count(*) FILTER (WHERE e.event_type = 'client_reconnected'),
       min(e.recorded_at) FILTER (WHERE coalesce(e.payload->>'event', e.event_type::STRING) = 'pipeline.connect.failure'),
       max(e.recorded_at) FILTER (WHERE coalesce(e.payload->>'event', e.event_type::STRING) = 'pipeline.connect.failure'),
       min(e.recorded_at) FILTER (WHERE coalesce(e.payload->>'event', e.event_type::STRING) = 'pipeline.connect.success'),
       max(e.recorded_at) FILTER (WHERE coalesce(e.payload->>'event', e.event_type::STRING) = 'pipeline.connect.success'),
       max(e.recorded_at)
FROM session_telemetry_events e
WHERE e.session_id = ANY(%(ids)s::UUID[])
GROUP BY e.session_id
"""

# Copy these sessions' error-level events.
SAVE_ERRORS_SQL = """
UPSERT INTO error_events (id, session_id, connection_id, recorded_at, event, code, error_code, phase, stage, message, detail)
SELECT e.id, e.session_id, e.connection_id, e.recorded_at,
       coalesce(e.payload->>'event', e.event_type::STRING),
       e.payload->>'code', e.payload->>'errorCode', e.payload->>'phase', e.payload->>'stage',
       e.message, coalesce(e.payload->>'reason', e.payload->>'errorText')
FROM session_telemetry_events e
WHERE e.session_id = ANY(%(ids)s::UUID[]) AND e.level = 'error'
"""

FACTS_BATCH = 1000


def refresh_facts(conn, everything=False):                   # Recounts session_facts and recopies error_events for every session with new events (all sessions if everything, also dropping sessions with no raw events left), in one transaction; returns how many. Called by __main__ once per round and by the facts command
    sql = ALL_SESSIONS_SQL if everything else CHANGED_SESSIONS_SQL
    ids = [row[0] for row in conn.execute(sql).fetchall()]
    for start in range(0, len(ids), FACTS_BATCH):
        batch = {"ids": ids[start:start + FACTS_BATCH]}
        conn.execute(SAVE_FACTS_SQL, batch)
        conn.execute(DELETE_ERRORS_SQL, batch)
        conn.execute(SAVE_ERRORS_SQL, batch)
    if everything:
        for delete in DELETE_GONE_SQL:
            conn.execute(delete)
    conn.commit()
    return len(ids)


# Close the run: finish time, status, sessions saved and error.
FINISH_RUN_SQL = """
UPDATE pipeline_runs
SET finished_at = now(),
    status = %(status)s,
    sessions_tagged = (SELECT count(*) FROM processed_sessions WHERE run_id = %(run_id)s),
    error = %(error)s
WHERE run_id = %(run_id)s
"""


def finish_run(conn, run_id, status, error=None):            # Marks the run ok or failed, with its count and error
    parameters = {
        "run_id": run_id,
        "status": status,
        "error": error,
    }
    conn.execute(FINISH_RUN_SQL, parameters)
