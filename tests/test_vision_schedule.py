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

from services.soil3.vision.observer import intent, limits_from, readings, telemetry


def test_real_formats(tmp_path):
    import json
    now = datetime(2026, 12, 19, 13, 1, 24, tzinfo=CST)
    log = ["2026-12-19 13:01:24 [CRITICAL] decision_brain: [Brain] emergency graded pulse: severity=mild"]
    assert intent(log, now)
    assert not intent(log, now + timedelta(seconds=10))
    assert not intent(log + ["decision_brain: 准备下发灌溉指令"], now)
    state = tmp_path / "latest.json"
    state.write_text(json.dumps(dict(device_code="soil3", observed_at=now.isoformat(),
                                     safety=dict(target_low=32, field_capacity=45))))
    assert limits_from(state, now) == (32, 45)
    assert limits_from(state, now + timedelta(hours=1)) is None
    lines = ["bad", "2026/12/19 12:45:00,id,19,36,320,0,400,0",
             "2026/12/19 12:50:00,id,19,33,320,0,400,0",
             "2026/12/19 12:55:00,id,19,32,320,0,400,0",
             "2026/12/19 13:00:00,id,19,44,320,1,400,6"]
    events = telemetry(readings(lines), (32, 45), now)
    assert [e["kind"] for e in events] == ["boundary", "water_confirmed", "boundary"]
    assert len(telemetry(readings(lines), None, now)) == 1
