"""TRAIN-only price validity audit. No individual offers or model artifacts are exported."""
import argparse
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.base import clone
from sklearn.compose import TransformedTargetRegressor
from sklearn.model_selection import PredefinedSplit, cross_val_predict

from experiments.tv1_evaluation import candidates, frozen_train
from experiments.tv4_tuning import ALPHAS, MODEL
from smartprice.checkpoint import ROOT
from smartprice.config import GROUP, MODEL_INPUT, TARGET


def log_ridge(prototype, alpha):
    # The outer estimator returns VND, so all scoring is on the original price scale.
    return TransformedTargetRegressor(
        regressor=clone(prototype).set_params(model__alpha=alpha),
        func=np.log, inverse_func=np.exp, check_inverse=True,
    )


def audit(model, X, y, fold):
    cv = PredefinedSplit(fold.to_numpy() - 1)
    oof = cross_val_predict(model, X, y, cv=cv, n_jobs=1)
    fitted = clone(model).fit(X, y).predict(X)
    if not np.isfinite([oof, fitted]).all():
        raise ValueError("Non-finite prediction")
    invalid = np.rint(oof) <= 0
    bad_fit = np.rint(fitted) <= 0
    # Retain all rows in the metrics, including rejected prices.
    errors = np.abs(oof - y.to_numpy())
    folds = sorted(fold.unique())
    maes = [errors[fold == k].mean() for k in folds]
    return dict(train_invalid=int(bad_fit.sum()), oof_invalid=int(invalid.sum()),
                overlap=int((bad_fit & invalid).sum()),
                oof_invalid_by_fold="/".join(str(int(invalid[fold == k].sum())) for k in folds),
                mae_vnd_mean=np.mean(maes), mae_vnd_std=np.std(maes, ddof=1),
                mape_pct_mean=100 * np.mean(errors / y.to_numpy()),
                max_oof_vnd=np.max(oof))


def run(folder):
    data, _ = frozen_train(folder)
    X, y = data[MODEL_INPUT], pd.to_numeric(data[TARGET])
    if not (np.isfinite(y) & (y > 0)).all() or data.groupby(GROUP).fold.nunique().ne(1).any():
        raise ValueError("Non-positive target or family leakage")
    models = candidates()
    for name in (MODEL, "xgboost_fe"):
        yield dict(model=name, alpha=1 if name == MODEL else None,
                   **audit(models[name], X, y, data.fold))
    for alpha in ALPHAS:
        yield dict(model="ridge_selected_log", alpha=alpha,
                   **audit(log_ridge(models[MODEL], alpha), X, y, data.fold))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--train-dir", type=Path, default=ROOT / "data/splits")
    args = parser.parse_args()
    print(pd.DataFrame(run(args.train_dir)).to_csv(index=False, float_format="%.6f"), end="")
