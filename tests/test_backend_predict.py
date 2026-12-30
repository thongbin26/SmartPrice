"""/predict with models fitted on generated offers, or stubs that misbehave on purpose."""
import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from backend.main import create_app
from smartprice.config import MODEL_INPUT
from tests.conftest import Adjusted, SmokeOnly, fit, groups, train_rows

FULL = {"brand": "DEMO BRAND", "chipset": "Snapdragon Demo", "screen_type": "AMOLED", "os": "Android",
        "retailer": "SYNTHETIC-1", "ram_gb": 8, "storage_gb": 256, "screen_size": 6.7, "resolution_width": 1080,
        "resolution_height": 2400, "refresh_rate": 120, "rear_camera_mp": 50, "front_camera_mp": 32,
        "battery_mah": 6000, "charging_watt": 67, "release_year": 2025, "has_5g": 1, "has_ois": 1, "is_foldable": 0,
        "collected_at": "2026-12-03"}
TWO_GROUPS_AS_ONE = {"ram": None, "storage": None, "memory": ["ram_gb", "storage_gb"]}


@pytest.fixture
def serve(publish):
    """A function that posts to /predict of an app serving the given release."""
    clients = []

    def start(**release):
        path, folder = publish(**release)
        client = TestClient(create_app(release_path=path, model_dir=folder), raise_server_exceptions=False)
        clients.append(client.__enter__())
        assert client.get("/health").status_code == 200
        return lambda **changes: client.post("/predict", json=FULL | changes)
    yield start
    for client in clients:
        client.__exit__(None, None, None)


def parts(body):
    return {c["group"]: c["contribution"] for c in body["explanation"]["contributions"]}


def test_price_comes_from_the_released_pipeline(serve, fitted):
    response = serve()()
    assert response.status_code == 200
    body = response.json()
    expected = fitted.predict(pd.DataFrame([FULL], columns=MODEL_INPUT))[0]
    assert body["prediction_vnd"] == pytest.approx(expected, abs=1) and isinstance(body["prediction_vnd"], int)
    assert (body["model_version"], body["stage"], body["data_as_of"]) == ("test", "candidate", "2026-12-03")
    assert body["prediction_interval"] is None
    assert body["warnings"] == []


@pytest.mark.parametrize("value", [-3_000_000.0, 0.0, 0.4, float("nan"), float("inf")])
def test_impossible_price_is_an_error_not_a_corrected_number(serve, value):
    response = serve(model=SmokeOnly(value))()
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "invalid_prediction"


@pytest.mark.parametrize("value", [RuntimeError("PrivateDetail"), "text"])
def test_failure_inside_the_model(serve, caplog, value):
    response = serve(model=SmokeOnly(value))()
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "inference_error"
    assert "PrivateDetail" not in response.text + caplog.text


@pytest.mark.parametrize("changes, warning", [
    ({"storage_gb": 4096}, ("out_of_range", "storage_gb")),
    ({"ram_gb": 4}, ("out_of_range", "ram_gb")),
    ({"collected_at": "2026-12-31"}, ("out_of_range", "collected_at")),
    ({"brand": "Rare Brand"}, ("rare_category", "brand")),
    ({"brand": "Never Seen"}, ("unseen_category", "brand")),
    ({"has_ois": 0}, ("unseen_value", "has_ois")),
])
def test_input_outside_train_is_priced_with_a_warning(serve, changes, warning):
    response = serve()(**changes)
    assert response.status_code == 200
    assert [(w["code"], w["field"]) for w in response.json()["warnings"]] == [warning]


def test_range_warning_says_what_was_learned(serve):
    message = serve()(storage_gb=4096).json()["warnings"][0]["message"]
    assert message == "4096 GB nằm ngoài miền đã học, từ 128 đến 512 GB."


def test_boundaries_spelling_and_missing_values_do_not_warn(serve):
    response = serve()(storage_gb=512, ram_gb=None, chipset=None, brand="  demo   BRAND®", os="")
    assert response.status_code == 200
    assert response.json()["warnings"] == []


@pytest.mark.parametrize("name, method", [
    ("ridge_selected", "linear_shap"), ("xgboost_selected", "tree_shap"), ("random_forest", "tree_shap")])
def test_contributions_add_up_to_the_price(serve, name, method):
    body = serve(model=fit(name))().json()
    explanation = body["explanation"]
    assert (explanation["method"], explanation["unit"]) == (method, "vnd")
    assert list(parts(body)) == [g["key"] for g in groups()]
    assert abs(explanation["base_value"] + sum(parts(body).values()) - body["prediction_vnd"]) <= 100
    assert max(abs(v) for v in parts(body).values()) > 1_000_000


def test_linear_base_value_is_the_average_train_prediction(serve, fitted):
    base = serve()().json()["explanation"]["base_value"]
    assert base == pytest.approx(np.mean(fitted.predict(train_rows()[0])), abs=2)


@pytest.mark.parametrize("changes, group", [
    ({"resolution_width": 720, "screen_type": "IPS LCD"}, "screen"),  # Also changes pixel_count, ppi, screen_tier.
    ({"storage_gb": 512}, "storage"),                                 # Also changes log2_storage_gb.
    ({"ram_gb": None}, "ram"),                                        # Also sets the missing indicator.
    ({"brand": "OTHER BRAND"}, "brand"),
])
def test_a_change_is_credited_only_to_its_own_group(serve, changes, group):
    ask = serve()
    before, after = ask().json(), ask(**changes).json()
    moved = {k: parts(after)[k] - v for k, v in parts(before).items() if parts(after)[k] != v}
    assert list(moved) == [group]
    assert moved[group] == pytest.approx(after["prediction_vnd"] - before["prediction_vnd"], abs=2)


def test_ram_storage_ratio_needs_both_fields_in_one_group(serve):
    model = fit("ridge_fe")
    body = serve(model=model)().json()
    assert body["prediction_vnd"] > 0 and body["explanation"] is None
    assert [(w["code"], w["field"]) for w in body["warnings"]] == [("explanation_unavailable", None)]
    body = serve(model=model, explanation_groups=groups(**TWO_GROUPS_AS_ONE))().json()
    assert body["explanation"] is not None and body["warnings"] == []


def test_linear_model_without_train_means_has_a_price_but_no_explanation(serve):
    body = serve(feature_means=None)().json()
    assert body["prediction_vnd"] > 0 and body["explanation"] is None


@pytest.mark.parametrize("gap, warnings", [
    (60, []),                             # float32 rounding inside XGBoost reached 34 đồng on TRAIN.
    (200, ["explanation_unavailable"]),   # The size of a real defect: shap's rounded base value.
])
def test_explanation_that_does_not_match_the_price_is_withheld(serve, fitted, gap, warnings):
    model = Adjusted(fitted.steps)
    model.extra = gap
    body = serve(model=model)().json()
    assert body["prediction_vnd"] > 0
    assert (body["explanation"] is None) == bool(warnings)
    assert [w["code"] for w in body["warnings"]] == warnings
