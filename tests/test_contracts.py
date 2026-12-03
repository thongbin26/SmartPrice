from pathlib import Path
import json
import numpy as np
from fastapi.testclient import TestClient
from backend.main import app
from smartprice.config import GROUP, TARGET, MODEL_INPUT
from smartprice.validate import load_dataset, validate_frame
from smartprice.split import make_split, checksum, load_partition, group_cv
from smartprice.metrics import regression_metrics

FIXTURE = Path(__file__).parent / "fixtures" / "demo_offers.csv"

def test_demo_validation_and_rejection():
    df = load_dataset(FIXTURE)
    assert not validate_frame(df, min_rows=1, demo=True)
    assert validate_frame(df, min_rows=1, demo=False)
    broken = df.copy(); broken.loc[0, TARGET] = "-1"
    assert validate_frame(broken, min_rows=1, demo=True)


def test_split_no_family_overlap(tmp_path):
    df = load_dataset(FIXTURE)
    split = make_split(df)
    assert split.groupby(GROUP)["split"].nunique().max() == 1
    assert set(split["split"]) == {"train", "calibration", "test"}
    assert make_split(df.sample(frac=1, random_state=7)).equals(split)
    f = tmp_path / "splits.csv"
    split.to_csv(f, index=False)
    (tmp_path / "split_manifest.json").write_text(json.dumps({"dataset_sha256": checksum(FIXTURE), "split_sha256": checksum(f), "demo": True}), encoding="utf-8")
    X, y, groups, ids = load_partition(FIXTURE, tmp_path, allow_demo=True)
    assert list(X.columns) == MODEL_INPUT and TARGET not in X
    for tr, va in group_cv(groups).split(X, y, groups):
        assert not set(groups.iloc[tr]).intersection(groups.iloc[va])


def test_metrics():
    m = regression_metrics([100, 200], [110, 190])
    assert m["mae_vnd"] == 10 and m["rmse_vnd"] == 10
    assert np.isclose(m["mape_pct"], 7.5)


def test_api_is_explicitly_not_ready():
    c = TestClient(app)
    health = c.get("/health")
    assert health.status_code == 503 and health.json()["model_loaded"] is False
    assert c.post("/predict", json={}).status_code == 422
    valid = {"brand":"DEMO", "retailer":"SYNTHETIC", "collected_at":"2026-12-03", "ram_gb":8, "storage_gb":128, "battery_mah":5000}
    assert c.post("/predict", json=valid).status_code == 503
