"""Build a local SmartPrice v0.2 Ridge candidate from the frozen TRAIN package."""

import argparse
import hashlib
import json
import platform
from pathlib import Path
from tempfile import TemporaryDirectory

import joblib
import numpy as np

from backend.make_release import Handoff, load_verified, make_release
from backend.release import model_frame
from backend.schemas import PredictRequest
from experiments.grouped_diagnostics import write_tuning_results
from experiments.tv4_tuning import (
    COMPARISON_CSV, MODEL, PIPELINE_LIBRARIES, SEARCH_CSV, tune,
)
from smartprice.checkpoint import ROOT
from smartprice.config import MODEL_INPUT

MODEL_PATH = Path("backend/model/best_model.joblib")
HANDOFF_PATH = Path("handoff.json")
RELEASE_PATH = Path("backend/model_release.json")
METRICS_DIR = Path("results/metrics")
OUTPUTS = (METRICS_DIR / SEARCH_CSV, METRICS_DIR / COMPARISON_CSV,
           MODEL_PATH, HANDOFF_PATH, RELEASE_PATH)


def prediction_counts(predictions):
    finite = np.isfinite(predictions)
    prices = predictions[finite]
    rounded = np.array([round(float(price)) <= 0 for price in prices], dtype=bool)
    return {
        "offers": len(predictions),
        "non_finite": int((~finite).sum()),
        "non_positive_before_rounding": int((prices <= 0).sum()),
        "rejected_after_rounding": int(rounded.sum()),
        "positive_rounded_to_zero": int((rounded & (prices > 0)).sum()),
    }


def handoff_document(result, artifact_path, counts):
    payload = PredictRequest(
        brand="Samsung", retailer="cellphones", ram_gb=8, storage_gb=256,
        battery_mah=5000, collected_at=result.train["collected_at"].max(),
    )
    prediction = float(result.pipeline.predict(model_frame(payload))[0])
    if not np.isfinite(prediction) or round(prediction) <= 0:
        raise ValueError(f"The contract smoke input produced an invalid price: {prediction}")

    training_versions = json.loads(result.metadata["libraries_json"])
    libraries = {name: training_versions[name] for name in PIPELINE_LIBRARIES}
    libraries["python"] = ".".join(platform.python_version_tuple()[:2])
    handoff = Handoff(
        estimator=MODEL, run_id=result.metadata["run_id"],
        train_sha256=result.metadata["train_sha256"], folds_sha256=result.metadata["folds_sha256"],
        artifact_sha256=hashlib.sha256(artifact_path.read_bytes()).hexdigest(),
        libraries=libraries,
        smoke_test={"input": payload, "expected_prediction_vnd": round(prediction)},
    )
    return handoff.model_dump(mode="json", exclude_none=True) | {
        "best_params": result.best_params,
        "training_prediction_counts": counts,
    }


def publish(staging, output_root):
    """Copy verified outputs without replacing a file created by another run."""
    created = []
    try:
        for relative in OUTPUTS:
            destination = output_root / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            with destination.open("xb") as stream:
                created.append(destination)
                stream.write((staging / relative).read_bytes())
    except OSError:
        for destination in reversed(created):
            destination.unlink()
        raise


def run(train_dir, output_root, *, model_version):
    train_dir, output_root = Path(train_dir), Path(output_root)
    for relative in OUTPUTS:
        destination = output_root / relative
        if destination.exists() or destination.is_symlink():
            raise FileExistsError(f"Refusing to overwrite {destination}")

    result = tune(train_dir)
    inputs = result.train[MODEL_INPUT]
    predictions = result.pipeline.predict(inputs)
    counts = prediction_counts(predictions)

    output_root.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output_root, prefix=".tv4-") as directory:
        staging = Path(directory)
        model_path = staging / MODEL_PATH
        handoff_path = staging / HANDOFF_PATH
        model_path.parent.mkdir(parents=True)
        joblib.dump(result.pipeline, model_path)
        handoff = handoff_document(result, model_path, counts)
        verified = load_verified(model_path, Handoff.model_validate(handoff))
        np.testing.assert_array_equal(verified.predict(inputs), predictions)
        handoff_path.write_text(
            json.dumps(handoff, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
            encoding="utf-8", newline="\n",
        )

        release_summary = make_release(
            model_path=model_path, handoff_path=handoff_path, train_dir=train_dir,
            out=staging / RELEASE_PATH, model_version=model_version, stage="candidate",
        )
        write_tuning_results(
            result.grid, result.comparison, staging / METRICS_DIR / SEARCH_CSV,
            staging / METRICS_DIR / COMPARISON_CSV,
        )
        publish(staging, output_root)

    return handoff, release_summary.replace(str(staging / RELEASE_PATH), str(output_root / RELEASE_PATH))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--train-dir", type=Path, default=ROOT / "data/splits")
    parser.add_argument("--output-root", type=Path, default=ROOT)
    parser.add_argument("--model-version", required=True)
    args = parser.parse_args()
    handoff, summary = run(args.train_dir, args.output_root, model_version=args.model_version)
    print(summary)
    print(json.dumps(handoff, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
