"""Security events: one line in the service log, and one row in a private append-only file.

The rows live in STATE_DIR/audit/YYYY-MM.jsonl, a file per month. The app only appends to
them and removes a month after KEEP_MONTHS. Never pass a secret, message or typed text here.
"""

import json
import logging
import os
import re
import time
from collections.abc import Callable
from pathlib import Path

logger = logging.getLogger("uvicorn.error")
KEEP_MONTHS = 13
MONTH = re.compile(r"(\d{4})-(\d{2})\.jsonl")
# Set by the server and the operator commands: returns the private directory.
state_dir: Callable[[], Path] | None = None


def record(action, outcome, target="auth", actor="owner", client="-", level=logging.INFO):
    now = int(time.time())
    logger.log(
        level,
        "ts=%d actor=%s action=%s target=%s outcome=%s client=%s",
        now, actor, action, target, outcome, client,
    )
    # Anyone can repeat these without limit; the service log has them.
    if outcome in ("throttled", "rejected"):
        return
    try:
        folder = state_dir() if state_dir else None
        if folder and folder.is_dir():
            append(folder / "audit", now, dict(
                ts=now, actor=actor, action=action, target=target, outcome=outcome, client=client))
    except OSError as exc:
        # Signing in and out must keep working on a full disk.
        logger.error("Audit row not stored: %s", type(exc).__name__)


def append(folder, now, row):
    folder.mkdir(mode=0o700, exist_ok=True)
    moment = time.gmtime(now)
    path = folder / time.strftime("%Y-%m.jsonl", moment)
    if not path.exists():
        prune(folder, moment.tm_year * 12 + moment.tm_mon)
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        os.write(fd, (json.dumps(row) + "\n").encode())
    finally:
        os.close(fd)


def prune(folder, month):
    for file in folder.iterdir():
        name = MONTH.fullmatch(file.name)
        if name and month - (int(name[1]) * 12 + int(name[2])) > KEEP_MONTHS:
            file.unlink()
