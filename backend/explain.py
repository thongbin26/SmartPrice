"""SHAP contributions of the served model, added up to the groups named in the release.

Linear models: exact values coef * (x - TRAIN mean). Tree models: shap.TreeExplainer.
"""
from collections import defaultdict

import numpy as np
from sklearn.compose import TransformedTargetRegressor
from sklearn.linear_model import Ridge

from smartprice.config import FEATURES


def inner_pipeline(pipeline):
    if isinstance(pipeline, TransformedTargetRegressor):
        if (pipeline.func is not np.log or pipeline.inverse_func is not np.exp
                or not isinstance(pipeline.regressor_[-1], Ridge)):
            raise ValueError("Unsupported target transform or regressor")
        return pipeline.regressor_
    return pipeline


def reference_shap(log_base, shifts):
    """Exact group Shapley values in VND relative to the transformed TRAIN mean.

    For each group i integrate its marginal over independent inclusion of every
    other group with probability t. The integrand is a polynomial of degree
    n-1, so ceil(n/2) Gauss-Legendre nodes suffice. No division by small factors.
    """
    nodes, weights = np.polynomial.legendre.leggauss((len(shifts) + 1) // 2)
    increments = np.expm1(shifts)
    factors = 1 + (nodes[:, None] + 1) / 2 * increments
    left = np.ones_like(factors)
    right = np.ones_like(factors)
    left[:, 1:] = np.cumprod(factors[:, :-1], axis=1)
    right[:, :-1] = np.cumprod(factors[:, :0:-1], axis=1)[:, ::-1]
    base = np.exp(log_base)
    return base, base * increments * ((weights / 2) @ (left * right))




MAX_GAP_VND = 100  # float32 inside XGBoost and rounding every group to whole đồng.
SOURCES = {name: (name,) for name in FEATURES} | {
    "pixel_count": ("resolution_width", "resolution_height"),
    "ppi": ("resolution_width", "resolution_height", "screen_size"),
    "phone_age_years": ("release_year",),
    "storage_ram_ratio": ("storage_gb", "ram_gb"),
    "log2_storage_gb": ("storage_gb",),
    "is_high_refresh": ("refresh_rate",),
    "is_fast_charging": ("charging_watt",),
    "chipset_family": ("chipset",),
    "screen_tier": ("screen_type",),
}


def group_of(column, field_groups):
    """'cat__brand_samsung', 'num__missingindicator_ram_gb' or 'num__ppi' -> the group of its raw fields."""
    name = column.split("__", 1)[1].removeprefix("missingindicator_")
    feature = max((f for f in SOURCES if name == f or name.startswith(f + "_")), key=len, default=None)
    if feature is None:
        raise ValueError(f"Unknown model column {column}")
    found = {field_groups[field] for field in SOURCES[feature]}
    if len(found) > 1:
        raise ValueError(f"{feature} mixes groups {sorted(found)}")
    return found.pop()


class Explainer:
    """Raises ValueError when this model cannot be explained faithfully."""

    def __init__(self, pipeline, release):
        inner = inner_pipeline(pipeline)
        log_target = inner is not pipeline
        pipeline = inner
        self.transform = pipeline[:-1].transform
        model = pipeline[-1]
        columns = list(pipeline[-2].get_feature_names_out())
        field_groups = {field: group.key for group in release.explanation_groups for field in group.fields}
        self.keys = [group.key for group in release.explanation_groups]
        self.column_groups = [group_of(column, field_groups) for column in columns]
        if hasattr(model, "coef_"):
            if release.feature_means is None or set(release.feature_means) != set(columns):
                raise ValueError("feature_means does not match the model columns")
            means = np.array([release.feature_means[column] for column in columns])
            self.method = "linear_shap"
            base = model.intercept_ + model.coef_ @ means
            self.split = lambda x: (base, model.coef_ * (x - means))
            if log_target:
                indices = [self.keys.index(key) for key in self.column_groups]
                self.column_groups = self.keys
                self.method = "log_ridge_group_shap"

                def split_log(x):
                    shifts = np.bincount(indices, weights=model.coef_ * (x - means), minlength=len(self.keys))
                    return reference_shap(base, shifts)
                self.split = split_log
        else:
            import shap  # Slow to import, and needed for tree models only.
            tree = shap.TreeExplainer(model)

            def split(x):
                values = tree.shap_values(x[None])[0]
                # Read afterwards: for XGBoost, shap corrects a rounded base value during that call.
                return np.ravel(tree.expected_value)[0], values
            self.method, self.split = "tree_shap", split

    def explain(self, frame, prediction):
        """None when the contributions do not add up to the price that is returned."""
        base, values = self.split(self.transform(frame)[0])
        totals = defaultdict(float)
        for group, value in zip(self.column_groups, values):
            totals[group] += float(value)
        base = round(float(base))
        parts = [{"group": key, "contribution": round(totals[key])} for key in self.keys]
        if abs(base + sum(p["contribution"] for p in parts) - prediction) > MAX_GAP_VND:
            return None
        return {"method": self.method, "unit": "vnd", "base_value": base, "contributions": parts}
