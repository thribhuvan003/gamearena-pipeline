# Command output examples

The numbers below are what the pipeline should produce on the **2026-11-03 telemetry backup** (data up to 2026-10-17 08:44:56 UTC). They were worked out in SQL from the raw events with the same rules before the first run, so a run on that backup should match them exactly. On other data the numbers differ; the shape doesn't.

## Setup and processing

`just setup` creates the pipeline's tables if missing. It does not import telemetry and never touches the stats table.

```text
$ just run
Pipeline started: database gamearena_analytics on 127.0.0.1:26257, batch size 200
Saved 200 sessions: ... client connections, ... client warn/error events (total 200 sessions)
...
Done. 6536 sessions classified this round
Pipeline stopped
```

6,536 of the 6,546 sessions are ready. The other 10 were still open when the backup was taken (no `session_ended` and active in the last 2 hours, or ended less than 10 minutes before the newest event), so they wait.

`just live` keeps classifying sessions as they become ready; Ctrl+C stops it. `just status`:

```text
Client connections (video, how it ended):
  video     client_closed    4,056
  video     host_left        2,638
  video     client_vanished  331
  video     error            204
  video     network_lost     167
  video     server_closed    150
  video     no_end_recorded  8
  no video  error            867
  no video  client_closed    682
  no video  host_left        542
  no video  server_closed    94
  no video  client_vanished  82
  no video  network_lost     39
  no video  no_end_recorded  2
Uncategorized client warn/error events: 0 (0 different signatures)
Sessions processed: 6,536; not processed yet (still open, or new events since): 10
```

9,862 client connections: 7,554 with video, 2,308 without. Of the connections with video, 6,694 (89%) ended normally (`client_closed` or `host_left`).

## Validation: `just check`

Every `*_missing`, `*_extra` and `*_wrong` must be 0. The fourth result lists uncategorized signatures (empty on this backup: every warn/error signature in it has a rule).

```text
client_connections | outcomes_missing | outcomes_extra | video_wrong | ended_wrong | no_end_wrong | host_left_wrong
              9862 |                0 |              0 |           0 |           0 |            0 |               0

client_problem_events | events_missing | events_extra | after_end_wrong | no_connection_wrong
                46693 |              0 |            0 |               0 |                   0

processed_sessions | stale_sessions
              6536 |              0
```

## `just report`

1. Client connections by video and `end_reason` (the same numbers as `just status`, with the percent of each group).
2. Connections that ended by an error, by `cause` (the error's category).
3. The 20 most common problem patterns, e.g. `ws_retry > ws_disconnected > ice_disconnected > webrtc_failed`.
4. Rejoins: connections that started within 10 s of another one in the same session ending.

## Other commands

`just errors` lists every client warn/error signature with its category and how many happened before video, during video, after the end, or with no connection; uncategorized first. `just trends` is client connections per day. `just tables` shows ten rows of each table the pipeline writes. `just reclassify` (after changing `backend/pipeline/rules.py`) makes the next `just run` classify every session again. `just explore` shows the source schema; `just sql` opens a SQL shell (`\q` to leave). `just reset` deletes the pipeline's rows and is for **disposable local databases** only. See [RUNBOOK.md](RUNBOOK.md) for installation and troubleshooting.
