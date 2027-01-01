import hashlib
import json
import platform
from collections import Counter
from importlib.metadata import version

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sklearn.linear_model import Ridge
from sklearn.model_selection import PredefinedSplit
from sklearn.pipeline import Pipeline

import backend.make_release
from backend.main import create_app
from experiments import grouped_diagnostics, tv4_handoff
from experiments.tv4_tuning import (
    ALPHAS, COMPARISON_CSV, MODEL, PIPELINE_LIBRARIES, SEARCH_CSV, TuningRun,
    compare_configurations, fit_grid, grid_table, run_id,
)
from smartprice.config import GROUP, MODEL_INPUT, ROW_ID
from tests.conftest import train_rows


class RecordingRidge(Ridge):
    fit_rows = []

    def fit(self, X, y, sample_weight=None):
        self.fit_rows.append(tuple(X.index))
        return super().fit(X, y, sample_weight=sample_weight)


@pytest.fixture
def fixed_folds():
    X = pd.DataFrame({"value": np.arange(10, dtype=float)})
    y = 100 + X["value"] ** 2
    train = pd.DataFrame({
        GROUP: [f"family-{index % 5}" for index in X.index],
        ROW_ID: [f"offer-{index}" for index in X.index],
        "fold": [5, 3, 1, 4, 2] * 2,
    })
    return X, y, train, PredefinedSplit(train.fold.to_numpy() - 1)


def test_grid_uses_frozen_membership_for_every_alpha_and_refits(fixed_folds):
    X, y, train, cv = fixed_folds
    RecordingRidge.fit_rows.clear()
    search, _ = fit_grid(Pipeline([("model", RecordingRidge())]), X, y, cv)
    expected = {
        tuple(X.index[train.fold.ne(fold)]): len(ALPHAS) for fold in range(1, 6)
    }
    assert Counter(RecordingRidge.fit_rows[:-1]) == expected
    assert RecordingRidge.fit_rows[-1] == tuple(X.index)
    scores = grid_table(search, {"run_id": "test"})
    validation = scores.filter(regex=r"^validation_mae_vnd_fold_")
    assert scores.alpha.nunique() == 11 and validation.shape == (11, 5)
    np.testing.assert_allclose(scores.validation_mae_vnd_std, validation.std(axis=1, ddof=1))


def test_alpha_one_wins_and_reuses_the_same_fold_scores(fixed_folds, monkeypatch):
    X, y, train, cv = fixed_folds
    prototype = Pipeline([("model", Ridge())])

    def reject_group_kfold(*args):
        pytest.fail("The TV4 comparison must keep the predefined folds")

    monkeypatch.setattr(grouped_diagnostics, "group_cv", reject_group_kfold)
    evaluate = grouped_diagnostics.evaluate_grouped_cv
    scores, cv_info = evaluate(prototype, X, y, train[GROUP], train[ROW_ID], cv=cv)
    assert cv_info["membership"]["fold"].tolist() == train["fold"].tolist()
    calls = []

    def track_evaluation(*args, **kwargs):
        calls.append(kwargs["cv"])
        return evaluate(*args, **kwargs)

    monkeypatch.setattr(grouped_diagnostics, "evaluate_grouped_cv", track_evaluation)
    grid = pd.DataFrame([{
        "alpha": 1, **{f"validation_mae_vnd_fold_{row.fold}": row.mae_vnd
                       for row in scores.itertuples()},
    }])
    table = compare_configurations(
        prototype, {"model__alpha": 1}, X, y, train, cv, grid, scores.assign(model=MODEL), {},
    )
    assert calls == [cv]
    assert table["alpha"].tolist() == [1, 1]
    assert table.loc[1, "mae_improvement_pct"] == 0
    assert table["mae_vnd_std"].tolist() == [scores.mae_vnd.std(ddof=1)] * 2


def test_run_identity_tracks_inputs_versions_and_parameters():
    hashes = {"train_sha256": "one", "folds_sha256": "two"}
    versions = {"python": "3.12.13", "scikit-learn": "1.9.1"}
    config = {"alphas": (1, 3), "scoring": "neg_mean_absolute_error"}
    first = run_id(hashes, versions, config)
    assert first == run_id(dict(reversed(list(hashes.items()))), versions, config)
    assert first != run_id(hashes | {"folds_sha256": "changed"}, versions, config)
    assert first != run_id(hashes, versions | {"python": "3.12.16"}, config)
    assert first != run_id(hashes, versions, config | {"alphas": (1, 3, 10)})


