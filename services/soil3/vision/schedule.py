"""Run once per minute in a dedicated observer process on Linux."""
import json
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from services.soil3.vision import capture_and_analyze_once

CST = timezone(timedelta(hours=8))


def due(now, events):
    if now.utcoffset() is None:
        raise ValueError("timezone required")
    local = now.astimezone(CST)
    if not 8 <= local.hour < 18:
        return []
    keys = []
    if local.hour in (8, 12, 16) and local.minute < 10:
        keys.append(local.strftime("fixed/%Y%m%d%H"))
    offsets = {"pre_pump": (0,), "water_confirmed": (2, 6), "boundary": (0,)}
    for event in events:
        kind = event["kind"]
        start = datetime.fromisoformat(event["at"])
        if start.utcoffset() is None or not event["id"]:
            raise ValueError("timestamp with offset and stable event ID required")
        age = now - start
        for hours in offsets[kind]:
            delay = (age - timedelta(hours=hours)).total_seconds()
            if 0 <= delay < (60 if kind == "pre_pump" else 600):
                keys.append(f"{kind}/{event['id']}/{hours}")
    return keys


def tick(db, now, events, capture=capture_and_analyze_once):
    keys = due(now, events)
    if not keys:
        return "idle"
    # Serialize only dedicated observers. Never lock a control database.
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS seen (key TEXT PRIMARY KEY, ts REAL)")
        stamp = now.timestamp()
        db.execute("DELETE FROM seen WHERE ts < ?", (stamp - 86400,))
        pending = set(keys) - {row[0] for row in db.execute("SELECT key FROM seen")}
        if not pending:
            return "duplicate"
        last = db.execute("SELECT MAX(ts) FROM seen").fetchone()[0]
        if last is not None and stamp - last < 600:
            return "cooldown"
        status = capture().status
        if status == "success":
            db.executemany("INSERT INTO seen VALUES (?, ?)", [(k, stamp) for k in pending])
        return status


if __name__ == "__main__":
    events = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8")) if len(sys.argv) > 2 else []
    result = tick(sqlite3.connect(sys.argv[1], timeout=0), datetime.now(CST), events)
    print(result)
    sys.exit(0 if result in ("idle", "duplicate", "cooldown", "success") else 1)
