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


def valid_reply(path, body):
    if not isinstance(body, dict):
        return False
    endpoint = path.partition("?")[0]
    if endpoint == "/predict":
        price = body.get("prediction_vnd")
        return (type(price) is int and price > 0 and isinstance(body.get("warnings"), list)
                and body.get("stage") in ("candidate", "final")
                and "explanation" in body and "prediction_interval" in body)
    required = {
        "/metadata": {"model", "fields", "data", "min_business_features", "explanation_groups"},
        "/analytics/market": {"source", "counts", "price", "histogram", "by_brand", "by_retailer",
                              "by_ram_storage", "by_release_year"},
        "/analytics/models": {"models", "candidate", "baseline", "run_id", "offers", "families",
                              "tuning", "error_analysis", "global_importance", "interval_evaluation", "test"},
    }
    return required.get(endpoint, set()) <= body.keys()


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
        if response.ok:
            if not valid_reply(path, body):
                raise ApiFailure("bad_response")
            return body
        error = body["error"]
        if not isinstance(error, dict) or not isinstance(error.get("code"), str):
            raise ApiFailure("bad_response")
        kind = KINDS.get(error["code"], "server")
        fields, request_id = error.get("fields", ()), error.get("request_id")
        if request_id is not None and not isinstance(request_id, str):
            raise ApiFailure("bad_response")
        if not isinstance(fields, (list, tuple)) or any(
            not isinstance(f, dict) or "field" not in f or not isinstance(f["field"], (str, type(None)))
            or not isinstance(f.get("message"), str) for f in fields
        ):
            raise ApiFailure("bad_response")
    except (ValueError, KeyError, TypeError):  # Something else answers at this address.
        raise ApiFailure("bad_response") from None
    raise ApiFailure(kind, fields, request_id)
