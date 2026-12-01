# Module 9: fault tolerance and observability

This project has two Python services. The checkout service calls the payment service for each order. Both services write JSON logs, count successes and failures, measure latency, and pass one trace ID between them in the `X-Trace-Id` header.

The code uses only the Python standard library, so there is nothing to install.

## Files

| File | Purpose |
| --- | --- |
| `checkout_service.py` | Checkout service on port 8000. It calls the payment service with a 2 second timeout. |
| `payment_service.py` | Payment service on port 8001. `POST /admin/delay` adds or removes an artificial delay. |
| `observability.py` | JSON logger and metrics counters that both services import. |
| `demo.sh` | Sends traffic in three phases: normal, failure, and recovery. The services must already be running. |
| `capture.sh` | Starts both services, runs `demo.sh`, traces one good and one failed order, and saves the output to `evidence/`. |
| `trace.py` | Prints every log line for one trace ID from both log files, sorted by time. |
| `evidence/` | Raw output and full logs from the run shown below. |
| `screenshots/` | Terminal screenshots of the same run. |

## Architecture

```
                                                  [2] charge request
             [1] places                           with trace ID,
             an order                             waits 2 seconds
┌──────────┐                 ┌──────────────────┐                 ┌──────────────────┐
│ Customer │ ──────────────▶ │ Checkout service │ ──────────────▶ │ Payment service  │
│          │                 │ port 8000        │                 │ port 8001        │
│          │                 │ makes trace ID   │                 │ charges the card │
│          │ ◀────────────── │ GET /metrics     │ ◀────────────── │ GET /metrics     │
└──────────┘                 └────────┬─────────┘                 └────────┬─────────┘
             [4] confirmed            │           [3] payment              │
             or timeout               │ writes    approved                 │ writes
                                      ▼                                    ▼
                             ┌──────────────────┐                 ┌──────────────────┐
                             │ checkout.log     │                 │ payment.log      │
                             │ JSON lines       │                 │ JSON lines       │
                             └────────┬─────────┘                 └────────┬─────────┘
                                      │                                    │
                                      └────────────────┐    ┌──────────────┘
                                                       ▼    ▼
                                              ┌──────────────────────┐
                                              │ trace.py             │
                                              │ follows one order by │
                                              │ its trace ID         │
                                              └──────────────────────┘
```

When a customer places an order, the checkout service gives it a trace ID. The checkout service sends that ID to the payment service with the charge request. Both services write the ID on every log line, so `trace.py` can find one order in both logs. If the payment service takes longer than 2 seconds, the checkout service stops waiting and tells the customer the payment timed out.

## Running the services

You need Python 3.8 or newer and `curl`. Run every command from the project folder.

### Option 1: run the whole test with one command

`capture.sh` starts both services, runs the normal, failure, and recovery phases, traces one successful order and one failed order, saves the results to `evidence/`, and stops the services. It takes about 15 seconds.

```bash
./capture.sh
```

### Option 2: run each service by hand

Create the folder for the log files:

```bash
mkdir -p logs
```

Start the payment service in the first terminal:

```bash
python3 payment_service.py | tee logs/payment.log
```

Start the checkout service in a second terminal:

```bash
python3 checkout_service.py | tee logs/checkout.log
```

Send one order from a third terminal:

```bash
curl -s -X POST http://127.0.0.1:8000/checkout -d '{"order_id": "test-1", "amount": 19.99}'
```

Read the metrics of each service:

```bash
curl -s http://127.0.0.1:8000/metrics
```

```bash
curl -s http://127.0.0.1:8001/metrics
```

Run the three test phases against the running services:

```bash
./demo.sh
```

Follow one request across both services, using a trace ID from the output:

```bash
python3 trace.py <trace_id>
```

Stop both services with Ctrl+C before you run `capture.sh`, because it starts its own copies on the same ports.

Environment variables control the settings below.

