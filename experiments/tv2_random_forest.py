"""Run from project root with python -m experiments.tv2_random_forest."""
import argparse
import hashlib
import json
import numpy as np
from pathlib import Path
from time import perf_counter

import pandas as pd
import sklearn
from sklearn.base import clone

from smartprice.checkpoint import ROOT, SCORES, pipelines, experiment_digest
from smartprice.config import GROUP, MODEL_INPUT, ROW_ID, TARGET
from smartprice.metrics import regression_metrics
from smartprice.validate import load_dataset, validate_frame


def join_folds(train, folds):
    if set(folds.columns) != {ROW_ID, "fold"} or folds.isna().any().any():
        raise ValueError("Invalid fold schema or missing assignment")
    if set(train[ROW_ID]) != set(folds[ROW_ID]):
        raise ValueError("Mismatched offer IDs")
    data = train.merge(folds, on=ROW_ID, validate="one_to_one")
    if data["fold"].value_counts().to_dict() != {k: 130 for k in range(1, 6)}:
        raise ValueError("Expected five folds of 130 offers for v1.2")
    if data.groupby(GROUP)["fold"].nunique().gt(1).any():
        raise ValueError("Family leakage across folds")
    return data


def read_package(folder):
    sums = {}
    for line in (folder / "SHA256SUMS.txt").read_text(encoding="utf-8-sig").splitlines():
        if not line.strip():
            continue
        digest, name = line.split()
        if name in sums:
            raise ValueError(f"Duplicate checksum for {name}")
        sums[name] = digest
    for name in ("README.txt", "train.csv", "folds.csv"):
        if name not in sums:
            raise ValueError(f"Missing checksum for {name}")
        if hashlib.sha256((folder / name).read_bytes()).hexdigest() != sums[name]:
            raise ValueError(f"Checksum mismatch for {name}")
    if "SmartPrice v1.2" not in (folder / "README.txt").read_text(encoding="utf-8"):
        raise ValueError("Expected SmartPrice v1.2")
    train = load_dataset(folder / "train.csv")
    errors = validate_frame(train, min_rows=650)
    if errors:
        raise ValueError(errors)
    return join_folds(train, pd.read_csv(folder / "folds.csv", dtype={ROW_ID: str})), sums


def run_id(hashes):
    versions = {"sklearn": sklearn.__version__, "numpy": np.__version__, "pandas": pd.__version__}
    inputs = [hashes["train.csv"], hashes["folds.csv"], experiment_digest(versions, False),
              hashlib.sha256(Path(__file__).read_bytes()).hexdigest()]
    return "v1.2-rf-" + hashlib.sha256(json.dumps(inputs).encode()).hexdigest()[:16]


def evaluate(data, *, diagnostics=None):
    base = dict(pipelines())["random_forest"]
    print(base.named_steps["model"])
    X, y = data[MODEL_INPUT], pd.to_numeric(data[TARGET])
    rows = []
    for k in range(1, 6):
        val = data["fold"].eq(k)
        model = clone(base)
        start = perf_counter()
        model.fit(X[~val], y[~val])
        elapsed = perf_counter() - start
        prediction = model.predict(X[val])
        scores = regression_metrics(y[val], prediction)
        if diagnostics is not None:
            errors = (y[val] - prediction).abs()
            diagnostics.append(dict(
                fold=k, offers=int(val.sum()), average_price_vnd=y[val].mean(),
                median_absolute_error_vnd=errors.median(),
                p90_absolute_error_vnd=errors.quantile(0.9),
                mean_prediction_minus_price_vnd=(prediction - y[val]).mean(),
                underpredicted_pct=100 * (prediction < y[val]).mean(),
            ))
        fit_scores = regression_metrics(y[~val], model.predict(X[~val]))
        rows.append(dict(fold=str(k), **scores, train_mae_vnd=fit_scores["mae_vnd"],
                         fit_seconds=elapsed, validation_families=data.loc[val, GROUP].nunique()))
    frame = pd.DataFrame(rows).set_index("fold")
    cols = SCORES + ["fit_seconds"]
    summary = frame[cols].agg(["mean", "std"])
    print(summary.to_string())
    return pd.concat([frame, summary]).rename_axis("fold").reset_index()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "results/metrics/random_forest_cv.csv")
    parser.add_argument("--diagnostics", type=Path, help="Optional aggregate validation errors by fold")
    args = parser.parse_args()
    if args.out.exists() or (args.diagnostics and
                             (args.diagnostics.exists() or args.diagnostics.resolve() == args.out.resolve())):
        parser.error("Choose distinct, unused output paths.")
    data, hashes = read_package(ROOT / "data/splits")
    diagnostics = []
    result = evaluate(data, diagnostics=diagnostics)
    result["model"] = "random_forest"
    result["run_id"] = run_id(hashes)
    result["train_sha256"] = hashes["train.csv"]
    result["folds_sha256"] = hashes["folds.csv"]
    result["sklearn"] = sklearn.__version__
    args.out.parent.mkdir(parents=True, exist_ok=True)
    if args.diagnostics:
        args.diagnostics.parent.mkdir(parents=True, exist_ok=True)
    result.to_csv(args.out, index=False, mode="x", lineterminator="\n")
    if args.diagnostics:
        pd.DataFrame(diagnostics).assign(run_id=result.run_id.iloc[0]).to_csv(
            args.diagnostics, index=False, mode="x", lineterminator="\n")
