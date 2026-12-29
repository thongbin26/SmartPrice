"""TV2-09 checks using synthetic records only."""
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from data.collection.merge_sources import PLAUSIBLE, plausibility
from experiments.tv2_random_forest import join_folds, read_package
from experiments.tv2_source_audit import audit
from smartprice.config import GROUP, MODEL_INPUT, ROW_ID, TARGET
from smartprice.preprocessing import build_preprocessor
from smartprice.validate import load_dataset, validate_frame


@pytest.fixture
def offers():
    return load_dataset(Path(__file__).parent / "fixtures/demo_offers.csv")


def test_duplicate_offer(offers):
    offers.loc[1, ROW_ID] = offers.loc[0, ROW_ID]
    assert "Duplicate offer_id." in validate_frame(offers, min_rows=1, demo=True)


def test_invalid_units_logged():
    row = {key: (low + high) / 2 for key, (low, high) in PLAUSIBLE.items()}
    row.update(screen_size=65, battery_mah=5, retailer="demo", model_name="example")
    cleaned, issues = plausibility(pd.DataFrame([row]))
    assert set(issues["column"]) == {"screen_size", "battery_mah"}
    assert cleaned[["screen_size", "battery_mah"]].isna().all().all()


def test_ois_unknown_and_target_independence(offers):
    x = offers[MODEL_INPUT].copy()
    x["has_ois"] = "1"
    x.loc[0, "has_ois"] = np.nan
    pre = build_preprocessor()
    encoded = pre.fit_transform(x, offers[TARGET])
    names = list(pre.get_feature_names_out())
    assert encoded[0, names.index("bin__missingindicator_has_ois")] == 1
    assert encoded[0, names.index("bin__has_ois")] != 0
    np.testing.assert_array_equal(encoded, build_preprocessor().fit_transform(x, np.zeros(len(x))))


def test_frozen_membership():
    train = pd.DataFrame({ROW_ID: range(650), GROUP: range(650)})
    folds = pd.DataFrame({ROW_ID: range(650), "fold": np.repeat(range(1, 6), 130)})
    assert join_folds(train, folds.iloc[::-1])["fold"].tolist() == folds["fold"].tolist()
    with pytest.raises(ValueError, match="Mismatched"):
        join_folds(train, folds.iloc[1:])
    with pytest.raises(pd.errors.MergeError):
        join_folds(train, pd.concat([folds, folds.iloc[:1]]))
    train.loc[130, GROUP] = train.loc[0, GROUP]
    with pytest.raises(ValueError, match="Family leakage"):
        join_folds(train, folds)


def test_checksum_mismatch(tmp_path):
    (tmp_path / "SHA256SUMS.txt").write_text("0" * 64 + "  README.txt")
    (tmp_path / "README.txt").write_text("SmartPrice v1.2")
    with pytest.raises(ValueError, match="Checksum mismatch"):
        read_package(tmp_path)


def test_source_evidence_requires_date_and_price(tmp_path, offers):
    train = offers.iloc[:3].copy()
    train["retailer"] = "demo"
    local = train.copy()
    local.loc[0, TARGET] = "1"
    local.loc[1, "collected_at"] = "1900-01-01"
    (tmp_path / "interim").mkdir()
    local.to_csv(tmp_path / "interim/demo.csv", index=False)
    report = audit(train, tmp_path).loc["demo"]
    assert report["url_match"] == 3
    assert report["url_date_price_match"] == 1
    assert report["html_found"] == 0


def test_run_identity_tracks_input_and_folds():
    from experiments.tv2_random_forest import run_id
    values = {"train.csv": "a", "folds.csv": "b"}
    assert run_id(values) == run_id(values)
    for name in values:
        assert run_id(values) != run_id({**values, name: "changed"})


def test_invalid_manifest(tmp_path):
    manifest = tmp_path / "SHA256SUMS.txt"
    manifest.write_text("")
    with pytest.raises(ValueError, match="Missing checksum"):
        read_package(tmp_path)
    manifest.write_text("a  train.csv\nb  train.csv")
    with pytest.raises(ValueError, match="Duplicate checksum"):
        read_package(tmp_path)


def test_audit_as_imported_module(tmp_path, offers):
    train = offers.iloc[:5].copy()
    train["retailer"] = ["cellphones", "clickbuy", "hoangha", "mediamart", "minhtuan"]
    (tmp_path / "interim").mkdir()
    train.to_csv(tmp_path / "interim/sample.csv", index=False)
    report = audit(train, tmp_path)
    assert report.url_date_price_match.sum() == 5
    assert report.html_found.sum() == 0
