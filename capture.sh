#!/usr/bin/env bash
# Starts both services, runs the three test phases, traces one good and one
# failed request, saves everything to evidence/, then stops the services.
set -u
cd "$(dirname "$0")"
mkdir -p logs evidence
rm -f logs/*.log

python3 payment_service.py > logs/payment.log 2>&1 &
PAY_PID=$!
python3 checkout_service.py > logs/checkout.log 2>&1 &
CHK_PID=$!
trap 'kill $PAY_PID $CHK_PID 2>/dev/null' EXIT
sleep 1

./demo.sh | tee evidence/demo_output.txt
sleep 2   # the last delayed payment finishes 1 second after checkout gives up

ok_id=$(grep -m1 '"request_completed"' logs/checkout.log | python3 -c 'import json,sys; print(json.loads(sys.stdin.read())["trace_id"])')
bad_id=$(grep -m1 '"payment_timeout"' logs/checkout.log | python3 -c 'import json,sys; print(json.loads(sys.stdin.read())["trace_id"])')
{
  echo "\$ python3 trace.py $ok_id   # successful request"
  python3 trace.py "$ok_id"
  echo
  echo "\$ python3 trace.py $bad_id   # timed-out request"
  python3 trace.py "$bad_id"
  echo
  echo "\$ grep ERROR logs/checkout.log"
  grep ERROR logs/checkout.log
} | tee evidence/trace_output.txt

cp logs/checkout.log logs/payment.log evidence/
echo
echo "Saved: evidence/demo_output.txt, evidence/trace_output.txt, evidence/checkout.log, evidence/payment.log"
