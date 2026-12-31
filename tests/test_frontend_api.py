"""The HTTP client turns every way a call can go wrong into one named failure."""
import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from frontend.api import ApiFailure, call


@pytest.fixture
def answer():
    """Serve one canned reply and return the base URL."""
    servers = []

    def start(status=200, body="{}", delay=0):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                # Closing with the question unread makes Windows drop the connection now and then.
                self.rfile.read(int(self.headers.get("Content-Length", 0)))
                time.sleep(delay)
                self.send_response(status)
                self.end_headers()
                self.wfile.write(body.encode())
            do_POST = do_GET

            def log_message(self, *args):
                pass
        server = HTTPServer(("127.0.0.1", 0), Handler)
        servers.append(server)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return f"http://127.0.0.1:{server.server_port}"
    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


def failure(*args, **kwargs):
    with pytest.raises(ApiFailure) as caught:
        call(*args, **kwargs)
    return caught.value


def test_returns_the_json_body(answer):
    reply = dict(prediction_vnd=1, stage="candidate", warnings=[], prediction_interval=None, explanation=None)
    assert call(answer(body=json.dumps(reply)), "/predict", {"a": 1}) == reply


def test_nothing_listening_is_offline():
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    assert failure(f"http://127.0.0.1:{port}", "/metadata").kind == "offline"


def test_no_reply_in_time_is_a_timeout(answer):
    assert failure(answer(delay=1), "/metadata", timeout=0.2).kind == "timeout"


@pytest.mark.parametrize("status, body", [(200, "<html>proxy</html>"), (200, "[]"), (502, "Bad gateway"), (500, "{}"),
                                          (422, '{"detail": "other API"}')])
def test_reply_that_is_not_ours(answer, status, body):
    assert failure(answer(status, body), "/metadata").kind == "bad_response"


@pytest.mark.parametrize("status, code, kind", [
    (503, "analytics_unavailable", "no_data"), (503, "model_not_ready", "not_ready"), (500, "invalid_prediction", "no_price"),
    (500, "inference_error", "server"), (500, "internal_error", "server")])
def test_error_codes(answer, status, code, kind):
    found = failure(answer(status, json.dumps({"error": {"code": code, "message": "m", "request_id": "ab12"}})), "/predict", {})
    assert (found.kind, found.request_id) == (kind, "ab12")


def test_invalid_input_keeps_the_fields(answer):
    fields = [{"field": "ram_gb", "code": "greater_than", "message": "Phải lớn hơn 0."}]
    body = {"error": {"code": "validation_error", "message": "m", "fields": fields, "request_id": "x"}}
    found = failure(answer(422, json.dumps(body)), "/predict", {})
    assert (found.kind, found.fields) == ("invalid", fields)


@pytest.mark.parametrize("status,body", [(200, {}), (200, {"prediction_vnd": -1}),
                                        (422, {"error": None}), (422, {"error": {"code": "validation_error", "fields": [1]}})])
def test_invalid_envelopes_are_handled(answer, status, body):
    assert failure(answer(status, json.dumps(body)), "/predict", {}).kind == "bad_response"
