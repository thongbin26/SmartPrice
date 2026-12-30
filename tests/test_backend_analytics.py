"""Analytics endpoints. Offers here are synthetic; model scores are the published ones."""
import hashlib
import shutil

import pandas as pd
import pytest
from fastapi.testclient import TestClient

import backend.analytics
from backend.analytics import MarketFilters, market_summary
from backend.main import create_app
from smartprice.checkpoint import ROOT

M = 1_000_000


def offers():
    # Brand A: 5 offers; brand B: 4 offers, one without RAM, two without release year.
    rows = [("A", "shop-1", "8", "128", 2, "fam-a", "2025"), ("A", "shop-2", "8", "128", 4, "fam-a", "2025"),
            ("A", "shop-1", "8", "256", 6, "fam-a", "2025"), ("A", "shop-2", "8", "256", 8, "fam-a2", "2025"),
            ("A", "shop-1", "12", "256", 10, "fam-a2", "2025"), ("B", "shop-1", "12", "256", 13, "fam-b", "2024"),
            ("B", "shop-1", "12", "512", 14, "fam-b", "2024"), ("B", "shop-1", "12", "512", 15, "fam-b", pd.NA),
            ("B", "shop-3", pd.NA, "128", 16, "fam-b", pd.NA)]
    df = pd.DataFrame(rows, columns=["brand", "retailer", "ram_gb", "storage_gb", "price", "model_family_id",
                                     "release_year"])
    df["sale_price_vnd"] = (df.pop("price") * M).astype(str)
    df["variant_id"] = df.model_family_id + "-" + df.ram_gb.fillna("x") + "-" + df.storage_gb
    df["collected_at"] = ["2026-12-05"] * 8 + ["2026-12-20"]
    return df


def summary(**filters):
    return market_summary(offers(), MarketFilters(**filters))


def test_summary_of_all_offers():
    result = summary()
    assert result["source"] == {"dataset_version": "v1.2", "partition": "train",
                                "date_from": "2026-12-05", "date_to": "2026-12-20"}
    assert result["counts"] == {"offers": 9, "variants": 7, "families": 3, "retailers": 3}
    assert result["price"] == {"median_vnd": 10 * M, "q1_vnd": 6 * M, "q3_vnd": 14 * M}


def test_histogram_starts_at_zero_and_a_boundary_price_goes_to_the_upper_bin():
    histogram = summary()["histogram"]
    assert histogram["bin_width_vnd"] == 4 * M
    assert [(b["from_vnd"], b["to_vnd"], b["offers"]) for b in histogram["bins"]] == [
        (0, 4 * M, 1), (4 * M, 8 * M, 2), (8 * M, 12 * M, 2), (12 * M, 16 * M, 3), (16 * M, 20 * M, 1)]


def test_histogram_keeps_empty_bins():
    df = offers()
    df.loc[df.brand.eq("B"), "sale_price_vnd"] = str(30 * M)
    bins = market_summary(df, MarketFilters())["histogram"]["bins"]
    assert [b["offers"] for b in bins] == [1, 2, 2, 0, 0, 0, 0, 4]


def test_group_under_five_offers_keeps_counts_but_hides_price():
    a, b = summary()["by_brand"]
    assert a == {"key": "A", "label": "A", "offers": 5, "variants": 4, "families": 2,
                 "median_vnd": 6 * M, "q1_vnd": 4 * M, "q3_vnd": 8 * M}
    assert b == {"key": "B", "label": "B", "offers": 4, "variants": 3, "families": 1,
                 "median_vnd": None, "q1_vnd": None, "q3_vnd": None}


def test_retailers_are_ordered_by_number_of_offers():
    assert [(g["key"], g["offers"]) for g in summary()["by_retailer"]] == [("shop-1", 6), ("shop-2", 2), ("shop-3", 1)]


def test_retailers_carry_the_name_people_know():
    df = offers()
    df.loc[df.retailer.eq("shop-1"), "retailer"] = "minhtuan"
    assert [(g["key"], g["label"]) for g in market_summary(df, MarketFilters())["by_retailer"]] == [
        ("minhtuan", "Minh Tuấn Mobile"), ("shop-2", "shop-2"), ("shop-3", "shop-3")]


def test_offers_without_ram_stay_in_the_configuration_table():
    groups = summary()["by_ram_storage"]
    assert [(g["ram_gb"], g["storage_gb"], g["offers"]) for g in groups] == [
        (8, 128, 2), (8, 256, 2), (12, 256, 2), (12, 512, 2), (None, 128, 1)]


def test_missing_release_year_is_counted_not_dropped_silently():
    years = summary()["by_release_year"]
    assert years["missing_offers"] == 2
    assert [(g["release_year"], g["offers"]) for g in years["items"]] == [(2024, 2), (2025, 5)]


def test_same_filter_means_or_and_different_filters_mean_and():
    assert summary(brand=["A", "B"], ram_gb=[12])["counts"]["offers"] == 4
    assert summary(brand=["A"], ram_gb=[8, 12], storage_gb=[256])["counts"]["offers"] == 3


def test_source_dates_describe_train_not_the_selection():
    assert summary(brand=["A"])["source"]["date_to"] == "2026-12-20"