def test_prediction_counts_use_backend_rounding():
    assert tv4_handoff.prediction_counts(np.array([np.nan, np.inf, -1, 0, 0.5, 0.51, 10])) == {
        "offers": 7, "non_finite": 2, "non_positive_before_rounding": 2,
        "rejected_after_rounding": 3, "positive_rounded_to_zero": 1,
    }


def test_handoff_creates_matching_artifact_metadata_and_tables(tmp_path, fitted, monkeypatch):
    rows, _ = train_rows()
    rows = rows.assign(model_family_id="fixture-family")
    metadata = {
        "run_id": "fixture-tv4-run", "train_sha256": "a" * 64, "folds_sha256": "b" * 64,
        "libraries_json": json.dumps({name: version(name) for name in PIPELINE_LIBRARIES}),
    }
    table = pd.DataFrame([metadata])
    result = TuningRun(fitted, rows, metadata, {"model__alpha": 1}, table, table)
    monkeypatch.setattr(tv4_handoff, "tune", lambda train_dir: result)
    monkeypatch.setattr(backend.make_release, "frozen_train", lambda train_dir: (rows, table))
    exported, _ = tv4_handoff.run(tmp_path, tmp_path, model_version="v1.0")

    artifact = tmp_path / tv4_handoff.MODEL_PATH
    release_path = tmp_path / tv4_handoff.RELEASE_PATH
    release = json.loads(release_path.read_text(encoding="utf-8"))
    assert release["input_columns"] == MODEL_INPUT
    assert release["artifact"]["sha256"] == exported["artifact_sha256"] == hashlib.sha256(
        artifact.read_bytes()).hexdigest()
    assert release["run_id"] == exported["run_id"] == metadata["run_id"]
    assert release["libraries"]["python"] == ".".join(platform.python_version_tuple()[:2])
    assert (release["model_version"], release["stage"], release["interval"]) == ("v1.0", "candidate", None)
    for name in (SEARCH_CSV, COMPARISON_CSV):
        assert pd.read_csv(tmp_path / tv4_handoff.METRICS_DIR / name).run_id.item() == metadata["run_id"]

    with TestClient(create_app(release_path=release_path, model_dir=artifact.parent,
                               metrics_dir=tmp_path, train_dir=tmp_path)) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/metadata").status_code == 200
        response = client.post("/predict", json=exported["smoke_test"]["input"])
        assert response.status_code == 200
        assert response.json()["prediction_vnd"] == exported["smoke_test"]["expected_prediction_vnd"]

    def should_not_tune(*args):
        pytest.fail("Existing outputs must stop the run before tuning")

    monkeypatch.setattr(tv4_handoff, "tune", should_not_tune)
    with pytest.raises(FileExistsError, match="Refusing to overwrite"):
        tv4_handoff.run(tmp_path, tmp_path, model_version="v1.0")
    assert json.loads(release_path.read_text(encoding="utf-8")) == release


def test_price_audit_counts_rounded_rejections_and_keeps_all_errors(fixed_folds):
    from sklearn.dummy import DummyRegressor
    from experiments.tv4_price_audit import audit

    X, y, train, _ = fixed_folds
    result = audit(DummyRegressor(strategy="constant", constant=0.4), X, y, train.fold)
    assert result["train_invalid"] == result["oof_invalid"] == result["overlap"] == len(y)
    assert result["oof_invalid_by_fold"] == "2/2/2/2/2"
    assert result["mae_vnd_mean"] == pytest.approx(y.mean() - 0.4)


def test_log_candidate_returns_prices_in_original_units(fixed_folds):
    from experiments.tv4_price_audit import log_ridge

    X, y, _, _ = fixed_folds
    m = log_ridge(Pipeline([("model", Ridge())]), 10).fit(X, y)
    expected = np.exp(Ridge(alpha=10).fit(X, np.log(y)).predict(X))
    np.testing.assert_allclose(m.predict(X), expected)
    assert (m.predict(X) > 0).all()
