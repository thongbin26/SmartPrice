"""Every error the API returns has one shape and never echoes what the client sent."""
import json
import logging

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.errors import install
from backend.main import app

VALID = {"brand": "DEMO", "retailer": "SYNTHETIC", "collected_at": "2026-12-03",
         "ram_gb": 8, "storage_gb": 128, "battery_mah": 5000}


@pytest.fixture
def client():
    return TestClient(app, raise_server_exceptions=False)


def post(client, body):
    # json.dumps writes NaN and Infinity literally, which is what a careless client sends.
    raw = body if isinstance(body, str) else json.dumps(body)
    return client.post("/predict", content=raw, headers={"content-type": "application/json"})


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_non_finite_number_is_invalid_input_not_a_crash(client, value):
    response = post(client, VALID | {"ram_gb": value})
    assert response.status_code == 422
    assert response.json()["error"]["fields"][0]["field"] == "ram_gb"


def test_validation_error_names_the_field_and_the_rule(client):
    error = post(client, VALID | {"ram_gb": 0}).json()["error"]
    assert error["code"] == "validation_error"
    assert error["fields"] == [{"field": "ram_gb", "code": "greater_than", "message": "Phải lớn hơn 0."}]


def test_all_invalid_fields_are_reported_together(client):
    fields = post(client, VALID | {"ram_gb": 0, "battery_mah": "abc"}).json()["error"]["fields"]
    assert {f["field"] for f in fields} == {"ram_gb", "battery_mah"}


@pytest.mark.parametrize("body, code", [
    ({"brand": "DEMO", "retailer": "SYNTHETIC", "collected_at": "2026-12-03", "storage_gb": 128, "ram_gb": 8},
     "too_few_features"),
    (VALID | {"release_year": 2027}, "release_year_after_collected_at"),
    ("{", "json_invalid"),
])
def test_error_not_tied_to_one_input_has_null_field(client, body, code):
    response = post(client, body)
    assert response.status_code == 422
    assert [(f["field"], f["code"]) for f in response.json()["error"]["fields"]] == [(None, code)]


def test_body_that_is_not_utf8_is_invalid_json(client):
    response = client.post("/predict", content=b"\xff\xfe{", headers={"content-type": "application/json"})
    assert response.status_code == 422
    assert response.json()["error"]["fields"][0]["code"] == "json_invalid"


def test_validation_error_does_not_echo_the_value(client):
    assert "secret-value" not in post(client, VALID | {"ram_gb": "secret-value"}).text


def test_predict_without_model_reports_model_not_ready(client):
    response = post(client, VALID)
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "model_not_ready"
    assert "fields" not in response.json()["error"]


@pytest.mark.parametrize("method, path, status, code", [
    ("GET", "/nope", 404, "not_found"), ("GET", "/predict", 405, "method_not_allowed")])
def test_routing_errors_use_the_same_shape(client, method, path, status, code):
    response = client.request(method, path)
    assert response.status_code == status
    assert response.json()["error"]["code"] == code


def test_request_id_in_body_matches_the_header(client):
    response = post(client, VALID)
    assert response.json()["error"]["request_id"] == response.headers["x-request-id"]


def test_log_has_the_outcome_but_not_the_payload(client, caplog):
    caplog.set_level(logging.INFO, logger="smartprice.api")
    response = post(client, VALID | {"brand": "PrivateBrand"})
    lines = [r.getMessage() for r in caplog.records if r.name == "smartprice.api"]
    assert len(lines) == 1
    assert "/predict" in lines[0] and "503" in lines[0] and response.headers["x-request-id"] in lines[0]
    assert "PrivateBrand" not in caplog.text


def test_unexpected_crash_is_reported_without_internal_details(caplog):
    broken = FastAPI()
    install(broken)

    @broken.get("/crash")
    def crash():
        raise RuntimeError("PrivateDetail")

    response = TestClient(broken, raise_server_exceptions=False).get("/crash")
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "internal_error"
    assert "PrivateDetail" not in response.text + caplog.text
    assert "RuntimeError" in caplog.text


@pytest.mark.parametrize("field,value,code", [
    ("storage_gb", True, "numeric_boolean"), ("has_5g", False, "numeric_boolean"),
    ("collected_at", 0, "date_format"), ("collected_at", "2026-12-03T00:00:00", "date_format"),
])
def test_reject_silent_coercion_before_inference(client, field, value, code):
    response = client.post("/predict", json=VALID | {field: value})
    assert response.status_code == 422
    issue = response.json()["error"]["fields"][0]
    assert (issue["field"], issue["code"]) == (field, code)
