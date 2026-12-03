"""Shared regression metrics in VND; use identical partitions for comparison."""
import numpy as np
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score


def regression_metrics(y_true, y_pred):
    y_true = np.asarray(y_true, dtype=float)
    y_pred = np.asarray(y_pred, dtype=float)
    if y_true.shape != y_pred.shape or y_true.ndim != 1 or not len(y_true):
        raise ValueError("Expected two nonempty aligned 1-D arrays.")
    if not np.isfinite(y_true).all() or not np.isfinite(y_pred).all() or (y_true <= 0).any():
        raise ValueError("Metrics require finite predictions and positive true prices.")
    return {"mae_vnd": float(mean_absolute_error(y_true, y_pred)),
            "rmse_vnd": float(np.sqrt(mean_squared_error(y_true, y_pred))),
            "r2": float(r2_score(y_true, y_pred)) if len(y_true) >= 2 and np.ptp(y_true) > 0 else None,
            "mape_pct": float(np.mean(np.abs((y_true-y_pred)/y_true))*100)}
