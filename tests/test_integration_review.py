import json
from pathlib import Path

import pandas as pd
import pytest

from data.collection.crawl_dienmaycholon import extract_offer
from data.collection.merge_sources import assign_ids
from smartprice.feature_engineering import build_feature_transformer


def test_s26_plus_group():
    df = pd.read_csv(Path(__file__).parent / "fixtures/demo_offers.csv").iloc[:2].copy()
    df["brand"] = "Samsung"
    df["model_family_id"] = "samsung-galaxy-s26-5g"
    df["model_name"] = ["Samsung Galaxy S26+ 5G", "Samsung Galaxy S26 5G"]
    assert assign_ids(df).model_family_id.tolist() == ["samsung-galaxy-s26-plus", "samsung-galaxy-s26"]


def test_unknown_feature_rejected():
    with pytest.raises(ValueError, match="Unknown engineered"):
        build_feature_transformer(selected_features=("sale_price_vnd",)).transform(pd.DataFrame())


@pytest.mark.parametrize("price,currency", [("NaN", "VND"), (-1, "VND"), ("1200", "USD")])
def test_bad_offer(price, currency):
    offer = dict(price=price, priceCurrency=currency, availability="InStock")
    product = {"@type": "Product", "offers": offer, "name": "Phone"}
    html = f'<script type="application/ld+json">{json.dumps(product)}</script><div isprice="1"><span>Mua ngay</span></div>'
    assert extract_offer("https://example.invalid/phone", html)[0] is None


@pytest.mark.parametrize("module", ["crawl_fptshop", "crawl_xtmobile"])
def test_tv4_offline_specs(module):
    from importlib import import_module
    parser = import_module("data.collection." + module)
    assert parser.parse_price_vnd("12.990.000 ₫") == 12990000
    assert parser.parse_storage_gb("1 TB") == "1024"
    assert parser.parse_battery_mah("5.000 mAh") == "5000"
    assert parser.parse_battery_mah("30 giờ") == ""
    assert parser.normalize_os("HiOS") != "iOS"
    assert parser.parse_has_ois("Không hỗ trợ OIS") == "0"
    assert parser.parse_has_ois("Camera chính") == ""
    assert parser.parse_has_5g("Không hỗ trợ 5G") == "0"


def test_restricted_source_stays_excluded():
    from data.collection.merge_sources import filter_and_dedup
    df = pd.read_csv(Path(__file__).parent / "fixtures/demo_offers.csv").iloc[:1].copy()
    df["retailer"] = "mobilecity"
    df["source_url"] = "https://mobilecity.vn/phone"
    assert filter_and_dedup(assign_ids(df)).iloc[0]["status"] == "rejected:source_review"
