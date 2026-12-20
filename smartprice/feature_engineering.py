"""TV3 owns this module; reusable, deterministic, sklearn-compatible feature engineering.

Design rules (docs/DATA_SCHEMA.md & docs/ML_PROTOCOL.md):
- 100% deterministic / stateless: no global statistics learned in fit() -> zero data leakage.
- Never uses target (sale_price_vnd) or identifier columns (offer_id, model_family_id, etc.).
- Safe against missing values, non-numeric strings, and division by zero (returns NaN).
- Plugs directly into TV2's `make_model_pipeline(..., feature_transformer=build_feature_transformer(),
  extra_numeric=EXTRA_NUMERIC, extra_categorical=EXTRA_CATEGORICAL)`.
"""
from __future__ import annotations

import re
import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, TransformerMixin

EXTRA_NUMERIC: tuple[str, ...] = (
    "pixel_count",
    "ppi",
    "phone_age_years",
    "storage_ram_ratio",
    "log2_storage_gb",
    "is_high_refresh",
    "is_fast_charging",
)

EXTRA_CATEGORICAL: tuple[str, ...] = (
    "chipset_family",
    "screen_tier",
)

ENGINEERED_FEATURES: tuple[str, ...] = EXTRA_NUMERIC + EXTRA_CATEGORICAL

_CHIPSET_PATTERNS: tuple[tuple[str, str], ...] = (
    (r"\bapple\b|\ba1[0-9]\b|\ba2[0-9]\b|\bbionic\b", "apple_a"),
    (r"snapdragon|qualcomm|\bsm\d{4}\b", "snapdragon"),
    (r"dimensity", "dimensity"),
    (r"exynos", "exynos"),
    (r"helio", "helio"),
    (r"unisoc|tiger\s*t\d|spreadtrum|\bsc\d{4}\b", "unisoc"),
    (r"kirin|hisilicon", "kirin"),
    (r"tensor", "tensor"),
    (r"mediatek|\bmt\d{4}\b", "mediatek_other"),
)


def _pos_float(series: pd.Series | None, index: pd.Index) -> pd.Series:
    if series is None:
        return pd.Series(np.nan, index=index, dtype=float)
    num = pd.to_numeric(series, errors="coerce").astype(float)
    return num.where(np.isfinite(num) & (num > 0), np.nan)


def extract_chipset_family(value) -> object:
    """Map raw chipset string to a normalized vendor/family bucket; NaN if missing."""
    if value is None or (isinstance(value, float) and np.isnan(value)) or value is pd.NA:
        return np.nan
    text = re.sub(r"[®™]", "", str(value)).strip().lower()
    if not text:
        return np.nan
    for pattern, family in _CHIPSET_PATTERNS:
        if re.search(pattern, text):
            return family
    return "other"


def extract_screen_tier(value) -> object:
    """Group detailed screen_type values into coarse display tiers; NaN if missing."""
    if value is None or (isinstance(value, float) and np.isnan(value)) or value is pd.NA:
        return np.nan
    text = str(value).strip().lower()
    if not text:
        return np.nan
    if "amoled" in text or "oled" in text:
        return "amoled_oled"
    if "lcd" in text or "ips" in text or "pls" in text or "tft" in text:
        return "lcd"
    return "other"


class SmartPriceFeatureEngineer(BaseEstimator, TransformerMixin):
    """Deterministic domain feature transformer (DataFrame -> DataFrame)."""

    def __init__(self, *, high_refresh_hz: float = 120.0, fast_charge_watt: float = 33.0):
        self.high_refresh_hz = high_refresh_hz
        self.fast_charge_watt = fast_charge_watt

    def fit(self, X, y=None):
        # Stateless by design: never learns statistics from X or y.
        self.is_fitted_ = True
        return self

    def transform(self, X) -> pd.DataFrame:
        df = X.copy() if isinstance(X, pd.DataFrame) else pd.DataFrame(X)
        idx = df.index

        res_w = _pos_float(df.get("resolution_width"), idx)
        res_h = _pos_float(df.get("resolution_height"), idx)
        screen_size = _pos_float(df.get("screen_size"), idx)
        ram_gb = _pos_float(df.get("ram_gb"), idx)
        storage_gb = _pos_float(df.get("storage_gb"), idx)
        refresh_rate = _pos_float(df.get("refresh_rate"), idx)
        charging_watt = _pos_float(df.get("charging_watt"), idx)
        release_year = _pos_float(df.get("release_year"), idx)

        # 1. Total screen pixel count (width * height)
        df["pixel_count"] = (res_w * res_h).astype(float)

        # 2. Pixel density (PPI = sqrt(w^2 + h^2) / screen_size_inch)
        diag_px = np.sqrt(np.square(res_w) + np.square(res_h))
        df["ppi"] = (diag_px / screen_size).astype(float)

        # 3. Phone age in years based on collected_at year - release_year
        if "collected_at" in df.columns:
            collected_year = pd.to_datetime(df["collected_at"], errors="coerce").dt.year.astype(float)
        else:
            collected_year = pd.Series(np.nan, index=idx, dtype=float)
        age = collected_year - release_year
        df["phone_age_years"] = age.where((age >= 0) & (age <= 25), np.nan).astype(float)

        # 4. Storage-to-RAM ratio (storage_gb / ram_gb)
        df["storage_ram_ratio"] = (storage_gb / ram_gb).astype(float)

        # 5. Log2 storage capacity (64->6, 128->7, 256->8, 512->9, 1024->10)
        df["log2_storage_gb"] = np.log2(storage_gb).astype(float)

        # 6. High refresh-rate indicator (>= 120 Hz)
        df["is_high_refresh"] = np.where(
            refresh_rate.notna(),
            (refresh_rate >= self.high_refresh_hz).astype(float),
            np.nan,
        )

        # 7. Fast charging indicator (>= 33 W)
        df["is_fast_charging"] = np.where(
            charging_watt.notna(),
            (charging_watt >= self.fast_charge_watt).astype(float),
            np.nan,
        )

        # 8. Normalized chipset family
        if "chipset" in df.columns:
            df["chipset_family"] = df["chipset"].map(extract_chipset_family).astype(object)
        else:
            df["chipset_family"] = pd.Series(np.nan, index=idx, dtype=object)

        # 9. Coarse screen technology tier
        if "screen_type" in df.columns:
            df["screen_tier"] = df["screen_type"].map(extract_screen_tier).astype(object)
        else:
            df["screen_tier"] = pd.Series(np.nan, index=idx, dtype=object)

        return df


def build_feature_transformer(
    *, high_refresh_hz: float = 120.0, fast_charge_watt: float = 33.0
) -> SmartPriceFeatureEngineer:
    """Return an unfitted sklearn-compatible transformer (DataFrame -> DataFrame)."""
    return SmartPriceFeatureEngineer(
        high_refresh_hz=high_refresh_hz,
        fast_charge_watt=fast_charge_watt,
    )