def test_selection_under_five_offers_has_no_price_or_histogram():
    result = summary(brand=["B"])
    assert (result["counts"]["offers"], result["price"], result["histogram"]) == (4, None, None)


def test_no_match_is_an_empty_result():
    result = summary(brand=["Z"])
    assert result["counts"] == {"offers": 0, "variants": 0, "families": 0, "retailers": 0}
    assert result["price"] is None and result["by_brand"] == [] and result["by_ram_storage"] == []
    assert result["by_release_year"] == {"missing_offers": 0, "items": []}


@pytest.fixture
def market_client(monkeypatch, tmp_path):
    monkeypatch.setattr(backend.analytics, "frozen_train", lambda folder: (offers(), None))
    with TestClient(create_app(release_path=tmp_path / "none.json", train_dir=tmp_path)) as client:
        yield client


def test_market_endpoint_works_without_a_model(market_client):
    assert market_client.get("/health").status_code == 503
    response = market_client.get("/analytics/market?brand=A&brand=B&ram_gb=12")
    assert response.status_code == 200
    assert response.json()["counts"]["offers"] == 4
    assert response.json()["filters"] == {"brand": ["A", "B"], "retailer": [], "ram_gb": [12], "storage_gb": []}


@pytest.mark.parametrize("query, field", [("ram_gb=big", "ram_gb"), ("storage_gb=nan", "storage_gb"),
                                          ("ram_gb=0", "ram_gb"), ("brands=A", "brands")])
def test_market_rejects_bad_filters(market_client, query, field):
    response = market_client.get("/analytics/market?" + query)
    assert response.status_code == 422
    assert [f["field"] for f in response.json()["error"]["fields"]] == [field]


def test_market_response_has_no_offer_level_data(market_client):
    text = market_client.get("/analytics/market").text
    assert "fam-a" not in text and "source_url" not in text


@pytest.mark.parametrize("package", ["absent", "bad checksum", "not the frozen package"])
def test_market_is_unavailable_without_the_frozen_package(tmp_path, package):
    if package != "absent":
        content = {"README.txt": b"SmartPrice v1.2", "train.csv": b"offer_id\n", "folds.csv": b"offer_id,fold\n"}
        for name, data in content.items():
            (tmp_path / name).write_bytes(data)
        lines = [f"{hashlib.sha256(d).hexdigest()}  {n}" for n, d in content.items()]
        (tmp_path / "SHA256SUMS.txt").write_text("\n".join(lines), encoding="utf-8")
        if package == "bad checksum":
            (tmp_path / "train.csv").write_bytes(b"changed")
    with TestClient(create_app(train_dir=tmp_path)) as client:
        response = client.get("/analytics/market")
        assert client.get("/analytics/models").status_code == 200
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "analytics_unavailable"


def test_train_folder_comes_from_the_environment(monkeypatch, tmp_path):
    seen = []
    monkeypatch.setattr(backend.analytics, "frozen_train", lambda folder: seen.append(folder) or (offers(), None))
    monkeypatch.setenv("SMARTPRICE_TRAIN_DIR", str(tmp_path))
    with TestClient(create_app()):
        pass
    assert seen == [tmp_path]


def test_models_endpoint_returns_the_published_scores():
    with TestClient(create_app()) as client:
        body = client.get("/analytics/models").json()
    assert (body["run_id"], body["partition"]) == ("v1.2-cv-84ff2c65eac21fa6", "train")
    assert (body["candidate"], body["baseline"]) == ("ridge_selected", "dummy_median")
    assert (body["offers"], body["families"], len(body["models"])) == (650, 139, 9)
    best = body["models"][0]
    assert best["model"] == "ridge_selected"
    assert (best["mae_vnd_mean"], best["mae_vnd_std"], best["rmse_vnd_mean"]) == (3966554, 778287, 5202324)
    assert best["train_mae_vnd_mean"] == 2080329
    assert best["r2_mean"] == pytest.approx(0.84103, abs=1e-5)
    assert best["mape_pct_mean"] == pytest.approx(38.7117, abs=1e-4)
    assert best["mae_gain_pct"] == pytest.approx(64.0296, abs=1e-4)
    assert best["fold_mae_vnd"] == [4011139, 5209050, 3803199, 3073730, 3735651]


def test_results_that_do_not_exist_yet_are_null():
    with TestClient(create_app()) as client:
        body = client.get("/analytics/models").json()
    assert [body[k] for k in ("tuning", "error_analysis", "global_importance", "interval_evaluation", "test")] == [None] * 5


def test_models_are_unavailable_when_published_files_disagree(tmp_path):
    for name in ("tv1_run.json", "tv1_cv_folds.csv", "model_comparison.csv"):
        shutil.copy(ROOT / "results/metrics" / name, tmp_path)
    table = pd.read_csv(tmp_path / "model_comparison.csv")
    table.loc[0, "mae_vnd_mean"] -= 500_000
    table.to_csv(tmp_path / "model_comparison.csv", index=False)
    with TestClient(create_app(metrics_dir=tmp_path)) as client:
        response = client.get("/analytics/models")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "analytics_unavailable"
