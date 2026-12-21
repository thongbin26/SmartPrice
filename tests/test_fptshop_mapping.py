from data.collection.crawl_fptshop import (
    _clean_interim_row,
    deduplicate_rows,
    load_completed_urls,
    map_spec_items,
    parse_chipset,
    parse_screen_size,
    parse_screen_type,
)
from data.collection.remap_latest_raw import extract_record_specs, is_feature_phone_record
from smartprice.config import COLUMNS


def test_fpt_bilingual_camera_labels_map_main_and_selfie_resolution():
    specs = [
        {"group": "Camera sau", "label": "Resolution", "value": "50.0 MP"},
        {"group": "Camera sau", "label": "Resolution", "value": "8.0 MP"},
        {"group": "Camera Selfie", "label": "Resolution camera", "value": "16.0 MP"},
    ]

    mapped, _ = map_spec_items(specs, 2026)

    assert mapped["rear_camera_mp"] == "50"
    assert mapped["front_camera_mp"] == "16"


def test_fpt_panel_type_does_not_accept_resolution_labels_or_placeholders():
    specs = [
        {"group": "Màn hình", "label": "Công nghệ màn hình", "value": "FHD+"},
        {"group": "Màn hình", "label": "Chuẩn màn hình", "value": "FHD+"},
        {"group": "Bộ xử lý", "label": "Phiên bản CPU", "value": "Đang cập nhật"},
        {"group": "Thông tin pin & sạc", "label": "Củ sạc kèm máy", "value": "45W"},
    ]

    mapped, _ = map_spec_items(specs, 2026)

    assert "screen_type" not in mapped
    assert "chipset" not in mapped
    assert "charging_watt" not in mapped
    assert parse_screen_type("FHD+") == ""
    assert parse_chipset("Đang cập nhật") == ""


def test_remapper_reads_current_spec_items_and_rejects_basic_phone():
    record = {
        "url": "https://fptshop.com.vn/dien-thoai/viettel-sumo-t2-4g",
        "product_type": "Android",
        "upc_display": "Viettel Sumo T2 4G",
        "spec_items": [
            {"group": "Màn hình", "label": "Kích thước màn hình", "value": "2.4 inch"},
            {"group": "Màn hình", "label": "Công nghệ màn hình", "value": "TFT LCD"},
            {"group": "RAM", "label": "RAM", "value": "6 GB"},
        ],
    }

    mapped = extract_record_specs(record, 2026)

    assert mapped["screen_size"] == "2.4"
    assert mapped["ram_gb"] == "6"
    assert is_feature_phone_record(record, mapped)
    assert parse_screen_size("2.4 inch") == "2.4"


def test_interim_cleaner_drops_sentinals_and_invalid_screen_type():
    row = {column: "" for column in COLUMNS}
    row.update(
        {
            "offer_id": "fptshop__benco-s1-pro-8-256",
            "model_family_id": "benco-s1-pro",
            "variant_id": "benco-s1-pro-8-256",
            "model_name": "Benco S1 Pro 8GB 256GB",
            "brand": "Benco",
            "chipset": "Đang cập nhật",
            "screen_type": "FHD+",
            "screen_size": "6.8",
            "ram_gb": "8",
            "storage_gb": "256",
            "retailer": "FPT Shop",
            "collected_at": "2026-12-18",
            "source_url": "https://fptshop.com.vn/dien-thoai/benco-s1-pro",
            "sale_price_vnd": "3790000",
        }
    )

    cleaned = _clean_interim_row(row)

    assert cleaned is not None
    assert cleaned["chipset"] == ""
    assert cleaned["screen_type"] == ""


def test_resume_checkpoint_reads_raw_and_event_jsonl(tmp_path):
    checkpoint = tmp_path / "checkpoint.jsonl"
    checkpoint.write_text(
        '{"url":"https://fptshop.com.vn/dien-thoai/a","variant_groups":[]}\n'
        '{"url":"https://fptshop.com.vn/dien-thoai/b?sku=2","status":"fetch_error"}\n'
        '{"url":"https://fptshop.com.vn/dien-thoai/c","status":"no_valid_price"}\n',
        encoding="utf-8",
    )

    assert load_completed_urls(checkpoint) == {
        "https://fptshop.com.vn/dien-thoai/a",
        "https://fptshop.com.vn/dien-thoai/c",
    }


def test_variant_merge_keeps_latest_offer_and_fills_only_missing_features():
    old = {column: "" for column in COLUMNS}
    old.update(
        {
            "offer_id": "fptshop__samsung-a56-8-256",
            "model_family_id": "samsung-a56",
            "variant_id": "samsung-a56-8-256",
            "model_name": "Samsung A56 8GB 256GB",
            "brand": "Samsung",
            "chipset": "Exynos 1580",
            "ram_gb": "8",
            "storage_gb": "256",
            "screen_size": "6.7",
            "retailer": "FPT Shop",
            "collected_at": "2026-12-18",
            "source_url": "https://fptshop.com.vn/dien-thoai/samsung-a56",
            "sale_price_vnd": "10000000",
        }
    )
    new = dict(old, chipset="", collected_at="2026-12-19", sale_price_vnd="9500000")

    [merged] = deduplicate_rows([old, new])

    assert merged["collected_at"] == "2026-12-19"
    assert merged["sale_price_vnd"] == "9500000"
    assert merged["chipset"] == "Exynos 1580"


def test_same_sku_alias_with_missing_ram_collapses_to_verified_configuration():
    old = {column: "" for column in COLUMNS}
    old.update(
        {
            "offer_id": "fptshop__iphone-15-128",
            "model_family_id": "iphone-15",
            "variant_id": "iphone-15-128",
            "model_name": "iPhone 15 128GB",
            "brand": "Apple",
            "storage_gb": "128",
            "screen_size": "6.1",
            "retailer": "FPT Shop",
            "collected_at": "2026-12-18",
            "source_url": "https://fptshop.com.vn/dien-thoai/iphone-15",
            "sale_price_vnd": "21990000",
        }
    )
    verified = dict(old, offer_id="fptshop__iphone-15-6-128", variant_id="iphone-15-6-128", ram_gb="6", collected_at="2026-12-19")

    [merged] = deduplicate_rows([old, verified])

    assert merged["ram_gb"] == "6"
    assert merged["variant_id"] == "iphone-15-6-128"
    assert merged["offer_id"] == "fptshop__iphone-15-6-128"
