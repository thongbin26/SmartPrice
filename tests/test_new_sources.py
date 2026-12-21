from data.collection.crawl_xtmobile import (
    check_permission_evidence,
    clean_screen_type,
    deduplicate_rows,
    has_new_official_evidence,
    is_smartphone,
    is_used_or_imported,
    make_family_variant,
    merge_existing_rows,
    parse_vn_number,
    write_csv,
)
import pytest
from data.collection.crawl_fptshop import normalize_os, parse_storage_gb
from smartprice.config import COLUMNS


def test_used_and_non_smartphone_filters():
    assert is_used_or_imported("https://www.xtmobile.vn/iphone-cu")
    assert is_used_or_imported("Samsung Galaxy 99% like new")
    assert not is_used_or_imported("iPhone 17 Pro Max 256GB Chính Hãng VN/A")
    assert has_new_official_evidence("iPhone 17 Pro Max 256GB Chính Hãng VN/A", "")
    assert not has_new_official_evidence("Samsung Galaxy model 128GB", "")
    assert not is_smartphone("iPad mini tablet")
    assert not is_smartphone("Nokia phổ thông cục gạch")
    assert is_smartphone("Samsung Galaxy A17 5G")


def test_vietnamese_number_os_and_storage_normalization():
    assert parse_vn_number("5.000 mAh") == "5000"
    assert parse_vn_number("2.728 x 1.264") == "2728"
    assert parse_storage_gb("1 TB") == "1024"
    assert normalize_os("HiOS 15") == "Android"
    assert normalize_os("iOS 26") == "iOS"
    assert clean_screen_type("FHD+") == ""
    assert clean_screen_type("OLED LTPO") == "OLED LTPO"


def test_family_slug_and_color_variant_deduplication():
    family_a, variant_a = make_family_variant("iPhone 17 Pro Max 256GB Đen", "Apple", "", "256")
    family_b, variant_b = make_family_variant("iPhone 17 Pro Max 256GB Bạc", "Apple", "", "256")
    assert family_a == family_b == "iphone-17-pro-max"
    assert variant_a == variant_b == "iphone-17-pro-max-256gb"

    row = {column: "" for column in COLUMNS}
    row.update({
        "offer_id": "xtmobile__iphone-17-pro-max-256gb",
        "model_family_id": family_a,
        "variant_id": variant_a,
        "retailer": "XTmobile",
        "collected_at": "2026-12-18",
        "brand": "Apple",
    })
    richer = dict(row, chipset="Apple A19 Pro")
    result = deduplicate_rows([row, richer])
    assert len(result) == 1
    assert result[0]["chipset"] == "Apple A19 Pro"


def test_xtmobile_expansion_requires_documented_rights(tmp_path):
    with pytest.raises(SystemExit, match="blocked"):
        check_permission_evidence(None)
    evidence = tmp_path / "permission.json"
    evidence.write_text('{"source":"https://www.xtmobile.vn","automated_collection":true,"dataset_reuse":false,"grant_url":"https://www.xtmobile.vn/"}', encoding="utf-8")
    with pytest.raises(SystemExit, match="dataset reuse"):
        check_permission_evidence(evidence)


def test_xtmobile_batch_merge_preserves_previous_offers(tmp_path):
    path = tmp_path / "xtmobile.csv"
    old = {column: "" for column in COLUMNS}
    old.update(offer_id="xtmobile__old", variant_id="old", retailer="XTmobile", collected_at="2026-12-18")
    new = dict(old, offer_id="xtmobile__new", variant_id="new", collected_at="2026-12-21")
    write_csv([old], path)
    write_csv(merge_existing_rows([new], path), path)
    assert {row["variant_id"] for row in merge_existing_rows([], path)} == {"old", "new"}
