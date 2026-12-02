# test_database.py: runs the real pipeline SQL (setup.sql, read.py, store.py, check.sql) round after round on a throwaway database.
# Skipped unless TEST_DATABASE_URL is set; refuses any database whose name does not end in _test, because it drops and creates tables.
#   TEST_DATABASE_URL=postgresql://postgres@127.0.0.1:5432/pipeline_test python -m unittest tests.test_database
# Works on PostgreSQL and CockroachDB (e.g. postgresql://root@127.0.0.1:26258/pipeline_test?sslmode=disable on a separate test node).

import json
import os
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import psycopg

from pipeline import __main__ as pipeline
from pipeline import store

URL = os.environ.get("TEST_DATABASE_URL")
SETUP = Path(__file__).resolve().parents[1] / "sql" / "setup.sql"
CHECK = Path(__file__).resolve().parents[1] / "sql" / "check.sql"
T0 = datetime(2026, 10, 17, 6, 0, tzinfo=timezone.utc)

EVENTS_TABLE = """
CREATE TABLE session_telemetry_events (
    id UUID PRIMARY KEY, session_id UUID, connection_id UUID, connection_role TEXT, source TEXT,
    event_type TEXT, level TEXT, message TEXT, payload JSONB, recorded_at TIMESTAMPTZ NOT NULL
)
"""


def statements(path, stop_at=None):                          # The SQL statements of a file, up to the comment line starting with stop_at
    text = path.read_text()
    if stop_at:
        text = text.split(stop_at)[0]
    lines = [line for line in text.splitlines() if not line.lstrip().startswith("--")]
    return [part.strip() for part in "\n".join(lines).split(";") if part.strip()]


@unittest.skipUnless(URL, "set TEST_DATABASE_URL to a throwaway database whose name ends in _test")
class Pipeline(unittest.TestCase):
    def setUp(self):
        self.conn = psycopg.connect(URL)
        name = self.conn.execute("SELECT current_database()::TEXT").fetchone()[0]
        if not name.endswith("_test"):
            self.conn.close()
            self.fail(f"refusing to run on database {name!r}: its name must end in _test")
        for table in ("session_telemetry_events", "client_events", "client_outcomes", "processed_sessions", "pipeline_runs"):
            self.conn.execute(f"DROP TABLE IF EXISTS {table}")
        self.conn.execute(EVENTS_TABLE)
        for sql in statements(SETUP, stop_at="-- session_facts"):
            self.conn.execute(sql)
        self.conn.commit()

    def tearDown(self):
        self.conn.close()

    def add(self, session, minutes, event, connection=None, role="client", source="system", level="info", **payload):
        custom = "." in event
        self.conn.execute(
            "INSERT INTO session_telemetry_events VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (uuid.uuid4(), session, connection, role if connection or source == "client" else None, source,
             "custom" if custom else event, level, payload.pop("message", event),
             json.dumps({"event": event, **payload} if custom else payload), T0 + timedelta(minutes=minutes)))

    def played(self, session, client, start):              # client connects, video starts
        self.add(session, start, "client_connected", client)
        self.add(session, start + 0.02, "ice.gathering.complete", client, source="client")
        self.add(session, start + 0.03, "media.first_decode", client, source="client")
        self.add(session, start + 0.04, "pipeline.connect.success", client, source="client")

    def round(self):
        run_id = store.start_run(self.conn)
        total = pipeline.classify_ready_sessions(self.conn, run_id, None)
        store.finish_run(self.conn, run_id, "ok")
        self.conn.commit()
        return total

    def outcome(self, client):
        return self.conn.execute("SELECT end_reason, cause, pattern, video_at IS NOT NULL FROM client_outcomes WHERE connection_id = %s",
                                 (client,)).fetchone()

    def checks_are_zero(self):                               # Runs check.sql and asserts every *_missing / *_extra / *_wrong is 0
        for sql in statements(CHECK):
            cursor = self.conn.execute(sql)
            names = [column.name for column in cursor.description]
            for row in cursor.fetchall():
                for name, value in zip(names, row):
                    if name.endswith(("_missing", "_extra", "_wrong")):
                        self.assertEqual(value, 0, f"check.sql: {name}")

    def test_rounds(self):
        host_left, inactive, settling, live = (uuid.uuid4() for _ in range(4))
        a, b, c, d, rejoin = (uuid.uuid4() for _ in range(5))

        # Ended long ago: the host left, the client's peer failed after the end.
        self.add(host_left, 0, "session_started")
        self.add(host_left, 0, "host_connected", uuid.uuid4(), role="host")
        self.played(host_left, a, 0.1)
        self.add(host_left, 60, "client_disconnected", a)
        self.add(host_left, 60.001, "host_disconnected", uuid.uuid4(), role="host")
        self.add(host_left, 60.1, "session_ended")
        self.add(host_left, 60.2, "webrtc.connection.state", a, source="client", level="error", state="failed")

        # Never sent session_ended, quiet for hours: closed as inactive. One client error with no connection ID, then a rejoin.
        self.add(inactive, 5, "pipeline.connect.failure", source="client", level="error", code="500",
                 reason="WebSocket initialization failed: Host not ready: no active connection after 30s")
        self.played(inactive, b, 6)
        self.add(inactive, 10, "client_disconnected", b)
        self.add(inactive, 10.001, "ws_error", b, level="warn",
                 message="client websocket read failed: read tcp4 10.1.3.68:8080->10.1.4.5:43008: i/o timeout")
        self.add(inactive, 10.05, "client_connected", rejoin)
        self.add(inactive, 11, "client_disconnected", rejoin)

        # Ended 5 minutes before the newest event: not settled yet.
        self.played(settling, c, 290)
        self.add(settling, 294, "client_disconnected", c)
        self.add(settling, 294.5, "session_ended")

        # Still going: newest event in the data.
        self.played(live, d, 295)
        self.add(live, 299.5, "media.decode.error", d, source="client", level="error", code="415",
                 reason="Decode error: host might be sending different codec stream")
        self.conn.commit()

        self.assertEqual(self.round(), 2)                    # host_left and inactive; settling and live are not ready
        self.assertEqual(self.outcome(a), ("host_left", None, "", True))
        self.assertEqual(self.outcome(b), ("network_lost", None, "", True))
        self.assertEqual(self.conn.execute("SELECT rejoin_of FROM client_outcomes WHERE connection_id = %s", (rejoin,)).fetchone(), (b,))
        periods = dict(self.conn.execute("SELECT category, period FROM client_events").fetchall())
        self.assertEqual(periods["webrtc_failed"], "after_end")
        self.assertEqual(periods["host_not_ready"], "no_connection")
        self.assertEqual(periods["network_timeout"], "after_end")
        self.checks_are_zero()

        self.assertEqual(self.round(), 0)                    # nothing new: nothing processed, nothing duplicated

        self.add(host_left, 61, "ws.reconnect.attempt", a, source="client", level="warn")    # a late event: the session is processed again
        self.add(live, 400, "client_disconnected", d)        # time moves on: settling is now settled, live is still open
        self.add(live, 400.1, "session_ended")
        self.conn.commit()
        self.assertEqual(self.round(), 2)                    # host_left (changed) and settling
        self.assertEqual(self.conn.execute("SELECT count(*) FROM client_events WHERE connection_id = %s", (a,)).fetchone()[0], 2)
        self.assertEqual(self.outcome(c), ("client_closed", None, "", True))
        self.checks_are_zero()


if __name__ == "__main__":
    unittest.main()
