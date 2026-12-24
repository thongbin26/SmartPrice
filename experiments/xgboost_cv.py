"""Official, train-only grouped cross-validation for the TV4 XGBoost task."""
from __future__ import annotations

import argparse
import hashlib
import json
import time
from pathlib import Path

import numpy as np
import pandas as pd
import sklearn
import xgboost
from sklearn.base import clone

from smartprice.checkpoint import experiment_digest, pipelines, training_data
from smartprice.metrics import regression_metrics
from smartprice.split import group_cv

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATASET = ROOT / "data/processed/dataset.csv"
DEFAULT_SPLIT_DIR = ROOT / "data/splits"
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


def _folds_and_fingerprint(X, y, groups, ids):
    folds = list(group_cv(groups).split(X, y, groups))
    membership = pd.DataFrame(
        {"offer_id": ids, "model_family_id": groups, "fold": 0}
    )
    for fold_number, (train_idx, val_idx) in enumerate(folds, start=1):
        train_groups = set(groups.iloc[train_idx])
        val_groups = set(groups.iloc[val_idx])
        if train_groups & val_groups:
            raise ValueError(f"Model family leakage detected in fold {fold_number}.")
        membership.loc[val_idx, "fold"] = fold_number
    fold_bytes = membership.to_csv(index=False, lineterminator="\n").encode("utf-8")
    return folds, membership, _sha256(fold_bytes)


def _overfit_ratio(train_mae: float, validation_mae: float) -> float | None:
    if train_mae == 0:
        return None
    return float(validation_mae / train_mae)


def _official_data(dataset_path: Path, split_dir: Path, *, official: bool):
    required = [dataset_path, split_dir / "splits.csv", split_dir / "split_manifest.json"]
    missing = [str(path) for path in required if not path.is_file()]
    if missing:
        raise FileNotFoundError(
            "TV4-05 input blocker; required file(s) not found: " + ", ".join(missing)
        )
    try:
        return training_data(dataset_path, split_dir, pilot=not official)
    except (ValueError, KeyError, json.JSONDecodeError) as exc:
        mode = "official" if official else "explicit pilot"
        raise ValueError(f"TV4-05 {mode} input validation failed: {exc}") from exc


def run_xgboost_cv(
    dataset_path: str | Path = DEFAULT_DATASET,
    split_dir: str | Path = DEFAULT_SPLIT_DIR,
    output_path: str | Path = DEFAULT_OUTPUT,
    *,
    official: bool = True,
) -> tuple[pd.DataFrame, dict]:
    """Run both XGBoost variants on train GroupKFold and write one CSV.

    Pilot mode must be explicitly requested and written to a separate output path.
    The standard xgboost_cv.csv path is reserved for official results.
    """
    dataset_path, split_dir, output_path = map(Path, (dataset_path, split_dir, output_path))
    if not official and output_path.resolve() == DEFAULT_OUTPUT.resolve():
        raise ValueError("Pilot output must use a path separate from xgboost_cv.csv.")

    manifest, X, y, groups, ids = _official_data(dataset_path, split_dir, official=official)
    folds, membership, fold_sha256 = _folds_and_fingerprint(X, y, groups, ids)
    versions = {
        "sklearn": sklearn.__version__,
        "xgboost": xgboost.__version__,
        "numpy": np.__version__,
        "pandas": pd.__version__,
    }
    available = dict(pipelines())
    missing_models = [name for name in MODELS if name not in available]
    if missing_models:
        raise RuntimeError(f"Shared checkpoint pipelines are missing: {missing_models}")

    params = {
        name: available[name].named_steps["model"].get_params(deep=False)
        for name in MODELS
    }
    code_digest = experiment_digest(versions, baseline_only=False)
    run_material = json.dumps(
        {
            "shared_code": code_digest,
            "runner_sha256": _sha256(Path(__file__).read_bytes()),
            "params": params,
            "fold_sha256": fold_sha256,
        },
        sort_keys=True,
        default=str,
    ).encode("utf-8")
    experiment_sha256 = _sha256(run_material)
    run_type = "official" if official else "pilot"
    run_id = (
        f"{run_type}-{manifest['dataset_sha256'][:10]}-"
        f"{manifest['split_sha256'][:10]}-{fold_sha256[:10]}-"
        f"{experiment_sha256[:12]}"
    )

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
                    "run_id": run_id,
                    "run_type": run_type,
                    "model": model_name,
                    "fold": fold_number,
                    "dataset_sha256": manifest["dataset_sha256"],
                    "split_sha256": manifest["split_sha256"],
                    "fold_sha256": fold_sha256,
                    "n_train": len(train_idx),
                    "n_val": len(val_idx),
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
        "run_id": run_id,
        "run_type": run_type,
        "dataset_sha256": manifest["dataset_sha256"],
        "split_sha256": manifest["split_sha256"],
        "fold_sha256": fold_sha256,
        "fold_count": len(folds),
        "models": list(MODELS),
        "versions": versions,
        "output_path": str(output_path),
    }
    return scores, metadata


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--split-dir", type=Path, default=DEFAULT_SPLIT_DIR)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument(
        "--pilot", action="store_true", help="Explicitly run a pilot to a separate output file."
    )
    args = parser.parse_args()
    _, metadata = run_xgboost_cv(
        args.dataset, args.split_dir, args.out, official=not args.pilot
    )
    print(json.dumps(metadata, indent=2))


if __name__ == "__main__":
    main()
