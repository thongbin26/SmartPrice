"""Train-only diagnostics from PRs #2 and #5, using the common pipeline."""
import argparse
import hashlib
import json
import time
from pathlib import Path
from collections.abc import Mapping

import pandas as pd
from sklearn.base import clone
from sklearn.model_selection import GridSearchCV, RandomizedSearchCV

from smartprice.checkpoint import DATA, SPLIT, pipelines, training_data
from smartprice.metrics import regression_metrics
from smartprice.split import group_cv
from smartprice.config import SEED


SUMMARY_METRICS = (
    "mae_vnd",
    "rmse_vnd",
    "r2",
    "mape_pct",
    "train_mae_vnd",
    "train_rmse_vnd",
    "train_r2",
    "train_mape_pct",
    "overfit_gap_vnd",
    "overfit_ratio",
    "fit_seconds",
)


def load_official_training_data(dataset_path, split_dir):
    """Load only the frozen official train partition after validating its manifest."""
    dataset_path, split_dir = Path(dataset_path), Path(split_dir)
    required = (dataset_path, split_dir / "splits.csv", split_dir / "split_manifest.json")
    missing = [str(path) for path in required if not path.is_file()]
    if missing:
        raise FileNotFoundError("Official tuning inputs are missing: " + ", ".join(missing))

    manifest = json.loads((split_dir / "split_manifest.json").read_text(encoding="utf-8"))
    if manifest.get("demo") or manifest.get("pilot"):
        raise ValueError("Official tuning requires a frozen non-demo, non-pilot manifest.")
    try:
        return training_data(dataset_path, split_dir, pilot=False)
    except (ValueError, KeyError, json.JSONDecodeError) as exc:
        raise ValueError(f"Official tuning input validation failed: {exc}") from exc


def validate_candidate_configuration(
    selected_model_name, selection_reference, candidate_pipeline, param_distributions
):
    """Require TV1's explicit model decision and a usable estimator/search space."""
    if not isinstance(selected_model_name, str) or not selected_model_name.strip():
        raise ValueError("Set the model selected by TV1 before starting tuning.")
    if not isinstance(selection_reference, str) or not selection_reference.strip():
        raise ValueError("Record the TV1 model-selection reference before tuning.")
    if candidate_pipeline is None or not callable(getattr(candidate_pipeline, "fit", None)):
        raise ValueError("Provide the selected model pipeline before tuning.")
    if not isinstance(param_distributions, Mapping) or not param_distributions:
        raise ValueError("Provide a nonempty model-specific hyperparameter search space.")
    if not callable(getattr(candidate_pipeline, "get_params", None)):
        raise TypeError("The candidate pipeline must implement the sklearn estimator interface.")


def grouped_fold_membership(X, y, groups, ids, *, cv=None):
    """Return CV indices and a stable row-to-validation-fold fingerprint."""
    folds = list(group_cv(groups).split(X, y, groups) if cv is None else cv.split(X, y))
    membership = pd.DataFrame(
        {"offer_id": ids, "model_family_id": groups, "fold": 0}
    ).reset_index(drop=True)
    for fold_number, (train_indices, validation_indices) in enumerate(folds, start=1):
        train_groups = set(groups.iloc[train_indices])
        validation_groups = set(groups.iloc[validation_indices])
        if train_groups & validation_groups:
            raise ValueError(f"Model family leakage detected in fold {fold_number}.")
        membership.loc[validation_indices, "fold"] = fold_number
    fold_sha256 = hashlib.sha256(
        membership.to_csv(index=False, lineterminator="\n").encode("utf-8")
    ).hexdigest()
    return folds, membership, fold_sha256


