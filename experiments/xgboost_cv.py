"""Evaluate the TV4 XGBoost pipelines on the five frozen TRAIN v1.2 folds."""
from __future__ import annotations

import argparse
import hashlib
import json
import platform
import time
from importlib.metadata import version
from pathlib import Path

import numpy as np
import pandas as pd
import sklearn
import xgboost
from sklearn.base import clone
from sklearn.model_selection import PredefinedSplit

from experiments import tv1_evaluation, tv2_random_forest
from smartprice.checkpoint import experiment_digest, pipelines
from smartprice.config import GROUP, MODEL_INPUT, ROW_ID, TARGET
from smartprice.metrics import regression_metrics

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_TRAIN_DIR = ROOT / "data/splits"
DEFAULT_OUTPUT = ROOT / "results/metrics/xgboost_cv.csv"
MODELS = ("xgboost", "xgboost_fe")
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


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _folds_and_fingerprint(data):
    folds = list(PredefinedSplit(data["fold"].to_numpy() - 1).split())
    groups = data[GROUP]
    for fold_number, (train_idx, val_idx) in enumerate(folds, start=1):
        train_groups = set(groups.iloc[train_idx])
        val_groups = set(groups.iloc[val_idx])
        if train_groups & val_groups:
            raise ValueError(f"Model family leakage detected in fold {fold_number}.")
    membership = data[[ROW_ID, GROUP, "fold"]].sort_values(ROW_ID)
    fold_bytes = membership.to_csv(index=False, lineterminator="\n").encode("utf-8")
    return folds, _sha256(fold_bytes)


def _overfit_ratio(train_mae: float, validation_mae: float) -> float | None:
    if train_mae == 0:
        return None
    return float(validation_mae / train_mae)


def run_xgboost_cv(
    train_dir: str | Path = DEFAULT_TRAIN_DIR,
    output_path: str | Path = DEFAULT_OUTPUT,
) -> tuple[pd.DataFrame, dict]:
    """Run both XGBoost variants on the frozen TRAIN v1.2 folds and write one CSV."""
    train_dir, output_path = Path(train_dir), Path(output_path)
    if output_path.exists() or output_path.is_symlink():
        raise FileExistsError(f"Refusing to overwrite existing result: {output_path}")

    data, reference = tv1_evaluation.frozen_train(train_dir)
    hashes = {name: reference[name].iloc[0] for name in ("train_sha256", "folds_sha256")}
    X, y = data[MODEL_INPUT], pd.to_numeric(data[TARGET])
    folds, membership_sha256 = _folds_and_fingerprint(data)
    versions = {
        "sklearn": sklearn.__version__,
        "xgboost": xgboost.__version__,
        "numpy": np.__version__,
        "pandas": pd.__version__,
        "python": platform.python_version(),
        **{name: version(name) for name in ("scipy", "joblib", "threadpoolctl")},
    }
    available = dict(pipelines())
    missing_models = [name for name in MODELS if name not in available]
    if missing_models:
        raise RuntimeError(f"Shared checkpoint pipelines are missing: {missing_models}")

    params = {
        name: available[name].named_steps["model"].get_params(deep=False)
        for name in MODELS
    }
    for configuration in params.values():
        # XGBoost uses NaN for missing values. Encode that parameter as valid JSON.
        if isinstance(configuration.get("missing"), float) and np.isnan(configuration["missing"]):
            configuration["missing"] = "NaN"

    code_digest = experiment_digest(versions, baseline_only=False)
    sources = (Path(__file__), Path(tv1_evaluation.__file__), Path(tv2_random_forest.__file__))
    run_material = json.dumps(
        {
            "shared_code": code_digest,
            "runner_sources": [path.read_text(encoding="utf-8") for path in sources],
            "params": params,
            "hashes": hashes,
            "membership_sha256": membership_sha256,
        },
        sort_keys=True,
        default=str,
    ).encode("utf-8")
    experiment_sha256 = _sha256(run_material)
    run_id = f"v1.2-xgboost-cv-{experiment_sha256[:16]}"
    provenance = {
        "run_id": run_id,
        "run_type": "official",
        "dataset_version": "v1.2",
        **hashes,
        "membership_sha256": membership_sha256,
    }

    rows = []
    for model_name in MODELS:
        pipeline = available[model_name]
        for fold_number, (train_idx, val_idx) in enumerate(folds, start=1):
            fitted = clone(pipeline)
            started = time.perf_counter()
            fitted.fit(X.iloc[train_idx], y.iloc[train_idx])
            fit_seconds = time.perf_counter() - started

            train_metrics = regression_metrics(
                y.iloc[train_idx], fitted.predict(X.iloc[train_idx])
            )
            validation_metrics = regression_metrics(
                y.iloc[val_idx], fitted.predict(X.iloc[val_idx])
            )
            rows.append(
                {
                    **provenance,
                    "model": model_name,
                    "fold": fold_number,
                    "n_train": len(train_idx),
                    "n_val": len(val_idx),
                    "families_val": data[GROUP].iloc[val_idx].nunique(),
                    **validation_metrics,
                    "train_mae_vnd": train_metrics["mae_vnd"],
                    "train_rmse_vnd": train_metrics["rmse_vnd"],
                    "train_r2": train_metrics["r2"],
                    "train_mape_pct": train_metrics["mape_pct"],
                    "overfit_gap_vnd": (
                        validation_metrics["mae_vnd"] - train_metrics["mae_vnd"]
                    ),
                    "overfit_ratio": _overfit_ratio(
                        train_metrics["mae_vnd"], validation_metrics["mae_vnd"]
                    ),
                    "fit_seconds": fit_seconds,
                    "model_params_json": json.dumps(
                        params[model_name], sort_keys=True, default=str
                    ),
                    **{f"{key}_version": value for key, value in versions.items()},
                }
            )

    scores = pd.DataFrame(rows)
    for model_name, indices in scores.groupby("model").groups.items():
        for metric in SUMMARY_METRICS:
            values = pd.to_numeric(scores.loc[indices, metric], errors="coerce")
            scores.loc[indices, f"{metric}_mean"] = values.mean()
            scores.loc[indices, f"{metric}_std"] = values.std(ddof=1)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with output_path.open("x", encoding="utf-8", newline="") as output_file:
            scores.to_csv(output_file, index=False, lineterminator="\n", float_format="%.8f")
    except FileExistsError as exc:
        raise FileExistsError(
            f"Refusing to overwrite existing result: {output_path}. Choose a new path."
        ) from exc

    metadata = {
        **provenance,
        "fold_count": len(folds),
        "models": list(MODELS),
        "versions": versions,
        "output_path": str(output_path),
    }
    return scores, metadata


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--train-dir", type=Path, default=DEFAULT_TRAIN_DIR)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    _, metadata = run_xgboost_cv(args.train_dir, args.out)
    print(json.dumps(metadata, indent=2))


if __name__ == "__main__":
    main()
