-- tables.sql (just tables): ten rows from each table the pipeline writes. A preview, not a report.
SELECT connection_id, session_id, started_at, video_at, ended_at, end_reason, cause, pattern, rejoin_of
FROM client_outcomes
ORDER BY started_at DESC, connection_id
LIMIT 10;

SELECT recorded_at, connection_id, source, level, category, period, signature
FROM client_events
ORDER BY recorded_at DESC, id
LIMIT 10;

SELECT session_id, last_event_at, closed_by
FROM processed_sessions
ORDER BY last_event_at DESC, session_id
LIMIT 10;

SELECT run_id, started_at, finished_at, status, sessions_tagged, error
FROM pipeline_runs
ORDER BY started_at DESC, run_id
LIMIT 10;