| Variable | Default | Meaning |
| --- | --- | --- |
| `PAYMENT_TIMEOUT` | `2.0` | Seconds the checkout service waits for the payment service. |
| `PAYMENT_DELAY` | `0` | Starting delay in seconds for the payment service. |
| `PAYMENT_URL` | `http://127.0.0.1:8001/pay` | Address the checkout service calls. |

## What gets recorded

**Request logs.** Each service prints one JSON object per event: `request_received`, `payment_call_started`, `request_completed`, `payment_timeout`, `injected_delay`, and `response_not_delivered`. Every request line carries `trace_id`.

**Latency.** Each completed request logs `latency_ms`. The `/metrics` endpoint reports the average, the 95th percentile, and the maximum.

**Success and failure counts.** `/metrics` reports `requests_success`, `requests_failure`, `requests_timeout`, and `error_rate_total`.

**Recent window.** `/metrics` also reports `recent_error_rate` and `recent_latency_ms_avg` over the last 10 requests. The totals count every request since the service started. The recent numbers return to normal 10 requests after a failure ends.

## Results

All output below comes from one run of `capture.sh` on a MacBook Pro. The full logs are in `evidence/checkout.log` and `evidence/payment.log`.

### 1. Successful request

![Phase 1 output](screenshots/1_success.png)

```
$ curl -s -X POST http://127.0.0.1:8000/checkout -d '{"order_id": "ok-1", "amount": 19.99}'
{"status": "success", "order_id": "ok-1", "payment_id": "pay_0b976af0", "trace_id": "3a202590-43fe-4a72-bfa8-1066c9922fde"}  http=200 time=0.026146s
```

Trace ID `3a202590...` appears in both logs:

```
$ python3 trace.py 3a202590-43fe-4a72-bfa8-1066c9922fde
00:45:39.661  checkout  request_received        {"path": "/checkout", "order_id": "ok-1"}
00:45:39.661  checkout  payment_call_started    {"timeout_seconds": 2.0}
00:45:39.684  payment   request_received        {"path": "/pay", "order_id": "ok-1", "amount": 19.99}
00:45:39.684  payment   request_completed       {"status": 200, "payment_id": "pay_0b976af0", "latency_ms": 0.1}
00:45:39.684  checkout  request_completed       {"status": 200, "payment_id": "pay_0b976af0", "latency_ms": 23.1}
5 log lines for trace 3a202590-43fe-4a72-bfa8-1066c9922fde
```

The first request took 23 ms because Python opened its first connection. The next four took about 1 ms each inside the checkout service.

The checkout `request_completed` line and both payment lines share the timestamp `00:45:39.684`. The logs in this run record milliseconds, so `trace.py` sorts lines with equal timestamps by the order of events in a request. The services now log microseconds, which removes most ties.

### 2. Timeout failure

The demo set a 3 second delay on the payment service. The checkout timeout is 2 seconds.

![Phase 2 output](screenshots/2_timeout_failure.png)

The checkout service returned HTTP 504 after 2.0 seconds for all 5 orders:

```
{"delay_seconds": 3.0}
{"status": "failed", "error": "payment service timed out", "trace_id": "015453f8-5591-4f59-a435-19e5db4b3653"}  http=504 time=2.003940s
...
{"status": "failed", "error": "payment service timed out", "trace_id": "24cab1b5-7a2d-4c48-b770-7d11049128c4"}  http=504 time=2.004850s
```

The checkout service kept running. Its health check answered right after the 5 timeouts, and it served 10 more orders in phase 3:

```
--- checkout /health after the timeouts
{"status": "ok"}
```

The checkout log marks each failure with `"level": "ERROR"`:

```
$ grep ERROR logs/checkout.log
{"ts": "2026-12-01T00:45:41.771+00:00", "service": "checkout", "event": "payment_timeout", "level": "ERROR", "trace_id": "015453f8-5591-4f59-a435-19e5db4b3653", "order_id": "slow-1", "timeout_seconds": 2.0, "latency_ms": 2002.0}
...
```

Checkout metrics after the failure phase:

```
"requests_total": 10, "requests_success": 5, "requests_failure": 5, "requests_timeout": 5,
"error_rate_total": 0.5, "latency_ms_avg": 1003.8, "latency_ms_p95": 2002.4,
"recent_error_rate": 0.5, "recent_latency_ms_avg": 1003.8
```

