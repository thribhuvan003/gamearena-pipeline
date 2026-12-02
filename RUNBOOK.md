# GameArena pipeline — runbook

## Purpose

The pipeline reads GameArena telemetry and works out, for every **client connection**, whether video started and how the connection ended, and gives every client warn/error event a category. It never changes the raw telemetry and does not read the stats table.

Two ideas keep it simple:

1. **Outcome comes from milestones, not from errors.** Video started = the client's `media.first_decode`. How it ended is read at the client's final `client_disconnected`. Errors explain an outcome; they don't decide it. So an error after video started, or after the connection ended, is never mistaken for a failed connection.
2. **One rule table names everything.** `backend/pipeline/rules.py` maps each event's signature (event · state · code · text, with addresses and IDs removed) to a category. Anything no rule matches is `uncategorized`, so a new kind of problem shows up on its own. To teach the pipeline something new, add one line there.

**Stored tables:**

| Table | One row represents | Why it exists |
|---|---|---|
| `client_outcomes` | One client connection | Video or not, when it ended, `end_reason`, `cause`, problem `pattern`, `rejoin_of` |
| `client_events` | One client-side warn/error event | Its `signature`, `category` and `period` (before_video, during_video, after_end, no_connection) |
| `processed_sessions` | One classified session | Up to which event it was processed; a session with newer events is processed again |
| `pipeline_runs` | One processing round | When the pipeline ran and whether it succeeded |
| `session_facts` | One session with events | Counts and first/last failure and success for the current dashboard |
| `error_events` | One error-level event | A copy of the error events for the current dashboard |

A session is classified when it is **ready**, in data time (the newest recorded event, so a restored backup behaves like live data): it sent `session_ended` and has been quiet for `SETTLE_MINUTES` (10), or it has been quiet for `INACTIVE_HOURS` (2) without ever ending. Each round only looks at sessions with events in the last `LOOKBACK_HOURS` (24) before the newest processed event, so it never scans the whole table. All three are settings in `backend/pipeline/config.py`.

One session can contain multiple client connections. The counts must not be added together.

## Project layout

| Folder | Part | What is in it |
|---|---|---|
| `backend/pipeline/` | backend | the Python pipeline: `rules.py` (the rule table), `classify.py` (the logic, no database), `read.py`, `store.py` |
| `backend/sql/` | backend | the SQL behind `just setup`, `check`, `report`, `trends`, `errors`, `profile`, `tables`, `explore` |
| `backend/tests/` | backend | the rules on real timelines, and the SQL end to end on a throwaway database (`just test`) |
| `frontend/` | frontend | the dashboard (Next.js): reads the saved tables and shows them in the browser |

`justfile`, `RUNBOOK.md` and `COMMANDS.md` at the top cover both parts.

## Local development: WSL/Linux (recommended) or Windows

These `just` recipes work in Linux/WSL shells and in native Windows terminals. On Windows, **WSL Ubuntu is recommended** because the deployment environment is mainly Linux. The SQL commands use a local Docker CockroachDB container named `cockroachdb`. Production database access is configured separately.

