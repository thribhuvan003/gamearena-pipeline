# __main__.py: the start of the program; functions in the order they run: main -> run_command -> run_one_round -> classify_ready_sessions (then the facts refresh), or main -> status_command, or main -> facts_command.

import argparse
import time

import psycopg

from pipeline import classify
from pipeline import config
from pipeline import db
from pipeline import read
from pipeline import show
from pipeline import store


def main():                                                  # Reads the command (run, status or facts). Called when you type python -m pipeline
    parser = argparse.ArgumentParser(prog="python -m pipeline", description="Classify GameArena client connections and their warn/error events.")
    commands = parser.add_subparsers(dest="command", required=True)

    run_parser = commands.add_parser("run", help="classify sessions that are ready")
    run_parser.add_argument("--once", action="store_true", help="classify what is waiting, then exit")
    run_parser.add_argument("--limit", type=int, help="classify at most N sessions, then exit")

    commands.add_parser("status", help="show totals and the last runs; changes nothing")

    facts_parser = commands.add_parser("facts", help="refresh session_facts and error_events for sessions with new events")
    facts_parser.add_argument("--all", action="store_true", help="recount every session (a full rebuild)")

    args = parser.parse_args()

    if args.command == "run" and args.limit is not None and args.limit < 1:
        parser.error("--limit must be 1 or more")

    if args.command == "run":
        run_command(args)
    elif args.command == "facts":
        facts_command(args)
    else:
        status_command()


def run_command(args):                                       # Runs one round, or a round every WAIT_SECONDS until Ctrl+C
    print(f"Pipeline started: database {config.DB_NAME} on {config.DB_HOST}:{config.DB_PORT}, batch size {config.BATCH_SIZE}")
    once = args.once or args.limit is not None

    try:
        while True:
            try:
                with db.connect() as conn:
                    total = run_one_round(conn, args.limit)

                print(f"Done. {total} sessions classified this round")

            except psycopg.OperationalError as error:
                if once:
                    raise

                print(f"Database not reachable, will try again: {error}")

            if once:
                break

            print(f"Waiting {config.WAIT_SECONDS} s for new sessions (Ctrl+C to stop)")
            time.sleep(config.WAIT_SECONDS)

    except KeyboardInterrupt:
        print("Stopped with Ctrl+C. Saved batches are kept; an unfinished batch was not saved.")

    print("Pipeline stopped")


def run_one_round(conn, limit):                              # Runs one round and records it in pipeline_runs
    run_id = store.start_run(conn)
    conn.commit()

    try:
        total = classify_ready_sessions(conn, run_id, limit)
        refreshed = store.refresh_facts(conn)
        print(f"Refreshed facts for {refreshed} sessions with new events")
    except BaseException as error:
        conn.rollback()
        store.finish_run(conn, run_id, "failed", f"{type(error).__name__}: {error}")
        conn.commit()
        raise

    store.finish_run(conn, run_id, "ok")
    conn.commit()
    return total


def classify_ready_sessions(conn, run_id, limit):            # Finds the ready sessions once, then per batch: read their events, classify, save. Returns how many sessions
    ready = read.ready_sessions(conn, limit)

    for start in range(0, len(ready), config.BATCH_SIZE):
        batch = ready[start:start + config.BATCH_SIZE]
        events = read.session_events(conn, [session_id for session_id, _, _ in batch])
        client_events, outcomes = [], []
        for session_id, _, _ in batch:
            session_client_events, session_outcomes = classify.classify_session(events[session_id])
            client_events += session_client_events
            outcomes += session_outcomes

        store.save_sessions(conn, batch, client_events, outcomes, run_id)
        conn.commit()
        print(f"Saved {len(batch)} sessions: {len(outcomes)} client connections, {len(client_events)} client warn/error events "
              f"(total {start + len(batch)} of {len(ready)})")

    return len(ready)


def facts_command(args):                                     # Refreshes session_facts and error_events once (every session with --all). Called by main for python -m pipeline facts
    with db.connect() as conn:
        refreshed = store.refresh_facts(conn, everything=args.all)
    print(f"Refreshed facts for {refreshed} sessions")


def status_command():                                        # Prints the processing status
    with db.connect() as conn:
        show.show_status(conn)


if __name__ == "__main__":
    main()
