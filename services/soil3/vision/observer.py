"""Read-only soil3 observer. Never called from the watering process."""
import csv
import json
import logging
import os
import re
import sqlite3
import time
from datetime import datetime
from pathlib import Path

from .schedule import CST, tick


def tail(path, size):
    with path.open("rb") as stream:
        length = stream.seek(0, os.SEEK_END)
        stream.seek(max(0, length - size))
        if length > size:
            stream.readline()
        return stream.read().decode("utf-8", errors="replace").splitlines()


def event(kind, at):
    return dict(kind=kind, id=at.isoformat(), at=at.isoformat())


def intent(lines, now):
    for line in reversed(lines):
        if "decision_brain:" not in line:
            continue
        if "准备下发灌溉指令" in line or "水泵保持静默" in line:
            break
        if "emergency graded pulse:" in line or re.search(
            r"\[StyleExperiment\].* water=[1-9]\d*(?:\.\d+)?s", line
        ):
            at = datetime.strptime(line[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=CST)
            if 0 <= (now - at).total_seconds() < 10:
                return [event("pre_pump", at)]
            break
    return []


def readings(lines):
    for row in csv.reader(lines):
        try:
            at = datetime.strptime(row[0], "%Y/%m/%d %H:%M:%S").replace(tzinfo=CST)
            humidity = float(row[3])
            watered = row[5] == "1" and float(row[7]) > 0
        except (ValueError, IndexError):
            continue
        if 0 <= humidity <= 100:
            yield at, humidity, watered


def telemetry(rows, limits, now):
    events = []
    previous = None
    for at, humidity, watered in rows:
        if at > now:
            continue
        if watered:
            events.append(event("water_confirmed", at))
        if limits:
            low, high = limits
            side = "low" if humidity <= low + 1 else "high" if humidity >= high - 1 else "mid"
            if previous is not None and side != previous and side != "mid":
                events.append(event("boundary", at))
            previous = side
    return events


def limits_from(path, now):
    state = json.loads(path.read_text(encoding="utf-8"))
    at = datetime.fromisoformat(state["observed_at"].replace("Z", "+00:00"))
    if state["device_code"] != "soil3" or not 0 <= (now - at).total_seconds() < 1200:
        return None
    low, high = state["safety"]["target_low"], state["safety"]["field_capacity"]
    if 0 < low < high <= 100:
        return low, high
    return None


def observe(root, db):
    log = root / "logs/soil3/phase3/irrigation_system.log"
    state = root / "runtime/instances/soil3/agent_chain/state/latest.json"
    source = root / "data/soil3/soil3.csv"
    next_poll = retry = 0
    events = []
    while True:
        now = datetime.now(CST)
        if not 8 <= now.hour < 18:
            time.sleep(15)
            continue
        if time.monotonic() < retry:
            time.sleep(1)
            continue
        if time.monotonic() >= next_poll:
            next_poll = time.monotonic() + 30
            try:
                limits = limits_from(state, now)
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                logging.warning("state unavailable")
                limits = None
            try:
                events = telemetry(readings(tail(source, 65536)), limits, now)
            except OSError:
                logging.warning("telemetry unavailable")
                events = []
        try:
            before = intent(tail(log, 8192), now)
        except (OSError, ValueError):
            before = []
            if now.second == 0:
                logging.warning("intent log unavailable")
        status = tick(db, now, before + events)
        if status not in ("idle", "duplicate", "cooldown"):
            logging.warning("vision status=%s", status)
            if status != "success":
                retry = time.monotonic() + 120
        time.sleep(1)


if __name__ == "__main__":
    observe(Path("/root/water"), sqlite3.connect(Path(os.environ["STATE_DIRECTORY"]) / "schedule.db"))