1. Install Python 3, a virtual environment, `just` (version 1.23+), and Docker CLI access. On Ubuntu 24.04 or later: `sudo apt update && sudo apt install python3-venv python3-pip just`. For native Windows, install Python and `just` (`winget install --id Casey.Just`).
2. In WSL, enable Docker Desktop WSL integration. On Linux or native Windows, start the local container. Verify that `docker ps` lists `cockroachdb`.
3. Import the telemetry backup first. `just setup` creates only the five *derived* tables; it does not import source telemetry.
4. From the repository root, on Linux/WSL run:

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r backend/requirements.txt
just setup
just run 20
just check
just run
just check
just report
```

On native Windows, activate the environment with `.venv\Scripts\activate` (PowerShell: `.venv\Scripts\Activate.ps1`) and use `python -m pip install -r backend/requirements.txt` before the same `just` commands.

All SQL recipes target the local Docker database `gamearena_analytics`. The Python process uses the `DB_*` environment variables in `backend/pipeline/config.py`; ensure they point to the **same** database. Never use `--insecure` for a production database.

## Commands

| Command | Result |
|---|---|
| `just` | List all commands |
| `just setup` | Create the pipeline's tables if missing |
| `just run 20` | Classify up to 20 ready sessions |
| `just run` | Classify every ready session in batches |
| `just live` | Classify sessions as they become ready, every `WAIT_SECONDS`, until Ctrl+C |
| `just reclassify` | After changing `rules.py`: mark every session not processed, so `just run` classifies all of them again |
| `just status` | Show outcomes, uncategorized events, sessions not processed yet, and recent rounds |
| `just facts` | Refresh `session_facts` and `error_events` for sessions with new events (`just run` already does this) |
| `just facts all` | Recount `session_facts` and `error_events` for every session (first fill or rebuild) |
| `just check` | Recompute the client results in plain SQL and compare; every `*_missing`, `*_extra`, `*_wrong` must be 0 |
| `just report` | Client connections by video and end reason, error causes, top patterns, rejoins |
| `just trends` | Client connections per day |
| `just errors` | Every client warn/error signature by category and period, uncategorized first |
| `just profile` | Show how complete the data is: session and connection coverage, success vs first video frame, error fields, reconnects (counts only; needs `gamearena_source`) |
| `just test` | Check the rules on real timelines (no database needed); with `TEST_DATABASE_URL` set to a `*_test` database, also runs the SQL end to end |
| `just tables` | Show up to ten records from each derived table |
| `just explore` | Show source tables, columns, event names and fields |
| `just sql` | Open the local SQL shell; exit with `\q` |
| `just dashboard` | Start the dashboard at http://localhost:3000 (needs Node.js 20+); Ctrl+C stops it. See [frontend/README.md](frontend/README.md) |
| `just reset` | Delete generated rows and run history; **disposable local databases only** |

See [COMMANDS.md](COMMANDS.md) for **sample terminal outputs**. The runbook does not duplicate them.

## Understanding the results

### How a client connection ended (`end_reason`)

Checked in this order; the first that applies wins. Times are in `backend/pipeline/rules.py`.

| `end_reason` | Meaning |
|---|---|
| `no_end_recorded` | No `client_disconnected` was ever recorded for it |
| `host_left` | The host disconnected or the session ended within 5 s of the client's final disconnect. Not a client failure |
| `error` | The client logged a real error (not noise) in the 60 s before its final disconnect; `cause` = that error's category |
| `network_lost` | The server's `ws_error` at the end says i/o timeout or connection reset |
| `client_vanished` | The server's `ws_error` at the end says `close 1006`: the tab or app went away without closing |
| `server_closed` | The server's `ws_error` at the end says it closed the socket itself |
| `client_closed` | None of the above: the client closed normally (usually the user left) |

`video_at` is the client's `media.first_decode`; NULL = no video. `rejoin_of` = another client connection in the same session that ended up to 10 s before this one started (the client reconnecting under a new ID).

### Event categories and periods

`category` comes from `RULES` in `backend/pipeline/rules.py`. Three categories are never problems and are left out of patterns and end reasons: `ice_candidate_noise` (a STUN/TURN address failing while others work; no link to failure in the data), `socket_closed` and `socket_closed_abruptly` (the server logging a socket it already closed). `pipeline.connect.failure` and `pipeline.connection.dropped` are categorized by their cause (`host_not_ready`, `session_ended`, `join_rejected`, ...), so the same cause lands in one category whichever event carried it.

`period` says when the event happened: `before_video`, `during_video`, `after_end` (after the connection's final disconnect: the client noticing it is gone, never a failure of that connection), or `no_connection` (a client event sent before it had a connection ID, such as most pre-connect failures).

`pattern` = a connection's problem categories in first-seen order, up to its end, e.g. `ws_retry > ws_disconnected > ice_disconnected > webrtc_failed`. Identical patterns are the repeating problems; `just report` lists the most common.

## Investigate one connection

```sql
SELECT connection_id, session_id, started_at, video_at, ended_at, end_reason, cause, pattern, rejoin_of
FROM client_outcomes
WHERE end_reason = 'error'
ORDER BY started_at DESC LIMIT 20;

SELECT recorded_at, source, category, period, signature
FROM client_events
WHERE connection_id = 'REPLACE_WITH_REAL_CONNECTION_UUID'
ORDER BY recorded_at;

SELECT recorded_at, connection_id, source::STRING, coalesce(payload->>'event', event_type::STRING) AS event, payload->>'phase' AS phase, payload->>'stage' AS stage
FROM session_telemetry_events
WHERE session_id = 'REPLACE_WITH_REAL_SESSION_UUID'
ORDER BY recorded_at, id;
```

The last query shows the whole session (host and session events too), which is where `host_left` is visible.

## Troubleshooting

| Symptom | Check |
|---|---|
| `just` or `python3` missing | Install it in the terminal environment actually running `just` |
| `docker` not found or container unavailable | Check Docker Desktop WSL integration (or Linux Docker), then `docker ps` |
| Source table missing | Ensure the backup is imported into `gamearena_analytics` |
| `just check` shows `*_missing`, `*_extra` or `*_wrong` above 0 | Compare the affected raw events with `client_outcomes` / `client_events`; do not blindly reset |
| `just status` shows sessions not processed yet | Expected for sessions still open (not ready) and after a limited run; `just run` processes the ready ones |
| Uncategorized events in `just status` | A new kind of problem: see it with `just errors`, then add a line to `RULES` in `backend/pipeline/rules.py`, `just reclassify` and `just run` |
| Run fails | Inspect `just status`, credentials and database reachability |

Saved batches survive Ctrl+C. This implementation is intended to run as one pipeline instance at a time. Do not run `just reset` against a shared or production database.

## Deployment boundary

On Linux servers, run `python3 -m pipeline run` from `backend/` using secured database settings and a supervised process. The local Docker `just` SQL commands are developer tooling, **not** a production deployment configuration. The dashboard's Auth0 access controls are implemented; configure the tenant, approved users, HTTPS domain, and secured database connection before serving it to other people. See [frontend/README.md](frontend/README.md).
