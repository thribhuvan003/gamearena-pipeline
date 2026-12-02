# justfile: every command for the backend (pipeline + SQL) and the frontend (dashboard), on Linux and Windows. See RUNBOOK.md.

set windows-shell := ["cmd.exe", "/C"]

python := if os_family() == "windows" { "python" } else { "python3" }

db := "docker exec -i cockroachdb ./cockroach sql --insecure -d gamearena_analytics --format=table"

# List the commands
default:
    @just --list

# Create the pipeline's tables if missing (never touches the raw telemetry or the stats table)
setup:
    {{db}} < backend/sql/setup.sql

# Classify the sessions that are ready (just run 20 = at most 20)
run n="":
    cd backend && {{python}} -m pipeline run --once {{ if n == "" { "" } else { "--limit " + n } }}

# Run continuously until Ctrl+C
live:
    cd backend && {{python}} -m pipeline run

# Refresh session_facts and error_events (just facts all = recount every session)
facts mode="":
    cd backend && {{python}} -m pipeline facts {{ if mode == "all" { "--all" } else { "" } }}

# After changing pipeline/rules.py: mark every session as not processed, so the next just run classifies all of them again with the new rules
reclassify:
    {{db}} -e "DELETE FROM processed_sessions WHERE true;"

# Show processing status
status:
    cd backend && {{python}} -m pipeline status

# Recompute the results in plain SQL and compare (every *_missing / *_extra / *_wrong must be 0)
check:
    {{db}} < backend/sql/check.sql

# Client connections: video or not, how they ended, error causes, patterns, rejoins
report:
    {{db}} < backend/sql/report.sql

# Client connections per day
trends:
    {{db}} < backend/sql/trends.sql

# Every client warn/error signature by category and when it happened (uncategorized first)
errors:
    {{db}} < backend/sql/errors.sql

# How complete the data is and what each result rests on (counts only; needs gamearena_source)
profile:
    {{db}} < backend/sql/profile.sql

# Check the rules on real timelines (no database needed; set TEST_DATABASE_URL to a *_test database to also run the SQL end to end)
test:
    cd backend && {{python}} -m unittest discover -s tests

# Preview ten rows from each generated table
tables:
    {{db}} < backend/sql/tables.sql

# Inspect the raw data (tables, columns, event names)
explore:
    {{db}} < backend/sql/explore.sql

# Open the SQL shell (\q to leave)
sql:
    docker exec -it cockroachdb ./cockroach sql --insecure -d gamearena_analytics

# Start the dashboard at http://localhost:3000 (Ctrl+C stops it)
dashboard:
    cd frontend && npm install && npm run dev

# Clear the generated tables (raw telemetry is not touched)
[confirm("Delete every row in client_events, client_outcomes, processed_sessions, pipeline_runs, session_facts and error_events?")]
reset:
    {{db}} -e "DELETE FROM client_events WHERE true; DELETE FROM client_outcomes WHERE true; DELETE FROM processed_sessions WHERE true; DELETE FROM pipeline_runs WHERE true; DELETE FROM session_facts WHERE true; DELETE FROM error_events WHERE true;"
