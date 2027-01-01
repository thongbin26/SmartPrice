"""SHAP contributions of the served model, added up to the groups named in the release.

Linear models: exact values coef * (x - TRAIN mean). Tree models: shap.TreeExplainer.
"""
from collections import defaultdict

import numpy as np

from smartprice.config import FEATURES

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
