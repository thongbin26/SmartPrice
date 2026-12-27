import json

import pandas as pd
import pytest

from experiments.xgboost_cv import _folds_and_fingerprint, _overfit_ratio, _official_data


def test_overfit_ratio_handles_zero_train_mae():
    assert _overfit_ratio(0.0, 125.0) is None
    assert _overfit_ratio(25.0, 50.0) == 2.0


def test_fold_membership_is_group_disjoint_and_fingerprinted():
    X = pd.DataFrame({"value": range(12)})
    y = pd.Series(range(12), dtype=float)
    groups = pd.Series([f"family-{i // 2}" for i in range(12)])
    ids = pd.Series([f"offer-{i:02d}" for i in range(12)])

    folds, membership, digest = _folds_and_fingerprint(X, y, groups, ids)

    assert len(folds) == 5
    assert membership.groupby("model_family_id").fold.nunique().max() == 1
    assert len(digest) == 64


@pytest.mark.parametrize("missing_name", ["dataset.csv", "splits.csv", "split_manifest.json"])
def test_official_input_gate_reports_missing_files(tmp_path, missing_name):
    dataset = tmp_path / "dataset.csv"
    split_dir = tmp_path / "splits"
    split_dir.mkdir()
    for name in ("dataset.csv", "splits.csv", "split_manifest.json"):
        path = dataset if name == "dataset.csv" else split_dir / name
        if name != missing_name:
            path.write_text("placeholder", encoding="utf-8")

    with pytest.raises(FileNotFoundError, match=missing_name):
        _official_data(dataset, split_dir, official=True)


def test_official_input_gate_rejects_pilot_manifest(tmp_path, monkeypatch):
    dataset = tmp_path / "dataset.csv"
    split_dir = tmp_path / "splits"
    split_dir.mkdir()
    dataset.write_text("placeholder", encoding="utf-8")
    (split_dir / "splits.csv").write_text("placeholder", encoding="utf-8")
    (split_dir / "split_manifest.json").write_text(
        json.dumps({"pilot": True, "demo": False}), encoding="utf-8"
    )

    def reject_pilot(*args, **kwargs):
        raise ValueError("Use the matching real-data mode and split.")

    monkeypatch.setattr("experiments.xgboost_cv.training_data", reject_pilot)
    with pytest.raises(ValueError, match="official input validation failed"):
        _official_data(dataset, split_dir, official=True)
