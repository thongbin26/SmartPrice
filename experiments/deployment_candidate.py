"""Rebuild the selected candidate in a fresh private directory and verify explanations."""
import argparse
import hashlib
import json
import platform
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory

import joblib
from fastapi.testclient import TestClient

from backend.main import create_app
from backend.make_release import make_release
from backend.release import model_frame
from backend.schemas import PredictRequest
from experiments.deployment_review import models
from experiments.tv1_evaluation import frozen_train
from experiments.tv4_handoff import prediction_counts
from experiments.tv4_tuning import PIPELINE_LIBRARIES
from smartprice.checkpoint import ROOT
from smartprice.config import MODEL_INPUT, TARGET

SELECTED = "ridge_selected_log"


def build(folder, name=SELECTED):
    folder.parent.mkdir(parents=True, exist_ok=True)
    if folder.exists():
        raise FileExistsError(folder)
    # Publish all three files together only after API and explanation checks pass.
    with TemporaryDirectory(dir=folder.parent) as tmp:
        staged = Path(tmp) / "candidate"
        report = _build(staged, name)
        if folder.exists():
            raise FileExistsError(folder)
        staged.rename(folder)
        return report


def _build(folder, name):
    train_dir = ROOT / "data/splits"
    data, ref = frozen_train(train_dir)
    X = data[MODEL_INPUT]
    model = models()[name].fit(X, data[TARGET].to_numpy(float))
    prices = model.predict(X)
    counts = prediction_counts(prices)
    if name == SELECTED and (counts["non_finite"] or counts["rejected_after_rounding"]):
        raise ValueError("Invalid fitted prices")
    folder.mkdir(parents=True, exist_ok=False)
    path = folder / "best_model.joblib"
    joblib.dump(model, path)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    payload = PredictRequest(brand="Samsung", retailer="cellphones", ram_gb=8, storage_gb=256,
                             battery_mah=5000, collected_at=data["collected_at"].max())
    sample = payload.model_dump(mode="json", exclude_none=True)
    expected = round(float(model.predict(model_frame(payload))[0]))
    libs = list(PIPELINE_LIBRARIES)
    if name == "xgboost_fe":
        libs.extend(["xgboost", "shap"])
    handoff = folder / "handoff.json"
    info = dict(estimator=name, run_id=f"v1.2-{name}-{digest[:16]}", artifact_sha256=digest,
                train_sha256=ref.train_sha256.iloc[0], folds_sha256=ref.folds_sha256.iloc[0],
                libraries={"python": ".".join(platform.python_version_tuple()[:2]),
                           **{lib: version(lib) for lib in libs}},
                training_prediction_counts=counts,
                smoke_test=dict(input=sample, expected_prediction_vnd=expected))
    handoff.write_text(json.dumps(info, indent=2), encoding="utf-8")
    out = folder / "model_release.json"
    make_release(model_path=path, handoff_path=handoff, train_dir=train_dir, out=out,
                 model_version=info["run_id"], stage="candidate")
    with TestClient(create_app(release_path=out, model_dir=folder, train_dir=train_dir)) as client:
        client.get("/health").raise_for_status()
        client.get("/metadata").raise_for_status()
        body = client.post("/predict", json=sample).raise_for_status().json()
        if body["prediction_vnd"] != expected or not body["explanation"] or body["prediction_interval"] is not None:
            raise ValueError("API smoke check failed")
        explainer = client.app.state.model.explainer
        if name == SELECTED and (explainer.method != "log_ridge_group_shap"
                                 or "minimal_input" not in {w["code"] for w in body["warnings"]}):
            raise ValueError("Missing candidate explanation or minimal-input warning")
        gaps = []
        for i, price in enumerate(prices):
            rounded = round(float(price))
            explanation = explainer.explain(X.iloc[[i]], rounded)
            if explanation is None:
                raise ValueError("Explanation failed")
            gaps.append(abs(explanation["base_value"] + sum(
                part["contribution"] for part in explanation["contributions"]) - rounded))
        return dict(method=explainer.method, checked=len(gaps), max_gap_vnd=max(gaps),
                    rejected=counts["rejected_after_rounding"], smoke_vnd=expected)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    print(build(parser.parse_args().folder))
