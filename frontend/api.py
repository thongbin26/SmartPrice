"""Calls to the SmartPrice API. The frontend never loads a model or a data file itself."""
import requests

TIMEOUT = 10
KINDS = {"validation_error": "invalid", "model_not_ready": "not_ready", "analytics_unavailable": "no_data",
         "invalid_prediction": "no_price"}


class ApiFailure(Exception):
    """kind: offline, timeout, bad_response, invalid, not_ready, no_data, no_price or server."""

    def __init__(self, kind, fields=(), request_id=None):
        super().__init__(kind)
        self.kind, self.fields, self.request_id = kind, fields, request_id


def call(base_url, path, payload=None, timeout=TIMEOUT):
    """GET without a payload, POST with one. Returns the JSON object or raises ApiFailure."""
    try:
        response = requests.request("GET" if payload is None else "POST", base_url + path, json=payload, timeout=timeout)
    except requests.Timeout:
        raise ApiFailure("timeout") from None
    except requests.RequestException:
        raise ApiFailure("offline") from None
    try:
        body = response.json()
        if response.ok and isinstance(body, dict):
            return body
        error = body["error"]
        kind, fields, request_id = KINDS.get(error["code"], "server"), error.get("fields", ()), error.get("request_id")
    except (ValueError, KeyError, TypeError):  # Something else answers at this address.
        raise ApiFailure("bad_response") from None
    raise ApiFailure(kind, fields, request_id)
