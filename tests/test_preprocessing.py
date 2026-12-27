# Test cho smartprice/preprocessing.py
# Chạy: uv run pytest tests/test_preprocessing.py
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from sklearn.base import clone
from sklearn.ensemble import RandomForestRegressor
from sklearn.linear_model import Ridge
from sklearn.model_selection import cross_val_predict

from smartprice.config import BINARY, CATEGORICAL, GROUP, MODEL_INPUT, NUMERIC, SEED, TARGET
from smartprice.preprocessing import build_preprocessor, clean_category, make_model_pipeline
from smartprice.split import group_cv
from smartprice.validate import load_dataset

FIXTURE = Path(__file__).parent / "fixtures" / "demo_offers.csv"


@pytest.fixture
def data():
    df = load_dataset(FIXTURE)
    X = df[MODEL_INPUT].copy()  # dữ liệu thô như API gửi vào
    y = pd.to_numeric(df[TARGET])
    return X, y, df[GROUP]


# output không có NaN, không chứa ID hay target
def test_output_is_finite_and_has_no_id_or_target(data):
    X, y, _ = data
    pre = build_preprocessor().fit(X, y)
    Z = pre.transform(X)
    assert np.isfinite(Z).all()
    names = " ".join(pre.get_feature_names_out())
    for banned in [TARGET, "offer_id", "variant_id", GROUP, "source_url", "collected_at", "model_name"]:
        assert banned not in names


# category chưa gặp, dòng trống hết, sai kiểu đều không lỗi
def test_unseen_category_and_all_missing_row(data):
    X, y, _ = data
    pre = build_preprocessor().fit(X, y)
    new = X.iloc[[0]].copy()
    new[CATEGORICAL] = ["BRAND-NEVER-SEEN", "CHIP-NEVER-SEEN", "X", "Y", "Z"]
    empty = pd.DataFrame([{c: None for c in MODEL_INPUT}])
    bad_types = X.iloc[[1]].copy()
    bad_types["ram_gb"] = "not-a-number"
    for frame in (new, empty, bad_types):
        Z = pre.transform(frame)
        assert Z.shape == (1, len(pre.get_feature_names_out()))
        assert np.isfinite(Z).all()


# median chỉ học từ dòng fit, transform dữ liệu khác không làm đổi
def test_learns_only_from_fit_rows(data):
    X, y, _ = data
    train, other = X.iloc[:12], X.iloc[12:].copy()
    other["battery_mah"] = "99999"
    pre = build_preprocessor().fit(train)
    before = pre.named_transformers_["num"].named_steps["impute"].statistics_.copy()
    pre.transform(other)
    after = pre.named_transformers_["num"].named_steps["impute"].statistics_
    assert np.array_equal(before, after)
    expected = pd.to_numeric(train["battery_mah"]).median()
    assert before[NUMERIC.index("battery_mah")] == expected


# chỉ scale khi scale_numeric=True
def test_scaling_only_when_requested(data):
    X, _, _ = data
    tree = build_preprocessor(scale_numeric=False).fit(X)
    lin = build_preprocessor(scale_numeric=True).fit(X)
    assert "scale" not in tree.named_transformers_["num"].named_steps
    Z = lin.transform(X)[:, :len(NUMERIC)]
    assert np.allclose(Z.mean(axis=0), 0, atol=1e-9)


def test_category_cleanup():
    out = clean_category(pd.DataFrame({"c": ["Samsung ", "SAMSUNG", "Snapdragon® 8", None, "  "]}))
    assert list(out[:3, 0]) == ["samsung", "samsung", "snapdragon 8"]
    assert pd.isna(out[3, 0]) and pd.isna(out[4, 0])


# pipeline đầy đủ chạy được trong GroupKFold (RF và Ridge)
@pytest.mark.parametrize("estimator,scale", [(RandomForestRegressor(n_estimators=20, random_state=SEED), False),
                                             (Ridge(), True)])
def test_full_pipeline_group_cv_and_raw_predict(data, estimator, scale):
    X, y, groups = data
    pipe = make_model_pipeline(clone(estimator), scale_numeric=scale)
    pred = cross_val_predict(pipe, X, y, groups=groups, cv=group_cv(groups))  # fit lại mỗi fold
    assert pred.shape == y.shape and np.isfinite(pred).all()
    pipe.fit(X, y)
    assert np.isfinite(pipe.predict(X.iloc[:2])).all()


# mọi cột dùng trong preprocessor đều có trong config
def test_columns_present_in_config():
    pre = build_preprocessor()
    used = [c for _, _, cols in pre.transformers for c in cols]
    assert sorted(used) == sorted(NUMERIC + BINARY + CATEGORICAL)