The payment service reported 9 requests at that moment, not 10. The fifth slow request was still inside its 3 second sleep.

### 3. Following the failed request across both services

![Trace output](screenshots/3_trace_across_services.png)

```
$ python3 trace.py 015453f8-5591-4f59-a435-19e5db4b3653
00:45:39.769  checkout  request_received        {"path": "/checkout", "order_id": "slow-1"}
00:45:39.769  checkout  payment_call_started    {"timeout_seconds": 2.0}
00:45:39.770  payment   request_received        {"path": "/pay", "order_id": "slow-1", "amount": 19.99}
00:45:39.770  payment   injected_delay          {"delay_seconds": 3.0}
00:45:41.771  checkout  payment_timeout         {"level": "ERROR", "order_id": "slow-1", "timeout_seconds": 2.0, "latency_ms": 2002.0}
00:45:42.775  payment   request_completed       {"status": 200, "payment_id": "pay_b1c3edb7", "latency_ms": 3005.2}
00:45:42.776  payment   response_not_delivered  {"reason": "client closed connection"}
7 log lines for trace 015453f8-5591-4f59-a435-19e5db4b3653
```

The trace shows the order of events:

1. The payment service received the request 1 ms after the checkout service sent it, so the network was not the problem.
2. The payment service logged a 3 second delay.
3. The checkout service gave up 2 seconds after it sent the request.
4. One second later, the payment service finished and approved payment `pay_b1c3edb7`. The checkout service had already closed the connection, so the approval never reached it.

Step 4 is a bug that only the trace exposes. The customer saw "failed", but the payment service approved the charge. If the customer retries, the payment service charges them twice. One fix is to send an idempotency key with each payment. The payment service then returns the first result for a repeated order and does not charge again. A second fix is for the checkout service to look up the payment status by order ID after a timeout.

### 4. Recovery

The demo set the delay back to 0 and sent 10 more orders.

![Phase 3 output](screenshots/4_recovery.png)

All 10 returned HTTP 200 in 2 to 4 ms each, measured by curl:

```
{"delay_seconds": 0.0}
{"status": "success", "order_id": "recovered-1", "payment_id": "pay_a6685cef", "trace_id": "ea70e414-687c-4888-af95-66ec8a8543de"}  http=200 time=0.003187s
...
{"status": "success", "order_id": "recovered-10", "payment_id": "pay_72b21bbf", "trace_id": "f8b04daf-3b76-4c8c-bf89-fb3e48f98028"}  http=200 time=0.002482s
```

Checkout metrics in each phase:

| Metric | After phase 1, normal | After phase 2, delay | After phase 3, recovered |
| --- | --- | --- | --- |
| requests_total | 5 | 10 | 20 |
| requests_failure | 0 | 5 | 5 |
| error_rate_total | 0.0 | 0.5 | 0.25 |
| recent_error_rate, last 10 | 0.0 | 0.5 | 0.0 |
| recent_latency_ms_avg, last 10 | 5.3 | 1003.8 | 1.1 |

The total error rate fell from 0.5 to 0.25 and keeps falling with each successful order. The error rate over the last 10 requests fell to 0. Average latency over the last 10 requests fell from 1003.8 ms to 1.1 ms, which matches the 1 ms requests of phase 1.

## Reflection

How do logs, traces, and metrics help diagnose failures in a distributed system?

Metrics showed that something was wrong, because the checkout error rate rose to 0.5 and the 95th percentile latency rose to 2002 ms, the same value as the timeout. The checkout logs named the failure with a `payment_timeout` ERROR line for each failed order. The trace ID connected each of those lines to the payment log, which showed that the payment service received the request on time and then slept for 3 seconds. The same trace showed that the payment service approved the charge after the checkout service had given up. Neither service's metrics revealed this double-charge risk, so the trace found a bug that the counts and latency numbers hid.

## Stopping the services

Press Ctrl+C in each service terminal.
