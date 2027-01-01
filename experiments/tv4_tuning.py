"""Tune TV1's Ridge candidate on the five frozen SmartPrice v1.2 TRAIN folds."""

import hashlib
import json
import platform
from dataclasses import dataclass
from importlib.metadata import version
from pathlib import Path
from time import perf_counter

import numpy as np
import pandas as pd
from sklearn.base import clone
from sklearn.model_selection import GridSearchCV, PredefinedSplit
from sklearn.pipeline import Pipeline

from experiments import grouped_diagnostics, tv1_evaluation, tv2_random_forest
from experiments.tv1_verify import read_report
from smartprice.checkpoint import ROOT, experiment_digest
from smartprice.config import GROUP, MODEL_INPUT, ROW_ID, TARGET

MODEL = "ridge_selected"
ALPHAS = (0.01, 0.03, 0.1, 0.3, 1, 3, 10, 30, 100, 300, 1000)
FOLDS = (1, 2, 3, 4, 5)
SCORING = "neg_mean_absolute_error"
PIPELINE_LIBRARIES = ("scikit-learn", "numpy", "pandas", "scipy", "joblib", "threadpoolctl")
METRICS = ["mae_vnd", "rmse_vnd", "r2", "mape_pct"]
SEARCH_CSV = "ridge_tuning_cv.csv"
COMPARISON_CSV = "tuning_comparison.csv"


@dataclass(frozen=True)
class TuningRun:
    pipeline: Pipeline
    train: pd.DataFrame
    metadata: dict
    best_params: dict
    grid: pd.DataFrame
    comparison: pd.DataFrame


def run_id(hashes, versions, parameters):
    sources = (Path(__file__), Path(grouped_diagnostics.__file__),
               Path(tv1_evaluation.__file__), Path(tv2_random_forest.__file__))
    material = {
        "hashes": hashes,
        "versions": versions,
        "parameters": parameters,
        "shared_code": experiment_digest(versions, baseline_only=False),
        "runner_sources": [path.read_text(encoding="utf-8") for path in sources],
    }
    digest = hashlib.sha256(json.dumps(material, sort_keys=True, default=str).encode()).hexdigest()
    return f"v1.2-ridge-tuning-{digest[:16]}"


def fit_grid(pipeline, X, y, cv):
    search = GridSearchCV(
        pipeline, {"model__alpha": ALPHAS}, cv=cv, scoring=SCORING,
        refit=True, n_jobs=1, error_score="raise",
    )
    started = perf_counter()
    search.fit(X, y)
    return search, perf_counter() - started


def grid_table(search, metadata):
    results = search.cv_results_
    columns = [f"validation_mae_vnd_fold_{fold}" for fold in FOLDS]
    scores = pd.DataFrame({
        column: -results[f"split{index}_test_score"] for index, column in enumerate(columns)
    })
    if (search.n_splits_ != len(FOLDS) or len(scores) != len(ALPHAS)
            or not np.isfinite(scores.to_numpy()).all()):
        raise ValueError("Expected a finite score for each of 11 alphas on all five folds")
    return scores.assign(
        **metadata,
        alpha=[params["model__alpha"] for params in results["params"]],
        rank_test_score=results["rank_test_score"],
        validation_mae_vnd_mean=scores.mean(axis=1),
        validation_mae_vnd_std=scores.std(axis=1, ddof=1),
        mean_fit_seconds=results["mean_fit_time"],
    ).sort_values("rank_test_score", kind="stable").reset_index(drop=True)


def compare_configurations(prototype, best_params, X, y, train, cv, grid, tv1_scores, metadata):
    baseline_params = {"model__alpha": prototype.get_params()["model__alpha"]}
    if baseline_params != {"model__alpha": 1}:
        raise ValueError(f"Expected TV1 baseline alpha=1, got {baseline_params}")

    evaluated = {}
    summaries = []
    for configuration, params in (("baseline", baseline_params), ("tuned", best_params)):
        alpha = params["model__alpha"]
        if alpha not in evaluated:
            pipeline = clone(prototype).set_params(**params)
            scores, timing = grouped_diagnostics.evaluate_grouped_cv(
                pipeline, X, y, train[GROUP], train[ROW_ID], cv=cv,
            )
            search_columns = [f"validation_mae_vnd_fold_{fold}" for fold in FOLDS]
            np.testing.assert_allclose(
                scores["mae_vnd"], grid.loc[grid.alpha.eq(alpha), search_columns].iloc[0],
                rtol=1e-8, err_msg=f"Grid and repeated CV differ for alpha={alpha}",
            )
            evaluated[alpha] = scores, timing["evaluation_runtime_seconds"]
        scores, elapsed = evaluated[alpha]
        summary = grouped_diagnostics.summarize_grouped_cv(
            scores, model_name=MODEL, configuration=configuration, parameters=params,
        )
        summaries.append({**metadata, **summary, "alpha": alpha, "cv_seconds": elapsed})

    published = tv1_scores.loc[tv1_scores.model.eq(MODEL)].set_index("fold").loc[list(FOLDS)]
    np.testing.assert_allclose(
        evaluated[1][0][METRICS], published[METRICS], rtol=1e-8, atol=1e-10,
        err_msg="Recomputed Ridge alpha=1 differs from TV1 on the published folds",
    )
    return grouped_diagnostics.compare_tuning_configurations(*summaries)


def tune(train_dir):
    train, reference = tv1_evaluation.frozen_train(Path(train_dir))
    tv1_run, tv1_scores, _ = read_report(ROOT / "results/metrics")
    hashes = {name: reference[name].iloc[0] for name in ("train_sha256", "folds_sha256")}
    versions = {name: version(name) for name in (*PIPELINE_LIBRARIES, "xgboost")}
    versions["python"] = platform.python_version()
    prototype = tv1_evaluation.candidates()[MODEL]
    parameters = {
        "alphas": ALPHAS, "cv": "PredefinedSplit", "scoring": SCORING, "n_jobs": 1,
        "refit": True, "ridge": prototype.named_steps["model"].get_params(),
    }
    metadata = {
        "run_id": run_id(hashes, versions, parameters), "dataset_version": "v1.2",
        "tv1_run_id": tv1_run["run_id"], **hashes,
        "libraries_json": json.dumps(versions, sort_keys=True),
    }
    X, y = train[MODEL_INPUT], pd.to_numeric(train[TARGET])
    cv = PredefinedSplit(train.fold.to_numpy() - 1)
    search, elapsed = fit_grid(prototype, X, y, cv)
    pipeline = search.best_estimator_
    scaler = pipeline.named_steps["preprocess"].named_transformers_["num"].named_steps["scale"]
    if len(X) != 650 or not np.all(scaler.n_samples_seen_ == len(X)):
        raise ValueError("The refitted Ridge pipeline did not see all 650 TRAIN offers")
    metadata.update(
        best_params_json=json.dumps(search.best_params_, sort_keys=True),
        grid_seconds=elapsed, refit_seconds=search.refit_time_,
    )
    grid = grid_table(search, metadata)
    comparison = compare_configurations(
        prototype, search.best_params_, X, y, train, cv, grid, tv1_scores, metadata,
    )
    return TuningRun(pipeline, train, metadata, search.best_params_, grid, comparison)
