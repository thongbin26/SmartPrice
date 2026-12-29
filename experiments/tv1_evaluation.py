"""TV1-07/08. Only the four files in the v1.2 TRAIN package are inputs."""
import argparse
import hashlib
import json
import platform
from importlib.metadata import version
from pathlib import Path
from time import perf_counter

import numpy as np
import pandas as pd
from sklearn.base import clone

from experiments.tv2_random_forest import read_package
from smartprice.checkpoint import ROOT, pipelines, experiment_digest
from smartprice.config import GROUP, MODEL_INPUT, TARGET, SEED
from smartprice.feature_engineering import build_feature_transformer, get_recommended_features
from smartprice.metrics import regression_metrics
from smartprice.preprocessing import make_model_pipeline

METRICS = ["mae_vnd", "rmse_vnd", "r2", "mape_pct", "train_mae_vnd", "bias_vnd", "fit_seconds"]


def candidates():
    models = dict(pipelines())
    for name in ("ridge", "xgboost"):
        num, cat = get_recommended_features(name)
        models[name + "_selected"] = make_model_pipeline(
            clone(models[name].named_steps["model"]), scale_numeric=name == "ridge",
            feature_transformer=build_feature_transformer(selected_features=num + cat),
            extra_numeric=num, extra_categorical=cat)
    return models


def frozen_train(folder):
    df, sums = read_package(folder)
    reference = pd.read_csv(ROOT / "results/metrics/random_forest_cv.csv")
    for name in ("train", "folds"):
        if not reference[name + "_sha256"].eq(sums[name + ".csv"]).all():
            raise ValueError("Package differs from frozen TV2 reference")
    if df[GROUP].nunique() != 139 or df[GROUP].isna().any():
        raise ValueError("Unexpected training groups")
    return df, reference


def summarize(scores):
    table = scores.groupby("model")[METRICS].agg(["mean", "std"])
    table.columns = ["_".join(pair) for pair in table.columns]
    base = table.loc["dummy_median", "mae_vnd_mean"]
    table["mae_gain_pct"] = 100 * (1 - table.mae_vnd_mean / base)
    return table.sort_values(["mae_vnd_mean", "mae_vnd_std", "rmse_vnd_mean"]).reset_index()


def run(folder, dest):
    if dest.exists():
        raise FileExistsError(dest)
    df, reference = frozen_train(folder)
    versions = {n: version(n) for n in ("numpy", "pandas", "scipy", "scikit-learn", "xgboost", "joblib")}
    versions["python"] = platform.python_version()
    material = experiment_digest(versions, False) + Path(__file__).read_text(encoding="utf-8")
    material += Path(__file__).with_name("tv2_random_forest.py").read_text(encoding="utf-8")
    material += reference.train_sha256.iloc[0] + reference.folds_sha256.iloc[0]
    rid = "v1.2-cv-" + hashlib.sha256(material.encode()).hexdigest()[:16]
    X, y = df[MODEL_INPUT], pd.to_numeric(df[TARGET])
    rows = []
    for name, proto in candidates().items():
        for k in range(1, 6):
            val = df.fold.eq(k)
            model = clone(proto)
            start = perf_counter()
            model.fit(X[~val], y[~val])
            elapsed = perf_counter() - start
            pred = model.predict(X[val])
            rows.append(dict(run_id=rid, model=name, fold=k, n_train=int((~val).sum()),
                             n_val=int(val.sum()), families_val=df.loc[val, GROUP].nunique(),
                             **regression_metrics(y[val], pred), fit_seconds=elapsed,
                             train_mae_vnd=regression_metrics(y[~val], model.predict(X[~val]))["mae_vnd"],
                             bias_vnd=float(np.mean(pred - y[val].to_numpy()))))
    scores = pd.DataFrame(rows)
    if not np.isfinite(scores[METRICS]).all().all():
        raise ValueError("Invalid CV scores")
    rf = scores[scores.model.eq("random_forest")].set_index("fold")
    expected = reference.set_index("fold").loc[list("12345")]
    np.testing.assert_allclose(rf[METRICS[:5]], expected[METRICS[:5]], rtol=1e-8)
    summary = summarize(scores)
    summary.insert(0, "run_id", rid)
    manifest = dict(run_id=rid, versions=versions, seed=SEED, groups=139, rows=650,
                    partition="train", folds=5, reference="random_forest_cv.csv",
                    selection="minimum mean validation MAE, then MAE std and RMSE",
                    candidate=summary.iloc[0].model)
    dest.mkdir(parents=True, exist_ok=False)
    scores.to_csv(dest / "tv1_cv_folds.csv", index=False)
    summary.to_csv(dest / "model_comparison.csv", index=False)
    (dest / "tv1_run.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(summary.to_string(index=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--train-dir", type=Path, default=ROOT / "data/splits")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    run(args.train_dir, args.out)
