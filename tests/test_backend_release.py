"""Model release checks. The models here are fitted on generated offers, for tests only."""
import hashlib
import json

import pytest
from fastapi.testclient import TestClient

from backend.main import create_app
from backend.release import load_model, model_frame
from backend.schemas import PredictRequest
from smartprice.config import BINARY, MODEL_INPUT
from tests.conftest import Constant, Marker, fit, train_rows


def test_consistent_release_is_ready(publish):
    state = load_model(*publish())
    assert state.reason is None
    assert state.pipeline is not None and state.release.model_version == "test"


def test_missing_release_file(tmp_path):
    state = load_model(tmp_path / "model_release.json", tmp_path)
    assert (state.reason, state.pipeline, state.release) == ("release_missing", None, None)


@pytest.mark.parametrize("text", ["{", "[]", "{}", "\xff"])
def test_unreadable_release_file(tmp_path, text):
    path = tmp_path / "model_release.json"
    path.write_bytes(text.encode("latin-1"))
    assert load_model(path, tmp_path).reason == "release_invalid"


@pytest.mark.parametrize("changes", [
    {"stage": "production"},
    {"artifact__sha256": "abc"},
    {"artifact__file": "../best_model.joblib"},
    {"training__partition": "test"},
    {"smoke_test__expected_prediction_vnd": 0},
    {"smoke_test__input": {"brand": "DEMO"}},
    {"libraries": {"python": "3.12"}},
    {"domain": {}},
    {"domain__ram_gb": {"type": "binary", "train_values": [0]}},
    {"domain__ram_gb": {"type": "number", "train_min": 16, "train_max": 3}},
    {"domain__brand__options": [{"value": "DEMO BRAND"}]},
    {"data_as_of": "2026-12-04"},
    {"explanation_groups": [{"key": "all", "label": "Tất cả", "fields": ["brand"]}]},
    {"interval": {"method": "split_conformal"}},
])
def test_release_that_breaks_the_agreed_structure(publish, changes):
    assert load_model(*publish(**changes)).reason == "release_invalid"


@pytest.mark.parametrize("changes, reason", [
    ({"libraries__numpy": "1.0.0"}, "library_mismatch"),
    ({"libraries__no-such-library": "1.0"}, "library_mismatch"),
    ({"libraries__python": "3.1"}, "library_mismatch"),
    ({"artifact__file": "absent.joblib"}, "artifact_missing"),
])
def test_mismatch_keeps_the_release_but_not_the_model(publish, changes, reason):
    state = load_model(*publish(**changes))
    assert (state.reason, state.pipeline) == (reason, None)
    assert state.release is not None


def test_release_for_other_columns_is_not_kept(publish):
    state = load_model(*publish(input_columns=MODEL_INPUT[::-1]))
    assert (state.reason, state.release, state.pipeline) == ("schema_mismatch", None, None)


def test_wrong_checksum_stops_before_deserialising(publish, tmp_path):
    marker = tmp_path / "marker"
    state = load_model(*publish(model=Marker(marker), artifact__sha256="0" * 64))
    assert state.reason == "checksum_mismatch"
    assert not marker.exists()


def test_file_that_is_not_a_model(publish, tmp_path):
    path, folder = publish()
    junk = b"not a joblib file"
    (folder / "best_model.joblib").write_bytes(junk)
    release = json.loads(path.read_text(encoding="utf-8"))
    release["artifact"]["sha256"] = hashlib.sha256(junk).hexdigest()
    path.write_text(json.dumps(release), encoding="utf-8")
    assert load_model(path, folder).reason == "load_failed"


@pytest.mark.parametrize("predicted", [10_000_002.0, float("nan"), "text"])
def test_smoke_test_catches_a_model_that_answers_differently(publish, predicted):
    state = load_model(*publish(model=Constant(predicted), expected=10_000_000))
    assert (state.reason, state.pipeline) == ("smoke_test_failed", None)


def test_smoke_test_allows_one_dong_of_rounding(publish):
    assert load_model(*publish(model=Constant(10_000_001.0), expected=10_000_000)).reason is None


def test_health_reports_a_ready_model(publish):
    release, folder = publish()
    with TestClient(create_app(release_path=release, model_dir=folder)) as client:
        response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "model_loaded": True, "model_version": "test",
                               "stage": "candidate", "reason": None}


def test_health_says_why_the_model_is_not_ready(publish):
    release, folder = publish(artifact__sha256="0" * 64)
    with TestClient(create_app(release_path=release, model_dir=folder)) as client:
        response = client.get("/health")
    assert response.status_code == 503
    assert response.json() == {"status": "not_ready", "model_loaded": False, "model_version": None,
                               "stage": None, "reason": "checksum_mismatch"}


@pytest.mark.parametrize("name", ["ridge_selected", "xgboost_selected", "random_forest"])
def test_request_predicts_the_same_as_the_raw_training_rows(name):
    rows = train_rows()[0].head(20)
    model = fit(name)
    payloads = [PredictRequest.model_validate(
        {k: int(v) if k in BINARY else v for k, v in row.dropna().items()}) for _, row in rows.iterrows()]
    served = [model.predict(model_frame(p))[0] for p in payloads]
    assert served == pytest.approx(model.predict(rows))
    assert len(set(served)) > 10


def test_log_label_rejects_plain_ridge(publish):
    assert load_model(*publish(estimator="ridge_selected_log", training__max_price_vnd=30_000_000)).reason == "release_invalid"


def test_reject_log_candidate_with_inconsistent_metadata(publish):
    from experiments.deployment_review import models
    X, y = train_rows()
    model = models()["ridge_selected_log"].fit(X, y)
    assert load_model(*publish(model=model)).reason == "release_invalid"
    assert load_model(*publish(model=model, estimator="ridge_selected_log")).reason == "release_invalid"
    model.set_params(regressor__model__alpha=1).fit(X, y)
    state = load_model(*publish(model=model, estimator="ridge_selected_log", training__max_price_vnd=30_000_000))
    assert state.reason == "release_invalid"


def test_invalid_smoke_price_cannot_be_ready(publish):
    assert load_model(*publish(model=Constant(0.0), expected=1)).reason == "smoke_test_failed"
