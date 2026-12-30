"""Shared model release for backend tests: fitted on generated offers, never shipped."""
import hashlib
import json
import platform
import re
import socket
import threading
import time
from importlib.metadata import version
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import pytest
import uvicorn
from sklearn.pipeline import Pipeline

from backend.main import create_app
from experiments.tv1_evaluation import candidates
from smartprice.config import BINARY, CATEGORICAL, MODEL_INPUT, NUMERIC, SEED

SAMPLE = {"brand": "DEMO BRAND", "retailer": "SYNTHETIC-1", "collected_at": "2026-12-03",
          "ram_gb": 8, "storage_gb": 128, "battery_mah": 5000}
CHOICES = {"brand": ["DEMO BRAND", "OTHER BRAND"], "chipset": ["Snapdragon Demo", "Helio Demo"],
           "screen_type": ["AMOLED", "IPS LCD"], "os": ["Android", "iOS"], "retailer": ["SYNTHETIC-1", "SYNTHETIC-2"],
           "ram_gb": [6, 8, 12], "storage_gb": [128, 256, 512], "screen_size": [6.1, 6.7],
           "resolution_width": [720, 1080], "resolution_height": [1600, 2400], "refresh_rate": [60, 120],
           "rear_camera_mp": [50, 200], "front_camera_mp": [8, 32], "battery_mah": [4000, 5000, 6000],
           "charging_watt": [18, 67], "release_year": [2024, 2025], "has_5g": [0, 1], "has_ois": [1],
           "is_foldable": [0, 1], "collected_at": ["2026-12-01", "2026-12-03"]}
GROUPS = {"brand": ["brand"], "chipset": ["chipset"], "ram": ["ram_gb"], "storage": ["storage_gb"],
          "screen": ["screen_size", "screen_type", "resolution_width", "resolution_height", "refresh_rate"],
          "camera": ["rear_camera_mp", "front_camera_mp", "has_ois"], "battery": ["battery_mah", "charging_watt"],
          "other": ["has_5g", "is_foldable", "os", "release_year"], "retailer": ["retailer"]}


class Marker:
    """Unpickling this writes a file: proof of whether the artifact was deserialised."""

    def __init__(self, path):
        self.path = path

    def __reduce__(self):
        return Path.write_text, (self.path, "loaded")


class Constant:
    def __init__(self, value):
        self.value = value

    def predict(self, frame):
        if isinstance(self.value, Exception):
            raise self.value
        return np.array([self.value])


class SmokeOnly(Constant):
    """Passes the smoke test, then answers `value` for any other input."""

    def predict(self, frame):
        return super().predict(frame) if frame.battery_mah.iloc[0] != SAMPLE["battery_mah"] else np.array([10_000_000.0])


class Adjusted(Pipeline):
    """Adds `extra` đồng after the last step, which the explanation of that step cannot know."""
    extra = 0

    def predict(self, frame):
        return super().predict(frame) + self.extra


def groups(**changes):
    chosen = {k: v for k, v in (GROUPS | changes).items() if v}
    return [{"key": k, "label": k.title(), "fields": v} for k, v in chosen.items()]


def demo_domain():
    domain = {name: {"type": "category", "rare_values": [],
                     "options": [{"value": v, "label": v.title()} for v in CHOICES[name]]} for name in CATEGORICAL}
    domain["brand"]["rare_values"] = ["Rare Brand"]
    domain |= {name: {"type": "number", "train_min": min(CHOICES[name]), "train_max": max(CHOICES[name])}
               for name in NUMERIC}
    domain |= {name: {"type": "binary", "train_values": CHOICES[name]} for name in BINARY}
    domain["collected_at"] = {"type": "date", "train_min": "2026-12-01", "train_max": "2026-12-03"}
    return domain


def train_rows():
    """Generated offers as raw text, the way load_dataset() returns them, with some specs missing."""
    rng = np.random.default_rng(SEED)
    df = pd.DataFrame({name: rng.choice(CHOICES[name], 120).astype(str) for name in MODEL_INPUT}, dtype=object)
    price = 30_000 * df.storage_gb.astype(float) + 500_000 * df.ram_gb.astype(float) \
        + 4_000_000 * df.brand.eq("OTHER BRAND") + 900 * df.battery_mah.astype(float) \
        + 1_500_000 * df.screen_type.eq("AMOLED") + 2_000 * df.resolution_width.astype(float)
    for name in ("chipset", "ram_gb", "refresh_rate", "front_camera_mp", "charging_watt", "has_ois", "release_year"):
        df.loc[rng.random(len(df)) < 0.2, name] = pd.NA
    return df, price


def fit(name):
    return candidates()[name].fit(*train_rows())


def feature_means(pipeline):
    matrix = pipeline[:-1].transform(train_rows()[0])
    return dict(zip(pipeline[-2].get_feature_names_out(), matrix.mean(axis=0).tolist()))


@pytest.fixture(scope="session")
def fitted():
    return fit("ridge_selected")


@pytest.fixture
def publish(tmp_path, fitted):
    """Write a consistent release, then apply `changes` to the release file."""
    def write(model=fitted, expected=None, **changes):
        artifact = tmp_path / "best_model.joblib"
        joblib.dump(model, artifact)
        if expected is None:
            expected = round(float(model.predict(pd.DataFrame([SAMPLE], columns=MODEL_INPUT))[0])) \
                if hasattr(model, "predict") else 1
        release = {
            "model_version": "test", "stage": "candidate", "estimator": "ridge_selected",
            "artifact": {"file": artifact.name, "sha256": hashlib.sha256(artifact.read_bytes()).hexdigest()},
            "run_id": "test-run",
            "training": {"partition": "train", "dataset_version": "demo", "train_sha256": "0" * 64,
                         "folds_sha256": "0" * 64, "offers": 20, "families": 10},
            "data_as_of": "2026-12-03", "input_columns": MODEL_INPUT,
            "libraries": {"python": ".".join(platform.python_version_tuple()[:2]),
                          **{n: version(n) for n in ("scikit-learn", "numpy", "pandas")}},
            "domain": demo_domain(), "explanation_groups": groups(),
            "feature_means": feature_means(model) if hasattr(model, "steps") else None, "interval": None,
            "smoke_test": {"input": SAMPLE, "expected_prediction_vnd": expected},
        }
        for path, value in changes.items():
            *parents, last = path.split("__")
            target = release
            for key in parents:
                target = target[key]
            target[last] = value
        (tmp_path / "model_release.json").write_text(json.dumps(release), encoding="utf-8")
        return tmp_path / "model_release.json", tmp_path
    return write


class Api:
    """The FastAPI app on a real port; stop() makes it disappear like a crashed server."""

    def __init__(self, release_path, model_dir=None, train_dir=None):
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            self.port = free.getsockname()[1]
        app = create_app(release_path=release_path, model_dir=model_dir or release_path.parent, train_dir=train_dir)
        self.server = uvicorn.Server(uvicorn.Config(app, port=self.port, log_level="error"))
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        while not self.server.started:
            time.sleep(0.05)

    def stop(self):
        self.server.should_exit = True
        self.thread.join()


def text(page):
    """Everything drawn as HTML, without styles and tags."""
    html = " ".join(block.proto.body for block in page.get("html")).replace("<wbr>", "")
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", re.sub(r"<style>.*?</style>", "", html, flags=re.S))).strip()


def widget(page, name):
    return next(w for kind in (page.selectbox, page.number_input, page.multiselect) for w in kind if w.key == name)


def button(page, label):
    return next(b for b in page.button if b.label == label)