def evaluate_grouped_cv(estimator, X, y, groups, ids, *, cv=None):
    """Measure train and validation metrics for an estimator on the shared folds."""
    folds, membership, fold_sha256 = grouped_fold_membership(X, y, groups, ids, cv=cv)
    rows = []
    started = time.perf_counter()
    for fold_number, (train_indices, validation_indices) in enumerate(folds, start=1):
        fitted = clone(estimator)
        fit_started = time.perf_counter()
        fitted.fit(X.iloc[train_indices], y.iloc[train_indices])
        fit_seconds = time.perf_counter() - fit_started
        train_metrics = regression_metrics(
            y.iloc[train_indices], fitted.predict(X.iloc[train_indices])
        )
        validation_metrics = regression_metrics(
            y.iloc[validation_indices], fitted.predict(X.iloc[validation_indices])
        )
        train_mae = train_metrics["mae_vnd"]
        validation_mae = validation_metrics["mae_vnd"]
        rows.append(
            {
                "fold": fold_number,
                "n_train": len(train_indices),
                "n_val": len(validation_indices),
                **validation_metrics,
                "train_mae_vnd": train_mae,
                "train_rmse_vnd": train_metrics["rmse_vnd"],
                "train_r2": train_metrics["r2"],
                "train_mape_pct": train_metrics["mape_pct"],
                "overfit_gap_vnd": validation_mae - train_mae,
                "overfit_ratio": validation_mae / train_mae if train_mae > 0 else None,
                "fit_seconds": fit_seconds,
            }
        )
    return pd.DataFrame(rows), {
        "fold_sha256": fold_sha256,
        "fold_count": len(folds),
        "evaluation_runtime_seconds": time.perf_counter() - started,
        "membership": membership,
    }


def summarize_grouped_cv(fold_scores, *, model_name, configuration, parameters):
    """Summarize per-fold metrics with sample standard deviation."""
    summary = {
        "model_name": model_name,
        "configuration": configuration,
        "n_folds": int(len(fold_scores)),
        "parameters_json": json.dumps(parameters, sort_keys=True, default=str),
    }
    for metric in SUMMARY_METRICS:
        values = pd.to_numeric(fold_scores[metric], errors="coerce")
        summary[f"{metric}_mean"] = values.mean()
        summary[f"{metric}_std"] = values.std(ddof=1)
    return summary


def run_randomized_search(
    candidate_pipeline,
    param_distributions,
    X,
    y,
    groups,
    *,
    n_iter=15,
    random_state=SEED,
    n_jobs=1,
):
    """Search one selected pipeline with GroupKFold and MAE as the selection score."""
    if not isinstance(n_iter, int) or n_iter < 1:
        raise ValueError("n_iter must be a positive integer.")
    if n_jobs != 1:
        raise ValueError("Use n_jobs=1 to keep the tuning resource budget predictable.")
    if len(X) != len(y) or len(X) != len(groups):
        raise ValueError("X, y, and groups must contain the same number of rows.")

    search = RandomizedSearchCV(
        estimator=clone(candidate_pipeline),
        param_distributions=param_distributions,
        n_iter=n_iter,
        scoring="neg_mean_absolute_error",
        cv=group_cv(groups),
        random_state=random_state,
        n_jobs=n_jobs,
        pre_dispatch=n_jobs,
        return_train_score=True,
        refit=False,
        error_score="raise",
    )
    started = time.perf_counter()
    search.fit(X, y, groups=groups)
    return search, time.perf_counter() - started


