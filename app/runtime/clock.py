from datetime import UTC, datetime
from threading import Lock


def _utc_text(value):
    return value.astimezone(UTC).isoformat(timespec='microseconds').replace('+00:00', 'Z')


class SystemClock:
    def now(self):
        return _utc_text(datetime.now(UTC))


class FixtureClock:
    def __init__(self, instant=None):
        self._lock = Lock()
        self._instant = instant if instant is not None else datetime(2025, 5, 12, 1, 0, tzinfo=UTC)
        if self._instant.utcoffset() is None:
            raise ValueError('夹具时刻须指定时区')

    def now(self):
        with self._lock:
            return _utc_text(self._instant)

    def advance(self, delta):
        with self._lock:
            self._instant += delta
