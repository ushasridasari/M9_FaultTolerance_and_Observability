#!/usr/bin/env bash
# Runs the three test phases: normal, failure (delay > timeout), recovery.
# Both services must already be running (see README).
set -u
CHECKOUT=http://127.0.0.1:8000
PAYMENT=http://127.0.0.1:8001

send() {
  for i in $(seq 1 "$1"); do
    curl -s -X POST "$CHECKOUT/checkout" -H 'Content-Type: application/json' \
      -d "{\"order_id\": \"$2-$i\", \"amount\": 19.99}" \
      -w '  http=%{http_code} time=%{time_total}s\n'
  done
}

metrics() {
  echo "--- checkout /metrics"; curl -s "$CHECKOUT/metrics"; echo
  echo "--- payment /metrics";  curl -s "$PAYMENT/metrics"; echo
}

echo "===== PHASE 1: normal traffic ====="
send 5 ok
metrics

echo
echo "===== PHASE 2: inject 3s payment delay (checkout timeout is 2s) ====="
curl -s -X POST "$PAYMENT/admin/delay" -d '{"seconds": 3}'; echo
send 5 slow
echo "--- checkout /health after the timeouts"; curl -s "$CHECKOUT/health"; echo
metrics

echo
echo "===== PHASE 3: remove the delay ====="
curl -s -X POST "$PAYMENT/admin/delay" -d '{"seconds": 0}'; echo
send 10 recovered
metrics
