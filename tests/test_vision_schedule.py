import sqlite3
from datetime import datetime, timedelta
from unittest.mock import Mock

from services.soil3.vision.schedule import CST, due, tick


def test_schedule():
    day = datetime(2026, 12, 19, tzinfo=CST)
    assert [h for h in range(24) if due(day.replace(hour=h), [])] == [8, 12, 16]
    start = day.replace(hour=9)
    event = dict(kind="water_confirmed", id="one", at=start.isoformat())
    assert [h for h in (0, 1, 2, 6, 10) if due(start + timedelta(hours=h), [event])] == [2, 6]
    for kind in ("pre_pump", "boundary"):
        event["kind"] = kind
        assert due(start, [event])
        assert not due(start - timedelta(seconds=1), [event])
        assert not due(start + timedelta(minutes=11), [event])
        assert not due(day, [dict(event, at=day.isoformat())])


def test_retry_and_dedup():
    db = sqlite3.connect(":memory:")
    capture = Mock()
    now = datetime(2026, 12, 19, 8, tzinfo=CST)
    capture.return_value.status = "analysis_failed"
    assert tick(db, now, [], capture) == "analysis_failed"
    capture.return_value.status = "success"
    assert tick(db, now, [], capture) == "success"
    assert tick(db, now, [], capture) == "duplicate"
    event = dict(kind="boundary", id="b", at=now.isoformat())
    assert tick(db, now, [event], capture) == "cooldown"
    assert capture.call_count == 2
