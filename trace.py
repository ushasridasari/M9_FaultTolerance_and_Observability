"""Print every log line for one trace ID from both services, in time order.

Usage: python3 trace.py <trace_id> [log files...]
"""

import json
import sys

trace_id = sys.argv[1]
files = sys.argv[2:] or ["logs/checkout.log", "logs/payment.log"]

lines = []
for path in files:
    with open(path) as handle:
        for raw in handle:
            try:
                record = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if record.get("trace_id") == trace_id:
                lines.append(record)

# Two services can log in the same millisecond. When timestamps tie, use the
# order in which the events happen during one request.
EVENT_ORDER = {
    ("checkout", "request_received"): 0,
    ("checkout", "payment_call_started"): 1,
    ("payment", "request_received"): 2,
    ("payment", "injected_delay"): 3,
    ("payment", "request_completed"): 4,
    ("payment", "response_not_delivered"): 5,
    ("checkout", "payment_timeout"): 6,
    ("checkout", "payment_error"): 6,
    ("checkout", "request_completed"): 7,
}
lines.sort(key=lambda r: (r["ts"], EVENT_ORDER.get((r["service"], r["event"]), 9)))
for record in lines:
    extra = {k: v for k, v in record.items()
             if k not in ("ts", "service", "event", "trace_id")}
    print(f'{record["ts"][11:23]}  {record["service"]:<8}  {record["event"]:<22}  {json.dumps(extra)}')
print(f"{len(lines)} log lines for trace {trace_id}")
