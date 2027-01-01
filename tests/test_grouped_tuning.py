import json

import numpy as np
import pandas as pd
import pytest
from sklearn.dummy import DummyRegressor

from experiments.grouped_diagnostics import (
    compare_tuning_configurations,
    evaluate_grouped_cv,
    grouped_fold_membership,
    load_official_training_data,
    randomized_search_results,
    run_randomized_search,
    summarize_grouped_cv,
    validate_candidate_configuration,
    write_tuning_results,
)
import experiments.grouped_diagnostics as diagnostics


def grouped_data():
    X = pd.DataFrame({"value": np.arange(10, dtype=float)})
    y = pd.Series(np.arange(10, dtype=float) + 100)
    groups = pd.Series([f"family-{index // 2}" for index in range(10)])
    ids = pd.Series([f"offer-{index:02d}" for index in range(10)])
    return X, y, groups, ids


def test_candidate_configuration_requires_model_decision_and_search_space():
    with pytest.raises(ValueError, match="selected by TV1"):
        validate_candidate_configuration(None, None, None, None)

    validate_candidate_configuration(
        "baseline", "model-comparison-row", DummyRegressor(), {"strategy": ["mean"]}
    )


def test_official_data_gate_rejects_missing_and_pilot_inputs(tmp_path):
    with pytest.raises(FileNotFoundError, match="Official tuning inputs"):
        load_official_training_data(tmp_path / "dataset.csv", tmp_path / "splits")

    dataset = tmp_path / "dataset.csv"
    split_dir = tmp_path / "splits"
    split_dir.mkdir()
    dataset.write_text("placeholder", encoding="utf-8")
    (split_dir / "splits.csv").write_text("placeholder", encoding="utf-8")
    (split_dir / "split_manifest.json").write_text(
        json.dumps({"demo": False, "pilot": True}), encoding="utf-8"
    )
    with pytest.raises(ValueError, match="non-demo, non-pilot"):
        load_official_training_data(dataset, split_dir)


def test_official_data_gate_reports_checksum_validation_failure(tmp_path, monkeypatch):
    dataset = tmp_path / "dataset.csv"
    split_dir = tmp_path / "splits"
    split_dir.mkdir()
    dataset.write_text("placeholder", encoding="utf-8")
    (split_dir / "splits.csv").write_text("placeholder", encoding="utf-8")
    (split_dir / "split_manifest.json").write_text(
        json.dumps({"demo": False, "pilot": False}), encoding="utf-8"
    )

    def reject_checksum(*args, **kwargs):
        raise ValueError("Dataset or split checksum mismatch.")

    monkeypatch.setattr(diagnostics, "training_data", reject_checksum)
    with pytest.raises(ValueError, match="checksum mismatch"):
        load_official_training_data(dataset, split_dir)


def test_grouped_search_and_evaluation_are_repeatable_and_group_safe():
    X, y, groups, ids = grouped_data()
    folds, membership, fold_sha256 = grouped_fold_membership(X, y, groups, ids)
    assert len(folds) == 5
    assert membership.groupby("model_family_id").fold.nunique().max() == 1
    assert len(fold_sha256) == 64

    pipeline = DummyRegressor()
    distributions = {"strategy": ["mean", "median"]}
    first_search, _ = run_randomized_search(
        pipeline, distributions, X, y, groups, n_iter=2, random_state=42
    )
    second_search, _ = run_randomized_search(
        pipeline, distributions, X, y, groups, n_iter=2, random_state=42
    )
    assert first_search.best_params_ == second_search.best_params_

    fold_scores, metadata = evaluate_grouped_cv(pipeline, X, y, groups, ids)
    assert metadata["fold_sha256"] == fold_sha256
    assert len(fold_scores) == 5
    assert (fold_scores["overfit_ratio"] >= 0).all()


def test_search_results_and_before_after_summary_schema():
    X, y, groups, ids = grouped_data()
    pipeline = DummyRegressor()
    search, elapsed = run_randomized_search(
        pipeline, {"strategy": ["mean", "median"]}, X, y, groups, n_iter=2
    )
    result = randomized_search_results(search, metadata={"run_id": "example-run"})
    assert {"parameters_json", "mean_validation_mae_vnd", "mean_fit_seconds"} <= set(result)
    assert len(result) == 2
    assert elapsed >= 0

    baseline_folds, _ = evaluate_grouped_cv(pipeline, X, y, groups, ids)
    baseline = summarize_grouped_cv(
        baseline_folds,
        model_name="candidate",
        configuration="baseline",
        parameters=pipeline.get_params(),
    )
    tuned = summarize_grouped_cv(
        baseline_folds,
        model_name="candidate",
        configuration="tuned",
        parameters=search.best_params_,
    )
    comparison = compare_tuning_configurations(baseline, tuned)
    assert comparison.configuration.tolist() == ["baseline", "tuned"]
    assert comparison.loc[1, "mae_improvement_pct"] == 0


def test_result_writer_refuses_overwrite(tmp_path):
    search_path = tmp_path / "tuning_search.csv"
    comparison_path = tmp_path / "tuning_comparison.csv"
    search_path.write_text("existing", encoding="utf-8")
    with pytest.raises(FileExistsError, match="Refusing to overwrite"):
        write_tuning_results(pd.DataFrame({"a": [1]}), pd.DataFrame({"b": [2]}),
                             search_path, comparison_path)
    assert search_path.read_text(encoding="utf-8") == "existing"
    assert not comparison_path.exists()


def test_randomized_search_rejects_invalid_search_configuration():
    X, y, groups, _ = grouped_data()
    with pytest.raises(ValueError, match="positive integer"):
        run_randomized_search(DummyRegressor(), {"strategy": ["mean"]}, X, y, groups, n_iter=0)
    with pytest.raises(ValueError, match="n_jobs=1"):
        run_randomized_search(DummyRegressor(), {"strategy": ["mean"]}, X, y, groups, n_jobs=2)