def tuning_run_id(
    selected_model_name,
    selection_reference,
    dataset_sha256,
    split_sha256,
    fold_sha256,
    param_distributions,
    *,
    n_iter=15,
    random_state=SEED,
    versions=None,
):
    """Build a stable run identifier from inputs and search configuration."""
    run_material = {
        "model_name": selected_model_name,
        "selection_reference": selection_reference,
        "dataset_sha256": dataset_sha256,
        "split_sha256": split_sha256,
        "fold_sha256": fold_sha256,
        "param_distributions": param_distributions,
        "n_iter": n_iter,
        "random_state": random_state,
        "versions": versions or {},
    }
    digest = hashlib.sha256(
        json.dumps(run_material, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()
    return f"tuning-{digest[:20]}"


def randomized_search_results(search, *, metadata):
    """Create a reproducible table with one record per sampled parameter set."""
    cv_results = pd.DataFrame(search.cv_results_)
    rows = []
    for index, result in cv_results.iterrows():
        row = {
            **metadata,
            "candidate_index": int(index),
            "rank_test_score": int(result["rank_test_score"]),
            "mean_validation_mae_vnd": -float(result["mean_test_score"]),
            "std_validation_mae_vnd": float(result["std_test_score"]),
            "mean_train_mae_vnd": -float(result["mean_train_score"]),
            "std_train_mae_vnd": float(result["std_train_score"]),
            "mean_fit_seconds": float(result["mean_fit_time"]),
            "std_fit_seconds": float(result["std_fit_time"]),
            "parameters_json": json.dumps(result["params"], sort_keys=True, default=str),
        }
        rows.append(row)
    return pd.DataFrame(rows).sort_values("rank_test_score").reset_index(drop=True)


def compare_tuning_configurations(baseline, tuned):
    """Return baseline/tuned summaries and the percent reduction in CV MAE."""
    baseline_mae = baseline["mae_vnd_mean"]
    tuned_mae = tuned["mae_vnd_mean"]
    improvement_pct = (
        (baseline_mae - tuned_mae) / baseline_mae * 100 if baseline_mae > 0 else None
    )
    before = {**baseline, "mae_improvement_pct": None}
    after = {**tuned, "mae_improvement_pct": improvement_pct}
    return pd.DataFrame([before, after])


def write_tuning_results(search_results, comparison, search_path, comparison_path):
    """Write both result tables without replacing earlier experiment artifacts."""
    search_path, comparison_path = Path(search_path), Path(comparison_path)
    collisions = [path for path in (search_path, comparison_path) if path.exists()]
    if collisions:
        raise FileExistsError("Refusing to overwrite: " + ", ".join(map(str, collisions)))
    for path in (search_path, comparison_path):
        path.parent.mkdir(parents=True, exist_ok=True)
    for table, path in ((search_results, search_path), (comparison, comparison_path)):
        with path.open("x", encoding="utf-8", newline="") as output_file:
            table.to_csv(output_file, index=False, lineterminator="\n", float_format="%.8f")


def compare(model, grid, X, y, groups):
    search = GridSearchCV(model, grid, scoring="neg_mean_absolute_error",
                          return_train_score=True, refit=False, error_score="raise",
                          cv=group_cv(groups), n_jobs=1)
    search.fit(X, y, groups=groups)
    scores = pd.DataFrame(search.cv_results_)
    out = scores[["params", "mean_fit_time", "rank_test_score"]].copy()
    out["train_mae_vnd"] = -scores.mean_train_score
    out["validation_mae_vnd"] = -scores.mean_test_score
    out["gap_vnd"] = out.validation_mae_vnd - out.train_mae_vnd
    out["ratio"] = out.validation_mae_vnd / out.train_mae_vnd.where(out.train_mae_vnd > 0)
    return out.sort_values("rank_test_score")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=DATA)
    parser.add_argument("--split-dir", type=Path, default=SPLIT)
    parser.add_argument("--official", action="store_true")
    parser.add_argument("--rf-grid", action="store_true")
    args = parser.parse_args()
    meta, X, y, groups, ids = training_data(args.dataset, args.split_dir, pilot=not args.official)
    print(meta["dataset_sha256"], meta["split_sha256"])
    models = dict(pipelines())
    if args.rf_grid:
        grid = {"model__n_estimators": [500], "model__min_samples_leaf": [1, 2, 4],
                "model__max_features": [1.0, 0.5, "sqrt"]}
        print(compare(models["random_forest"], grid, X, y, groups).to_string(index=False))
    else:
        for name in ("random_forest", "xgboost", "xgboost_fe"):
            print(name, compare(models[name], {}, X, y, groups).to_string(index=False))
