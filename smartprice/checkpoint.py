"""Evaluate the checkpoint models on frozen train folds. Never fit on holdouts."""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
import sklearn
from sklearn.base import clone
from sklearn.dummy import DummyRegressor
from sklearn.ensemble import RandomForestRegressor
from sklearn.linear_model import Ridge

from .config import SEED
from .feature_engineering import EXTRA_CATEGORICAL, EXTRA_NUMERIC, build_feature_transformer
from .metrics import regression_metrics
from .preprocessing import make_model_pipeline
from .split import group_cv, load_partition
from .validate import load_dataset, validate_frame

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data/processed/pilot.csv"
SPLIT = ROOT / "data/splits/checkpoint_pilot"
OUT = ROOT / "results/metrics/checkpoint_pilot"
SCORES = ["mae_vnd", "rmse_vnd", "r2", "mape_pct", "train_mae_vnd"]


def pipelines(baseline_only=False):
    models = {"dummy_median": DummyRegressor(strategy="median"), "ridge": Ridge(alpha=1.0)}
    if not baseline_only:
        from xgboost import XGBRegressor
        models.update(
            random_forest=RandomForestRegressor(n_estimators=300, min_samples_leaf=2,
                                                random_state=SEED, n_jobs=1),
            xgboost=XGBRegressor(objective="reg:squarederror", n_estimators=200,
                                 learning_rate=0.05, max_depth=4, tree_method="hist",
                                 random_state=SEED, n_jobs=1),
        )
    for name, model in models.items():
        if name == "dummy_median":
            yield name, model
            continue
        yield name, make_model_pipeline(clone(model), scale_numeric=name == "ridge")
        if not baseline_only:
            yield name + "_fe", make_model_pipeline(
                clone(model), scale_numeric=name == "ridge",
                feature_transformer=build_feature_transformer(),
                extra_numeric=EXTRA_NUMERIC, extra_categorical=EXTRA_CATEGORICAL)


def training_data(dataset=DATA, split_dir=SPLIT, *, pilot=True):
    meta = json.loads((split_dir / "split_manifest.json").read_text(encoding="utf-8"))
    if bool(meta.get("pilot")) != pilot or meta.get("demo"):
        raise ValueError("Use the matching real-data mode and split.")
    errors = validate_frame(load_dataset(dataset), min_rows=1 if pilot else 1000)
    if errors:
        raise ValueError(errors)
    X, y, groups, ids = load_partition(dataset, split_dir, "train", allow_pilot=pilot)
    order = ids.argsort().to_numpy()
    return (meta, *(v.iloc[order].reset_index(drop=True) for v in (X, y, groups, ids)))


def experiment_digest(versions, baseline_only):
    """Identify the pipeline code, hyperparameters, environment and model selection."""
    digest = hashlib.sha256(json.dumps([versions, baseline_only], sort_keys=True).encode())
    for path in sorted(Path(__file__).parent.glob("*.py")):
        digest.update(path.name.encode() + b"\\0" + path.read_text(encoding="utf-8").encode())
    return digest.hexdigest()


def evaluate(dataset=DATA, split_dir=SPLIT, *, pilot=True, baseline_only=False):
    meta, X, y, groups, ids = training_data(dataset, split_dir, pilot=pilot)
    folds = list(group_cv(groups).split(X, y, groups))
    membership = pd.DataFrame({"offer_id": ids, "model_family_id": groups, "fold": 0})
    for k, (train, val) in enumerate(folds, 1):
        if set(groups.iloc[train]) & set(groups.iloc[val]):
            raise ValueError("Family overlap in CV")
        membership.loc[val, "fold"] = k
    fold_bytes = membership.to_csv(index=False, lineterminator="\n").encode()
    meta["fold_sha256"] = hashlib.sha256(fold_bytes).hexdigest()
    meta["versions"] = {"sklearn": sklearn.__version__, "numpy": np.__version__,
                        "pandas": pd.__version__}
    if not baseline_only:
        import xgboost
        meta["versions"]["xgboost"] = xgboost.__version__
    run = ("pilot" if pilot else "official") + "-" + "-".join(
        meta[k][:10] for k in ("dataset_sha256", "split_sha256", "fold_sha256"))
    meta["experiment_sha256"] = experiment_digest(meta["versions"], baseline_only)
    run += "-" + meta["experiment_sha256"][:12]
    meta["run_id"] = run
    rows = []
    for name, pipeline in pipelines(baseline_only):
        for k, (train, val) in enumerate(folds, 1):
            model = clone(pipeline).fit(X.iloc[train], y.iloc[train])
            metrics = regression_metrics(y.iloc[val], model.predict(X.iloc[val]))
            fitted = regression_metrics(y.iloc[train], model.predict(X.iloc[train]))
            rows.append(dict(run_id=run, model=name, fold=k, n_train=len(train), n_val=len(val),
                             families_val=groups.iloc[val].nunique(), **metrics,
                             train_mae_vnd=fitted["mae_vnd"]))
    scores = pd.DataFrame(rows)
    summary = scores.groupby(["run_id", "model"])[SCORES].agg(["mean", "std"])
    summary.columns = ["_".join(pair) for pair in summary.columns]
    return meta, membership, scores, summary.reset_index().sort_values("mae_vnd_mean")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=DATA)
    parser.add_argument("--split-dir", type=Path, default=SPLIT)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--official", action="store_true")
    parser.add_argument("--baseline-only", action="store_true")
    args = parser.parse_args()
    if args.official and not args.out:
        parser.error("Set a new --out for official results.")
    out = args.out or OUT.with_name("baseline_only" if args.baseline_only else OUT.name)
    if out.exists():
        parser.error("Output exists. Use a new --out directory to keep earlier results.")
    meta, membership, scores, summary = evaluate(
        args.dataset, args.split_dir, pilot=not args.official, baseline_only=args.baseline_only)
    # Keep the explicit fold IDs beside the private data, outside version control.
    fold_file = args.dataset.parent / (meta["run_id"] + "_folds.csv")
    if not fold_file.exists():
        membership.to_csv(fold_file, index=False, mode="x", lineterminator="\n")
    elif hashlib.sha256(fold_file.read_bytes()).hexdigest() != meta["fold_sha256"]:
        raise ValueError("Local fold file does not match this run")
    out.mkdir(parents=True)
    for name, table in [("cv_folds", scores), ("model_comparison", summary)]:
        table.to_csv(out / (name + ".csv"), index=False, lineterminator="\n", float_format="%.8f")
    (out / "manifest.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    print(summary.to_string(index=False))


if __name__ == "__main__":
    main()
