# config.py: every setting in one place, read from the computer's environment, with this laptop's values as defaults.

import os

DB_HOST = os.environ.get("DB_HOST", "127.0.0.1")
DB_PORT = int(os.environ.get("DB_PORT", "26257"))
DB_NAME = os.environ.get("DB_NAME", "gamearena_analytics")
DB_USER = os.environ.get("DB_USER", "root")
DB_PASSWORD = os.environ.get("DB_PASSWORD")
DB_SSLMODE = os.environ.get("DB_SSLMODE", "disable")

BATCH_SIZE = int(os.environ.get("BATCH_SIZE", "200"))
WAIT_SECONDS = int(os.environ.get("WAIT_SECONDS", "30"))

# When a session is ready to classify, in data time (the newest recorded event): ended and quiet for SETTLE_MINUTES,
# or quiet for INACTIVE_HOURS without ever sending session_ended. LOOKBACK_HOURS bounds how far back each round looks.
SETTLE_MINUTES = int(os.environ.get("SETTLE_MINUTES", "10"))
INACTIVE_HOURS = int(os.environ.get("INACTIVE_HOURS", "2"))
LOOKBACK_HOURS = int(os.environ.get("LOOKBACK_HOURS", "24"))

if BATCH_SIZE < 1 or WAIT_SECONDS < 1:
    raise SystemExit("BATCH_SIZE and WAIT_SECONDS must be 1 or more")
if SETTLE_MINUTES < 0 or INACTIVE_HOURS < 1 or LOOKBACK_HOURS <= INACTIVE_HOURS:
    raise SystemExit("SETTLE_MINUTES must be 0 or more, INACTIVE_HOURS 1 or more, and LOOKBACK_HOURS more than INACTIVE_HOURS")
