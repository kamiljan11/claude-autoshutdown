"""The armed state must stay fresh for lid-guard when the poll interval exceeds its max age."""

from itertools import pairwise
from types import SimpleNamespace

import autoshutdown as app
from monitor import APP_STATE_MAX_AGE


class _Clock:
    """Fake monotonic clock that the fake wake event advances instead of sleeping."""

    def __init__(self) -> None:
        self.now = 0.0

    def wait(self, timeout: float) -> bool:
        self.now += timeout
        return False


def _publish_times(monkeypatch, delay: float, heartbeat: bool) -> list[float]:
    clock, times = _Clock(), []
    monkeypatch.setattr(app.time, "monotonic", lambda: clock.now)
    monkeypatch.setattr(app, "write_app_state", lambda **_: times.append(clock.now))
    fake = SimpleNamespace(armed=True, cfg={"action": "shutdown", "dry_run": False})
    thread = app.MonitorThread.__new__(app.MonitorThread)
    stop = SimpleNamespace(is_set=lambda: False)
    for name, value in (("app", fake), ("_wake", clock), ("_stop", stop)):
        monkeypatch.setattr(thread, name, value, raising=False)
    thread._wait_for_next_poll(delay, heartbeat=heartbeat)
    assert clock.now == delay
    return times


def test_long_poll_interval_never_lets_the_state_go_stale(monkeypatch):
    times = [0.0, *_publish_times(monkeypatch, 3600.0, heartbeat=True), 3600.0]
    assert max(b - a for a, b in pairwise(times)) < APP_STATE_MAX_AGE


def test_failed_scan_publishes_nothing(monkeypatch):
    assert _publish_times(monkeypatch, 3600.0, heartbeat=False) == []
