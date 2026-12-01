"""Shared logging and metrics code for the checkout and payment services."""

import json
import sys
import threading
import time
from collections import deque
from datetime import datetime, timezone

TRACE_HEADER = "X-Trace-Id"


def log(service, event, **fields):
    """Print one JSON log line to stdout."""
    record = {
        "ts": datetime.now(timezone.utc).isoformat(timespec="microseconds"),
        "service": service,
        "event": event,
    }
    record.update(fields)
    print(json.dumps(record), file=sys.stdout, flush=True)


class Metrics:
    """Counts requests and keeps latency samples.

    Totals cover the whole life of the process. The "recent" numbers cover
    the last RECENT_WINDOW requests, so they show change after a failure ends.
    """

    RECENT_WINDOW = 10

    def __init__(self):
        self.lock = threading.Lock()
        self.total = 0
        self.success = 0
        self.failure = 0
        self.timeouts = 0
        self.latencies_ms = []
        self.recent = deque(maxlen=self.RECENT_WINDOW)

    def record(self, ok, latency_ms, timeout=False):
        with self.lock:
            self.total += 1
            if ok:
                self.success += 1
            else:
                self.failure += 1
            if timeout:
                self.timeouts += 1
            self.latencies_ms.append(latency_ms)
            self.recent.append((ok, latency_ms))

    @staticmethod
    def _percentile(values, pct):
        if not values:
            return 0.0
        ordered = sorted(values)
        index = min(len(ordered) - 1, int(round(pct / 100 * (len(ordered) - 1))))
        return round(ordered[index], 1)

    def snapshot(self):
        with self.lock:
            recent_lat = [lat for _, lat in self.recent]
            recent_fail = sum(1 for ok, _ in self.recent if not ok)
            return {
                "requests_total": self.total,
                "requests_success": self.success,
                "requests_failure": self.failure,
                "requests_timeout": self.timeouts,
                "error_rate_total": round(self.failure / self.total, 3) if self.total else 0.0,
                "latency_ms_avg": round(sum(self.latencies_ms) / len(self.latencies_ms), 1)
                if self.latencies_ms else 0.0,
                "latency_ms_p95": self._percentile(self.latencies_ms, 95),
                "latency_ms_max": round(max(self.latencies_ms), 1) if self.latencies_ms else 0.0,
                "recent_window_size": len(self.recent),
                "recent_error_rate": round(recent_fail / len(self.recent), 3) if self.recent else 0.0,
                "recent_latency_ms_avg": round(sum(recent_lat) / len(recent_lat), 1)
                if recent_lat else 0.0,
            }


def now_ms():
    return time.perf_counter() * 1000
