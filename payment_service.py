"""Payment service. Listens on port 8001 by default.

Endpoints:
  POST /pay           charge an order; reads X-Trace-Id from the request
  GET  /metrics       request counts and latency as JSON
  GET  /health        returns {"status": "ok"}
  POST /admin/delay   set the injected delay, body {"seconds": 3}
"""

import json
import os
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from observability import TRACE_HEADER, Metrics, log, now_ms

SERVICE = "payment"
PORT = int(os.environ.get("PAYMENT_PORT", "8001"))

metrics = Metrics()
state = {"delay_seconds": float(os.environ.get("PAYMENT_DELAY", "0"))}
state_lock = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # replace the default access log with JSON logs

    def _send(self, status, body, trace_id=None):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        if trace_id:
            self.send_header(TRACE_HEADER, trace_id)
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            # The caller gave up (timeout) and closed the socket.
            log(SERVICE, "response_not_delivered", trace_id=trace_id,
                reason="client closed connection")

    def _read_json(self):
        length = int(self.headers.get("Content-Length", "0"))
        return json.loads(self.rfile.read(length) or b"{}")

    def do_GET(self):
        if self.path == "/metrics":
            self._send(200, {"service": SERVICE, **metrics.snapshot(),
                             "delay_seconds": state["delay_seconds"]})
        elif self.path == "/health":
            self._send(200, {"status": "ok"})
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self):
        if self.path == "/admin/delay":
            body = self._read_json()
            with state_lock:
                state["delay_seconds"] = float(body.get("seconds", 0))
            log(SERVICE, "delay_changed", delay_seconds=state["delay_seconds"])
            self._send(200, {"delay_seconds": state["delay_seconds"]})
            return
        if self.path != "/pay":
            self._send(404, {"error": "not found"})
            return

        trace_id = self.headers.get(TRACE_HEADER) or str(uuid.uuid4())
        start = now_ms()
        body = self._read_json()
        log(SERVICE, "request_received", trace_id=trace_id, path=self.path,
            order_id=body.get("order_id"), amount=body.get("amount"))

        delay = state["delay_seconds"]
        if delay > 0:
            log(SERVICE, "injected_delay", trace_id=trace_id, delay_seconds=delay)
            time.sleep(delay)

        payment_id = "pay_" + uuid.uuid4().hex[:8]
        latency = now_ms() - start
        metrics.record(ok=True, latency_ms=latency)
        log(SERVICE, "request_completed", trace_id=trace_id, status=200,
            payment_id=payment_id, latency_ms=round(latency, 1))
        self._send(200, {"status": "approved", "payment_id": payment_id,
                         "trace_id": trace_id}, trace_id)


if __name__ == "__main__":
    log(SERVICE, "service_started", port=PORT, delay_seconds=state["delay_seconds"])
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
