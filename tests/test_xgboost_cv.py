import hashlib
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from sklearn.dummy import DummyRegressor
from sklearn.pipeline import Pipeline

from experiments import xgboost_cv
from smartprice.config import GROUP, MODEL_INPUT, ROW_ID, TARGET
from tests.conftest import train_rows


def test_overfit_ratio_handles_zero_train_mae():
    assert xgboost_cv._overfit_ratio(0.0, 125.0) is None
    assert xgboost_cv._overfit_ratio(25.0, 50.0) == 2.0


def write_checksums(folder):
    names = ("README.txt", "train.csv", "folds.csv")
    lines = [f"{hashlib.sha256((folder / name).read_bytes()).hexdigest()}  {name}" for name in names]
    (folder / "SHA256SUMS.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


@pytest.fixture
def package(tmp_path):
    template = pd.read_csv(Path(__file__).parent / "fixtures/demo_offers.csv", nrows=1)
    train = pd.concat([template] * 650, ignore_index=True).assign(
        offer_id=[f"offer-{i}" for i in range(650)],
        variant_id=[f"variant-{i}" for i in range(650)],
        model_family_id=[f"family-{i // 130}-{i % (27 if i < 130 else 28)}" for i in range(650)],
        retailer="shop-fixture",
        source_url=[f"https://shop.test/offer-{i}" for i in range(650)],
    )
    folder = tmp_path / "train-package"
    folder.mkdir()
    train.to_csv(folder / "train.csv", index=False)
    pd.DataFrame({ROW_ID: train[ROW_ID], "fold": np.repeat(range(1, 6), 130)}).to_csv(
        folder / "folds.csv", index=False,
    )
    (folder / "README.txt").write_text("SmartPrice v1.2\n", encoding="utf-8")
    write_checksums(folder)
    return folder


@pytest.mark.parametrize("name", ("train.csv", "folds.csv", "README.txt", "SHA256SUMS.txt"))
def test_missing_input_stops_before_evaluation(package, tmp_path, name):
    (package / name).unlink()
    output = tmp_path / "results.csv"
    with pytest.raises(FileNotFoundError, match=name):
        xgboost_cv.run_xgboost_cv(package, output)
    assert not output.exists()


def test_wrong_checksum_stops_before_evaluation(package, tmp_path):
    (package / "README.txt").write_text("SmartPrice v1.2 changed\n", encoding="utf-8")
    output = tmp_path / "results.csv"
    with pytest.raises(ValueError, match="Checksum mismatch"):
        xgboost_cv.run_xgboost_cv(package, output)
    assert not output.exists()


@pytest.mark.parametrize(("fault", "message"), (
    ("duplicate", "not unique"), ("mismatched", "Mismatched offer IDs"), ("leakage", "Family leakage"),
))
def test_invalid_join_stops_before_evaluation(package, tmp_path, fault, message):
    path = package / "folds.csv"
    folds = pd.read_csv(path)
    if fault == "duplicate":
        folds = pd.concat([folds, folds.iloc[:1]], ignore_index=True)
    elif fault == "mismatched":
        folds.loc[0, ROW_ID] = "unknown-offer"
    else:
        folds.loc[[0, 130], "fold"] = [2, 1]
    folds.to_csv(path, index=False)
    write_checksums(package)
    output = tmp_path / "results.csv"
    with pytest.raises(ValueError, match=message):
        xgboost_cv.run_xgboost_cv(package, output)
    assert not output.exists()


class RecordingMean(DummyRegressor):
    fit_rows = []

    def fit(self, X, y, sample_weight=None):
        assert list(X.columns) == MODEL_INPUT
        self.fit_rows.append(tuple(X.index))
        return super().fit(X, y, sample_weight=sample_weight)


def test_runner_keeps_fold_membership_and_reproduces_scores(tmp_path, monkeypatch):
    train, y = train_rows()
    train = train.iloc[:10].assign(
        **{GROUP: [f"family-{i % 5}" for i in range(10)], ROW_ID: [f"offer-{i}" for i in range(10)],
           TARGET: y.iloc[:10], "fold": [5, 1, 4, 2, 3] * 2},
    )
    reference = pd.DataFrame({"train_sha256": ["a" * 64], "folds_sha256": ["b" * 64]})
    monkeypatch.setattr(xgboost_cv.tv1_evaluation, "frozen_train", lambda path: (train, reference))
    monkeypatch.setattr(xgboost_cv, "pipelines", lambda: [
        (name, Pipeline([("model", RecordingMean())])) for name in xgboost_cv.MODELS
    ])

    RecordingMean.fit_rows.clear()
    output = tmp_path / "first.csv"
    scores, run = xgboost_cv.run_xgboost_cv(tmp_path, output)
    np.testing.assert_array_equal(scores.n_val, [2] * 10)
    expected = {tuple(train.index[train.fold.ne(fold)]): 2 for fold in range(1, 6)}
    assert Counter(RecordingMean.fit_rows) == expected
    assert scores.groupby("model").fold.apply(list).tolist() == [list(range(1, 6))] * 2
    assert scores.train_sha256.eq(reference.train_sha256.item()).all()
    assert scores.folds_sha256.eq(reference.folds_sha256.item()).all()
    np.testing.assert_allclose(scores.groupby("model").mae_vnd.std(ddof=1),
                               scores.groupby("model").mae_vnd_std.first())
    assert run["fold_count"] == 5
    assert len(run["membership_sha256"]) == 64

    repeated, metadata = xgboost_cv.run_xgboost_cv(tmp_path, tmp_path / "repeated.csv")
    assert run["run_id"] == metadata["run_id"]
    columns = [column for column in scores if "fit_seconds" not in column]
    pd.testing.assert_frame_equal(scores[columns], repeated[columns])
    with pytest.raises(FileExistsError, match="Refusing to overwrite"):
        xgboost_cv.run_xgboost_cv(tmp_path, output)
