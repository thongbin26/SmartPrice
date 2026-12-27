import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from data.collection.merge_sources import family_slug, filter_and_dedup
from smartprice.checkpoint import evaluate, pipelines, training_data
from smartprice.config import MODEL_INPUT, TARGET
from smartprice.feature_engineering import ENGINEERED_FEATURES
from smartprice.offer import parse_price, parse_ram_storage, url_key
from smartprice.split import checksum, make_split
from smartprice.validate import load_dataset, validate_frame

FIXTURE = Path(__file__).parent / "fixtures/demo_offers.csv"


@pytest.mark.parametrize("amount", [12990000, "12990000.00", "12.990.000 ₫", "12,990,000.00"])
def test_quote(amount):
    assert parse_price({"offers": [None, {"price": amount}]}, "") == "12990000"


def test_bad_price_and_alternate_storage():
    assert not parse_price({"offers": {"price": "2500000.98"}}, "")
    assert not parse_price({}, "15.000.000đ 16.000.000đ")
    assert parse_ram_storage("X500 12GB/256GB + thẻ 512GB") == ("12", "256")
    assert parse_ram_storage("Phone 1TB") == ("", "1024")
    assert parse_ram_storage("Camon 30 (12+12GB/256GB)") == ("12", "256")


@pytest.mark.parametrize("brand,raw,expected", [
    ("Samsung", "galaxy-z-fold-8-ultra-giam-den-14-5tr", "samsung-galaxy-z-fold8-ultra"),
    ("Apple", "iphone-18-pro-gia-tu-38-99tr", "apple-iphone-18-pro"),
    ("Xiaomi", "xiaomi-xiaomi-poco-c95-pro", "xiaomi-poco-c95-pro"),
])
def test_family(brand, raw, expected):
    assert family_slug(raw, brand) == expected


def test_url_versus_variant():
    a = "https://store.vn/item/?id=1"
    b = "http://www.store.vn/item?id=1&utm_source=other#sku"
    assert url_key(a) == url_key(b) != url_key(a.replace("1", "2"))
    df = pd.read_csv(FIXTURE).iloc[:2].copy()
    df["source_url"] = [a, b]
    df["retailer"] = ["shop-a", "shop-b"]
    df["screen_size"] = 6
    df["storage_gb"] = 128
    assert (filter_and_dedup(df)["status"] == "duplicate:source_url").sum() == 1
    raw = load_dataset(FIXTURE)
    raw.loc[:1, "source_url"] = [a, b]
    assert "Duplicate product URL." in validate_frame(raw, min_rows=1, demo=True)


def test_model_contract_and_features():
    df = load_dataset(FIXTURE)
    X, y = df[MODEL_INPUT], df[TARGET].astype(float)
    for name, model in pipelines():
        model.fit(X, y)
        assert np.isfinite(model.predict(X.iloc[:2])).all()
        if name.endswith("_fe"):
            cols = model.named_steps["preprocess"].feature_names_in_
            used = {c for _, _, keys in model.named_steps["preprocess"].transformers_[:-1] for c in keys}
            assert set(ENGINEERED_FEATURES) <= set(cols) & used
            assert TARGET not in used


def test_pilot_guards_and_train_only(tmp_path, monkeypatch):
    df = load_dataset(FIXTURE)
    data = tmp_path / "data.csv"
    df.to_csv(data, index=False)
    split = make_split(df)
    split.to_csv(tmp_path / "splits.csv", index=False)
    manifest = dict(dataset_sha256=checksum(data), split_sha256=checksum(tmp_path / "splits.csv"),
                    pilot=True, demo=False)
    (tmp_path / "split_manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="matching"):
        training_data(data, tmp_path, pilot=False)
    with pytest.raises(ValueError, match="Synthetic"):
        training_data(data, tmp_path)
    # Exercise the evaluator only in this test. No fixture metrics are written.
    monkeypatch.setattr("smartprice.checkpoint.validate_frame", lambda *a, **kw: [])
    _, folds, scores, summary = evaluate(data, tmp_path, baseline_only=True)
    assert set(folds.offer_id) == set(split.query("split == 'train'").offer_id)
    assert folds.groupby("model_family_id").fold.nunique().max() == 1
    assert scores.groupby("model").n_val.sum().eq(len(folds)).all()
    assert set(summary.model) == {"dummy_median", "ridge"}
    split.loc[0, "split"] = "unassigned"
    split.to_csv(tmp_path / "splits.csv", index=False)
    manifest["split_sha256"] = checksum(tmp_path / "splits.csv")
    (tmp_path / "split_manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="partitions"):
        training_data(data, tmp_path)
    with data.open("a") as f:
        f.write("\n")
    with pytest.raises(ValueError, match="checksum"):
        training_data(data, tmp_path)
