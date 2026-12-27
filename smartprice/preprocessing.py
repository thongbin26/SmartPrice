# Preprocessing dùng chung cho mọi mô hình (TV2)
# Dùng: pipe = make_model_pipeline(RandomForestRegressor(random_state=SEED))   # cây
#       pipe = make_model_pipeline(Ridge(), scale_numeric=True)                 # tuyến tính
#       pipe.fit(X_train, y_train); pipe.predict(X_new)    # X = các cột MODEL_INPUT thô
# Chỉ fit trong từng fold train, không fit trên toàn bộ dữ liệu.
import re

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import FunctionTransformer, OneHotEncoder, StandardScaler

from .config import BINARY, CATEGORICAL, NUMERIC

MIN_CATEGORY_COUNT = 3  # category xuất hiện < 3 lần trong fold train -> gộp thành "infrequent"


def to_float(X):
    # chữ / None / sai kiểu -> NaN
    df = pd.DataFrame(X)
    return df.apply(pd.to_numeric, errors="coerce").astype(float).to_numpy()


def clean_category(X):
    """Chuẩn hoá chữ để 'Samsung ', 'SAMSUNG', 'Snapdragon® 8' khớp nhau."""
    def norm(v):
        if v is None or (isinstance(v, float) and np.isnan(v)) or v is pd.NA:
            return np.nan
        s = re.sub(r"[®™]", "", str(v)).strip()
        s = re.sub(r"\s+", " ", s).lower()
        return s or np.nan
    df = pd.DataFrame(X).astype(object)
    return df.apply(lambda col: col.map(norm)).to_numpy(dtype=object)


def build_preprocessor(*, scale_numeric=False, extra_numeric=(), extra_categorical=()):
    """ColumnTransformer CHƯA fit.
    scale_numeric=True cho Ridge; cây (RF, XGBoost) không cần.
    extra_numeric / extra_categorical: cột mới từ feature của TV3."""
    # numeric: median + missing indicator (+ scale nếu cần)
    numeric_steps = [("to_float", FunctionTransformer(to_float, feature_names_out="one-to-one")),
                     ("impute", SimpleImputer(strategy="median", add_indicator=True,
                                              keep_empty_features=True))]
    if scale_numeric:
        numeric_steps.append(("scale", StandardScaler()))

    # binary: giá trị phổ biến nhất + missing indicator (has_ois thiếu ~78%)
    binary = Pipeline([("to_float", FunctionTransformer(to_float, feature_names_out="one-to-one")),
                       ("impute", SimpleImputer(strategy="most_frequent", add_indicator=True,
                                                keep_empty_features=True))])
    # category: one-hot, bỏ qua giá trị chưa gặp
    categorical = Pipeline([
        ("clean", FunctionTransformer(clean_category, feature_names_out="one-to-one")),
        ("impute", SimpleImputer(strategy="constant", fill_value="missing", keep_empty_features=True)),
        ("onehot", OneHotEncoder(handle_unknown="ignore", min_frequency=MIN_CATEGORY_COUNT,
                                 sparse_output=False)),
    ])
    return ColumnTransformer(
        [("num", Pipeline(numeric_steps), list(NUMERIC) + list(extra_numeric)),
         ("bin", binary, list(BINARY)),
         ("cat", categorical, list(CATEGORICAL) + list(extra_categorical))],
        remainder="drop",  # ID, URL, target, collected_at không vào mô hình
        verbose_feature_names_out=True,
    )


def make_model_pipeline(estimator, *, scale_numeric=False, feature_transformer=None,
                        extra_numeric=(), extra_categorical=()):
    """[feature TV3] -> preprocessor -> mô hình. predict() nhận input thô."""
    steps = []
    if feature_transformer is not None:
        steps.append(("features", feature_transformer))
    steps.append(("preprocess", build_preprocessor(scale_numeric=scale_numeric,
                                                   extra_numeric=extra_numeric,
                                                   extra_categorical=extra_categorical)))
    steps.append(("model", estimator))
    return Pipeline(steps)
