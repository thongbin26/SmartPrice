import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

from smartprice.offer import parse_ram_storage
from smartprice.checkpoint import experiment_digest
from data.collection.merge_sources import norm_brand, assign_ids


@pytest.mark.parametrize("title", ["Phone 64GB RAM 8GB", "Phone 64GB 8GB RAM", "8GB/64GB"])
def test_storage_order(title):
    assert parse_ram_storage(title) == ("8", "64")


def test_explicit_ram_priority():
    assert parse_ram_storage("64GB 4GB RAM: 8GB") == ("8", "64")
    assert parse_ram_storage("Phone 64GB") == ("", "64")


def test_brand_aliases():
    assert norm_brand("['Xiaomi']") == "Xiaomi"
    assert norm_brand('["vivo"]') == "Vivo"
    df = pd.read_csv(Path(__file__).parent / "fixtures/demo_offers.csv").iloc[:2].copy()
    df["brand"] = "ZTE"
    df["model_family_id"] = ["zte-nubia-a57", "zte-blade-a55"]
    assert assign_ids(df).brand.tolist() == ["Nubia", "ZTE"]


def test_experiment_identity():
    full = experiment_digest({"sklearn": "1"}, False)
    assert full == experiment_digest({"sklearn": "1"}, False)
    assert full != experiment_digest({"sklearn": "1"}, True)
    assert full != experiment_digest({"sklearn": "2"}, False)


def test_snapshot_is_immutable(tmp_path):
    script = Path(__file__).parents[1] / "data/collection/merge_sources.py"
    sidecar = tmp_path / "pilot_quality.csv"
    sidecar.write_text("original")
    run = subprocess.run([sys.executable, str(script), "--out", str(tmp_path / "pilot.csv")],
                         capture_output=True, text=True)
    assert run.returncode and "Output exists" in run.stderr
    assert sidecar.read_text() == "original"


def test_grouped_diagnostics():
    from experiments.grouped_diagnostics import compare
    from sklearn.dummy import DummyRegressor
    X = pd.DataFrame({"x": range(20)})
    y = X.x + 1
    scores = compare(DummyRegressor(), {"strategy": ["mean", "median"]}, X, y, X.x // 2)
    assert len(scores) == 2
    assert scores.validation_mae_vnd.gt(0).all()
    assert scores.ratio.notna().all()
