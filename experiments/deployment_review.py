"""Compare fixed candidates on the published TRAIN folds. Export only aggregates."""
import argparse
from pathlib import Path
import json
import numpy as np
import pandas as pd
from sklearn.base import clone
from sklearn.metrics import r2_score
from experiments.tv1_evaluation import frozen_train, candidates
from experiments.tv4_price_audit import log_ridge
from smartprice.checkpoint import ROOT
from smartprice.config import TARGET, GROUP, MODEL_INPUT


def models():
    base = candidates()
    ridge = base["ridge_selected"]
    return {"ridge_selected": ridge, "xgboost_fe": base["xgboost_fe"],
            "ridge_selected_log": log_ridge(ridge, 10)}


def metrics(y, p):
    e = p - y
    a = np.abs(e)
    return dict(n=len(y), mae=a.mean(), rmse=np.sqrt(np.mean(e**2)), r2=r2_score(y, p) if len(y)>1 and np.ptp(y)>0 else None,
                mape=100*(a/y).mean(), bias=e.mean(), median_ae=np.median(a),
                p95_ae=np.percentile(a, 95), max_ae=a.max(), invalid=int((p.round() <= 0).sum()),
                above_segment_max=int((p > y.max()).sum()))


def run(data):
    X, y = data[MODEL_INPUT], data[TARGET].to_numpy(float)
    groups = data[GROUP]
    sparse = X.copy()
    keep = {"brand", "retailer", "collected_at", "ram_gb", "storage_gb", "battery_mah"}
    for col in set(X.columns) - keep:
        sparse[col] = np.nan
    complete = X[sorted(keep)].notna().all(axis=1).to_numpy()

    rows, predictions, summary = [], {}, {}
    for name, proto in models().items():
        pred = np.full(len(y), np.nan)
        sparse_pred = pred.copy()
        folds, fit_mae = [], []
        for k in range(1, 6):
            v = data.fold.eq(k).to_numpy()
            if v.sum() != 130 or set(groups[v]) & set(groups[~v]):
                raise ValueError("Invalid validation groups")
            m = clone(proto).fit(X[~v], y[~v])
            pred[v] = m.predict(X[v])
            sparse_pred[v] = m.predict(sparse[v])
            fit_mae.append(np.abs(m.predict(X[~v])-y[~v]).mean())
            folds.append(metrics(y[v], pred[v])["mae"])
            rows.append(dict(model=name, segment=f"fold{k}", **metrics(y[v], pred[v])))
        if not np.isfinite(pred).all():
            raise ValueError("Incomplete OOF predictions")
        if not np.isfinite(sparse_pred).all():
            raise ValueError("Non-finite sparse prediction")
        for label, prices in [("matched_full", pred), ("minimal_form", sparse_pred)]:
            rows.append(dict(model=name, segment=label, **metrics(y[complete], prices[complete])))
        predictions[name] = pred
        summary[name] = dict(**metrics(y, pred), fold_mae_sd=np.std(folds, ddof=1),
                            train_mae=np.mean(fit_mae), max_pred=pred.max(),
                            family_mae=pd.Series(abs(y-pred)).groupby(groups.to_numpy()).mean().mean())
        for brand in sorted(data.brand.dropna().unique()):
            v = data.brand.eq(brand).to_numpy(dtype=bool, na_value=False)
            rows.append(dict(model=name, segment=f"brand/{brand}", **metrics(y[v], pred[v])))
        extreme = pred > y.max()
        summary[name].update(extreme_families=int(groups[extreme].nunique()),
                             extreme_folds=sorted(data.fold[extreme].unique().tolist()),
                             max_error_fold=int(data.fold.iloc[np.argmax(abs(y-pred))]))
        for lo, hi in [(0,5),(5,10),(10,20),(20,40),(40,np.inf)]:
            v = (y >= lo*1e6) & (y < hi*1e6)
            rows.append(dict(model=name, segment=f"{lo}-{hi}M", **metrics(y[v], pred[v])))
    # Resample whole families with paired fixed OOF residuals, weighting each offer equally.
    diff = abs(predictions["ridge_selected_log"]-y) - abs(predictions["xgboost_fe"]-y)
    grouped = pd.Series(diff).groupby(groups.to_numpy()).agg(["sum", "size"])
    draw = np.random.default_rng(42).integers(len(grouped), size=(10000, len(grouped)))
    b = grouped["sum"].to_numpy()[draw].sum(1)/grouped["size"].to_numpy()[draw].sum(1)
    paired = dict(log_minus_xgb_mae=np.mean(diff), log_wins_families=int((grouped["sum"] < 0).sum()),
                  family_bootstrap_95=np.percentile(b, [2.5,97.5]).tolist())
    return summary, paired, pd.DataFrame(rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    folder = parser.parse_args().output
    data, ref = frozen_train(ROOT / "data/splits")
    summary, paired, rows = run(data)
    folder.mkdir(parents=True, exist_ok=False)
    report = dict(selected="ridge_selected_log", train_sha256=ref.train_sha256.iloc[0],
                  folds_sha256=ref.folds_sha256.iloc[0], pooled=summary, paired=paired)
    (folder / "summary.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    rows.to_csv(folder / "segments.csv", index=False, float_format="%.6f")
