"""/metadata: everything the form needs, so the frontend hard-codes no option or range."""
import pytest
from fastapi.testclient import TestClient

from backend.main import create_app
from backend.release import load_model
from smartprice.config import MODEL_INPUT
from tests.conftest import GROUPS, demo_domain, groups


def get(files):
    release, folder = files
    with TestClient(create_app(release_path=release, model_dir=folder)) as client:
        return client.get("/metadata")


def test_describes_the_model_and_its_data(publish):
    response = get(publish())
    assert response.status_code == 200
    body = response.json()
    assert body["model"] == {"ready": True, "model_version": "test", "stage": "candidate", "estimator": "ridge_selected"}
    assert body["data"] == {"dataset_version": "demo", "partition": "train",
                            "date_from": "2026-12-01", "date_to": "2026-12-03"}
    assert body["min_business_features"] == 5
    assert body["explanation_groups"][0] == {"key": "brand", "label": "Brand", "fields": ["brand"]}


def test_every_input_is_described_in_model_order(publish):
    fields = get(publish()).json()["fields"]
    assert list(fields) == MODEL_INPUT
    assert {name for name, f in fields.items() if f["required"]} == {"brand", "retailer", "storage_gb", "collected_at"}


@pytest.mark.parametrize("name, expected", [
    ("ram_gb", {"type": "number", "required": False, "unit": "GB", "train_min": 6, "train_max": 12,
                "min_allowed": None, "max_allowed": 64}),
    ("screen_size", {"type": "number", "required": False, "unit": "inch", "train_min": 6.1, "train_max": 6.7,
                     "min_allowed": 3, "max_allowed": 15}),
    ("release_year", {"type": "number", "required": False, "unit": None, "train_min": 2024, "train_max": 2025,
                      "min_allowed": 1990, "max_allowed": None}),
    ("has_ois", {"type": "binary", "required": False, "train_values": [1]}),
    ("retailer", {"type": "category", "required": True, "options": [
        {"value": "SYNTHETIC-1", "label": "Synthetic-1"}, {"value": "SYNTHETIC-2", "label": "Synthetic-2"}]}),
    ("collected_at", {"type": "date", "required": True, "train_min": "2026-12-01", "train_max": "2026-12-03"}),
])
def test_field_description(publish, name, expected):
    assert get(publish()).json()["fields"][name] == expected


def test_rare_values_are_not_offered(publish):
    response = get(publish())
    assert response.status_code == 200 and "Rare Brand" not in response.text


def test_form_can_be_built_before_the_model_loads(publish):
    response = get(publish(artifact__file="absent.joblib"))
    assert response.status_code == 200
    assert response.json()["model"]["ready"] is False


def test_unavailable_without_a_valid_release(publish):
    response = get(publish(stage="production"))
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "model_not_ready"


@pytest.mark.parametrize("dropped", ["collected_at", "is_foldable"])
def test_release_made_for_other_columns_cannot_describe_this_form(publish, dropped):
    columns = [c for c in MODEL_INPUT if c != dropped]
    domain = {k: v for k, v in demo_domain().items() if k != dropped}
    files = publish(input_columns=columns, domain=domain, explanation_groups=groups(
        other=[f for f in GROUPS["other"] if f != dropped]))
    assert load_model(*files).reason == "schema_mismatch"
    response = get(files)
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "model_not_ready"
