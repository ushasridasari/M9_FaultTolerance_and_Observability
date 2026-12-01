"""Checkout service. Listens on port 8000 by default.

Endpoints:
  POST /checkout   create a trace ID, call the payment service, return the result
  GET  /metrics    request counts and latency as JSON
  GET  /health     returns {"status": "ok"}
"""

import json
import os
import socket
import urllib.error
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from observability import TRACE_HEADER, Metrics, log, now_ms

SERVICE = "checkout"
PORT = int(os.environ.get("CHECKOUT_PORT", "8000"))
PAYMENT_URL = os.environ.get("PAYMENT_URL", "http://127.0.0.1:8001/pay")
PAYMENT_TIMEOUT = float(os.environ.get("PAYMENT_TIMEOUT", "2.0"))

metrics = Metrics()


def call_payment(trace_id, order):
    """Call the payment service. Raises TimeoutError if it takes too long."""
    request = urllib.request.Request(
        PAYMENT_URL,
        data=json.dumps(order).encode(),
        headers={"Content-Type": "application/json", TRACE_HEADER: trace_id},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=PAYMENT_TIMEOUT) as response:
            return json.loads(response.read())
    except (socket.timeout, TimeoutError) as exc:
        raise TimeoutError(str(exc)) from exc
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, (socket.timeout, TimeoutError)):
            raise TimeoutError(str(exc.reason)) from exc
        raise


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, status, body, trace_id=None):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        if trace_id:
            self.send_header(TRACE_HEADER, trace_id)
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/metrics":
            self._send(200, {"service": SERVICE, **metrics.snapshot(),
                             "payment_timeout_seconds": PAYMENT_TIMEOUT})
        elif self.path == "/health":
            self._send(200, {"status": "ok"})
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self):
        if self.path != "/checkout":
            self._send(404, {"error": "not found"})
            return

        trace_id = self.headers.get(TRACE_HEADER) or str(uuid.uuid4())
        start = now_ms()
        length = int(self.headers.get("Content-Length", "0"))
        order = json.loads(self.rfile.read(length) or b"{}")
        order.setdefault("order_id", "ord_" + uuid.uuid4().hex[:6])
        order.setdefault("amount", 25.00)
        log(SERVICE, "request_received", trace_id=trace_id, path=self.path,
            order_id=order["order_id"])

        log(SERVICE, "payment_call_started", trace_id=trace_id,
            timeout_seconds=PAYMENT_TIMEOUT)
        try:
            payment = call_payment(trace_id, order)
        except TimeoutError:
            latency = now_ms() - start
            metrics.record(ok=False, latency_ms=latency, timeout=True)
            log(SERVICE, "payment_timeout", level="ERROR", trace_id=trace_id,
                order_id=order["order_id"], timeout_seconds=PAYMENT_TIMEOUT,
                latency_ms=round(latency, 1))
            self._send(504, {"status": "failed", "error": "payment service timed out",
                             "trace_id": trace_id}, trace_id)
            return
        except Exception as exc:  # connection refused, bad response, etc.
            latency = now_ms() - start
            metrics.record(ok=False, latency_ms=latency)
            log(SERVICE, "payment_error", level="ERROR", trace_id=trace_id,
                error=repr(exc), latency_ms=round(latency, 1))
            self._send(502, {"status": "failed", "error": "payment service error",
                             "trace_id": trace_id}, trace_id)
            return

        latency = now_ms() - start
        metrics.record(ok=True, latency_ms=latency)
        log(SERVICE, "request_completed", trace_id=trace_id, status=200,
            payment_id=payment.get("payment_id"), latency_ms=round(latency, 1))
        self._send(200, {"status": "success", "order_id": order["order_id"],
                         "payment_id": payment.get("payment_id"),
                         "trace_id": trace_id}, trace_id)


if __name__ == "__main__":
    log(SERVICE, "service_started", port=PORT, payment_url=PAYMENT_URL,
        payment_timeout_seconds=PAYMENT_TIMEOUT)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
