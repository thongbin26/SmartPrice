"""Model release checks. The models here are fitted on the synthetic demo fixture, for tests only."""
import hashlib
import json
import platform
from importlib.metadata import version
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from backend.main import create_app
from backend.release import load_model, model_frame
from backend.schemas import PredictRequest
from experiments.tv1_evaluation import candidates
from smartprice.config import MODEL_INPUT, TARGET
from smartprice.validate import load_dataset

FIXTURE = Path(__file__).parent / "fixtures" / "demo_offers.csv"
SAMPLE = {"brand": "DEMO", "retailer": "SYNTHETIC", "collected_at": "2026-12-03",
          "ram_gb": 8, "storage_gb": 128, "battery_mah": 5000}


class Marker:
    """Unpickling this writes a file: proof of whether the artifact was deserialised."""

    def __init__(self, path):
        self.path = path

    def __reduce__(self):
        return Path.write_text, (self.path, "loaded")


class Constant:
    def __init__(self, value):
        self.value = value

    def predict(self, frame):
        return np.array([self.value])


@pytest.fixture(scope="module")
def fitted():
    df = load_dataset(FIXTURE)
    return candidates()["ridge_selected"].fit(df[MODEL_INPUT], pd.to_numeric(df[TARGET]))


@pytest.fixture
def publish(tmp_path, fitted):
    """Write a consistent release, then apply `changes` to the release file."""
    def write(model=fitted, expected=None, **changes):
        artifact = tmp_path / "best_model.joblib"
        joblib.dump(model, artifact)
        if expected is None:
            expected = round(float(fitted.predict(pd.DataFrame([SAMPLE], columns=MODEL_INPUT))[0]))
        release = {
            "model_version": "test", "stage": "candidate", "estimator": "ridge_selected",
            "artifact": {"file": artifact.name, "sha256": hashlib.sha256(artifact.read_bytes()).hexdigest()},
            "run_id": "test-run",
            "training": {"partition": "train", "dataset_sha256": "0" * 64, "split_sha256": "0" * 64,
                         "folds_sha256": "0" * 64, "offers": 20, "families": 10},
            "data_as_of": "2026-12-03", "input_columns": MODEL_INPUT,
            "libraries": {"python": ".".join(platform.python_version_tuple()[:2]),
                          **{n: version(n) for n in ("scikit-learn", "numpy", "pandas")}},
            "domain": {}, "explanation_groups": [], "interval": None,
            "smoke_test": {"input": SAMPLE, "expected_prediction_vnd": expected},
        }
        for path, value in changes.items():
            *parents, last = path.split("__")
            target = release
            for key in parents:
                target = target[key]
            target[last] = value
        (tmp_path / "model_release.json").write_text(json.dumps(release), encoding="utf-8")
        return tmp_path / "model_release.json", tmp_path
    return write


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
])
def test_release_that_breaks_the_agreed_structure(publish, changes):
    assert load_model(*publish(**changes)).reason == "release_invalid"


@pytest.mark.parametrize("changes, reason", [
    ({"input_columns": MODEL_INPUT[::-1]}, "schema_mismatch"),
    ({"libraries__numpy": "1.0.0"}, "library_mismatch"),
    ({"libraries__no-such-library": "1.0"}, "library_mismatch"),
    ({"libraries__python": "3.1"}, "library_mismatch"),
    ({"artifact__file": "absent.joblib"}, "artifact_missing"),
])
def test_mismatch_keeps_the_release_but_not_the_model(publish, changes, reason):
    state = load_model(*publish(**changes))
    assert (state.reason, state.pipeline) == (reason, None)
    assert state.release is not None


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
def test_request_predicts_the_same_as_the_raw_training_row(name):
    df = load_dataset(FIXTURE)
    model = candidates()[name].fit(df[MODEL_INPUT], pd.to_numeric(df[TARGET]))
    row = df[MODEL_INPUT].iloc[[0]]
    payload = PredictRequest.model_validate(row.iloc[0].dropna().to_dict() | {
        c: int(row.iloc[0][c]) for c in ("has_5g", "has_ois", "is_foldable") if pd.notna(row.iloc[0][c])})
    assert model.predict(model_frame(payload)) == pytest.approx(model.predict(row))
