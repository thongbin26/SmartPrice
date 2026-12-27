"""Unit tests for TV3 feature engineering module (TV3-04)."""
from pathlib import Path
import numpy as np
import pandas as pd
from sklearn.base import clone
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import Ridge
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from smartprice.config import BINARY, CATEGORICAL, MODEL_INPUT, NUMERIC, TARGET
from smartprice.feature_engineering import (
    ENGINEERED_FEATURES,
    EXTRA_CATEGORICAL,
    EXTRA_NUMERIC,
    build_feature_transformer,
    extract_chipset_family,
    extract_screen_tier,
)
from smartprice.validate import load_dataset

FIXTURE = Path(__file__).parent / "fixtures" / "demo_offers.csv"


def test_transformer_runs_on_demo_fixture_without_target():
    df = load_dataset(FIXTURE)
    X = df[MODEL_INPUT].copy()
    assert TARGET not in X.columns

    ft = build_feature_transformer()
    out = ft.fit_transform(X)

    assert isinstance(out, pd.DataFrame)
    assert len(out) == len(X)
    for col in ENGINEERED_FEATURES:
        assert col in out.columns
    assert TARGET not in out.columns
    for col in EXTRA_NUMERIC:
        vals = out[col].dropna().to_numpy(dtype=float)
        assert np.all(np.isfinite(vals))


def test_edge_cases_zero_negative_and_missing():
    sample = pd.DataFrame(
        [
            {
                "brand": "Samsung",
                "chipset": "Snapdragon 8 Gen 3",
                "ram_gb": 0,
                "storage_gb": 256,
                "screen_size": 0,
                "screen_type": "Dynamic AMOLED 2X",
                "resolution_width": 1080,
                "resolution_height": 2340,
                "refresh_rate": 120,
                "rear_camera_mp": 50,
                "front_camera_mp": 12,
                "battery_mah": 5000,
                "charging_watt": 45,
                "has_5g": 1,
                "has_ois": 1,
                "is_foldable": 0,
                "os": "Android",
                "release_year": 2024,
                "retailer": "The Gioi Di Dong",
                "collected_at": "2026-12-14",
            },
            {
                "brand": "Apple",
                "chipset": None,
                "ram_gb": np.nan,
                "storage_gb": -128,
                "screen_size": np.nan,
                "screen_type": None,
                "resolution_width": np.nan,
                "resolution_height": np.nan,
                "refresh_rate": np.nan,
                "rear_camera_mp": np.nan,
                "front_camera_mp": np.nan,
                "battery_mah": np.nan,
                "charging_watt": np.nan,
                "has_5g": 1,
                "has_ois": np.nan,
                "is_foldable": 0,
                "os": "iOS",
                "release_year": 2030,  # future year -> invalid -> NaN
                "retailer": "Viettel Store",
                "collected_at": "2026-12-14",
            },
        ]
    )
    ft = build_feature_transformer()
    out = ft.fit_transform(sample)

    # Row 0: division by 0 handled safely
    assert np.isnan(out.loc[0, "ppi"])
    assert np.isnan(out.loc[0, "storage_ram_ratio"])
    assert out.loc[0, "pixel_count"] == 1080 * 2340
    assert out.loc[0, "phone_age_years"] == 2.0
    assert out.loc[0, "log2_storage_gb"] == 8.0
    assert out.loc[0, "is_high_refresh"] == 1.0
    assert out.loc[0, "is_fast_charging"] == 1.0
    assert out.loc[0, "chipset_family"] == "snapdragon"
    assert out.loc[0, "screen_tier"] == "amoled_oled"

    # Row 1: missing and invalid negative/future values become NaN
    for col in EXTRA_NUMERIC:
        assert np.isnan(out.loc[1, col])
    assert pd.isna(out.loc[1, "chipset_family"])
    assert pd.isna(out.loc[1, "screen_tier"])


def test_chipset_and_screen_tier_mapping():
    assert extract_chipset_family("Apple A18 Pro") == "apple_a"
    assert extract_chipset_family("MediaTek Dimensity 8300-Ultra") == "dimensity"
    assert extract_chipset_family("Exynos 1580") == "exynos"
    assert extract_chipset_family("MediaTek Helio G99") == "helio"
    assert extract_chipset_family("Unisoc T612") == "unisoc"
    assert extract_screen_tier("IPS LCD") == "lcd"
    assert extract_screen_tier("Super AMOLED") == "amoled_oled"


def test_stateless_and_sklearn_pipeline_compatible():
    df = load_dataset(FIXTURE)
    X = df[MODEL_INPUT].copy()
    y = pd.to_numeric(df[TARGET])

    ft = build_feature_transformer()
    ft_cloned = clone(ft)

    # Stateless check: fitting on subset vs full produces identical transform on row 0
    out_full = ft.fit(X).transform(X.iloc[[0]])
    out_sub = ft_cloned.fit(X.iloc[1:]).transform(X.iloc[[0]])
    pd.testing.assert_frame_equal(out_full, out_sub)

    # End-to-end Pipeline check (matches TV2's preprocessing interface)
    pre = ColumnTransformer(
        [
            ("num", Pipeline([("imp", SimpleImputer(strategy="median")), ("sc", StandardScaler())]),
             list(NUMERIC) + list(EXTRA_NUMERIC)),
            ("bin", SimpleImputer(strategy="most_frequent"), list(BINARY)),
            ("cat", Pipeline([("imp", SimpleImputer(strategy="constant", fill_value="missing")),
                              ("ohe", OneHotEncoder(handle_unknown="ignore", sparse_output=False))]),
             list(CATEGORICAL) + list(EXTRA_CATEGORICAL)),
        ],
        remainder="drop",
    )
    pipe = Pipeline([("features", build_feature_transformer()), ("pre", pre), ("model", Ridge())])
    pipe.fit(X.iloc[:-2], y.iloc[:-2])
    preds = pipe.predict(X.iloc[-2:])
    assert preds.shape == (2,) and np.all(np.isfinite(preds))


def test_ablation_presets_and_selected_features():
    from smartprice.feature_engineering import get_recommended_features

    df = load_dataset(FIXTURE)
    X = df[MODEL_INPUT].copy()

    lin_num, lin_cat = get_recommended_features("ridge")
    assert "pixel_count" in lin_num and "phone_age_years" not in lin_num
    assert lin_cat == ("screen_tier",)

    xgb_num, xgb_cat = get_recommended_features("xgboost")
    assert xgb_num == () and xgb_cat == ("chipset_family", "screen_tier")

    rf_num, rf_cat = get_recommended_features("random_forest")
    assert rf_num == () and rf_cat == ()

    ft_sel = build_feature_transformer(selected_features=xgb_num + xgb_cat)
    out = ft_sel.fit_transform(X)
    assert "chipset_family" in out.columns and "screen_tier" in out.columns
    assert "ppi" not in out.columns and "phone_age_years" not in out.columns
