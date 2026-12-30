"""Decide whether the released model may serve predictions.

joblib runs code while loading, so the artifact is checked against the checksum
in the Git-tracked release file before it is deserialised.
"""
import hashlib
import platform
from dataclasses import dataclass
from importlib.metadata import PackageNotFoundError, version
from io import BytesIO
from typing import Any, Literal

import joblib
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, field_validator

from smartprice.config import MODEL_INPUT

from .schemas import PredictRequest

SHA256 = r"^[0-9a-f]{64}$"
REQUIRED_LIBRARIES = {"python", "scikit-learn", "numpy", "pandas"}


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", protected_namespaces=())


class Artifact(Strict):
    file: str = Field(pattern=r"^[\w-][\w.-]*\.joblib$")  # A name inside the model folder, never a path.
    sha256: str = Field(pattern=SHA256)


class Training(Strict):
    partition: Literal["train"]
    dataset_sha256: str = Field(pattern=SHA256)
    split_sha256: str = Field(pattern=SHA256)
    folds_sha256: str = Field(pattern=SHA256)
    offers: int = Field(gt=0)
    families: int = Field(gt=0)


class SmokeTest(Strict):
    input: PredictRequest
    expected_prediction_vnd: int = Field(gt=0)


class Release(Strict):
    model_version: str = Field(min_length=1)
    stage: Literal["candidate", "final"]
    estimator: str = Field(min_length=1)
    artifact: Artifact
    run_id: str = Field(min_length=1)
    training: Training
    data_as_of: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    input_columns: list[str]
    libraries: dict[str, str]
    domain: dict[str, Any]
    explanation_groups: list[dict[str, Any]]
    interval: dict[str, Any] | None
    smoke_test: SmokeTest

    @field_validator("libraries")
    @classmethod
    def has_core_libraries(cls, value):
        if missing := REQUIRED_LIBRARIES - value.keys():
            raise ValueError(f"Missing versions: {sorted(missing)}")
        return value


@dataclass(frozen=True)
class ModelState:
    reason: str | None
    release: Release | None = None
    pipeline: Any = None


def model_frame(payload: PredictRequest):
    return pd.DataFrame([payload.model_dump(mode="json")], columns=MODEL_INPUT)


def libraries_match(expected):
    try:
        return all(".".join(platform.python_version_tuple()[:2]) == wanted if name == "python"
                   else version(name) == wanted for name, wanted in expected.items())
    except PackageNotFoundError:
        return False


def passes_smoke_test(pipeline, smoke):
    try:
        predicted = float(pipeline.predict(model_frame(smoke.input))[0])
    except Exception:
        return False
    return abs(predicted - smoke.expected_prediction_vnd) <= 1  # False for NaN.


def load_model(release_path, model_dir):
    """Run the checks in the order of docs/API_CONTRACT.md and stop at the first failure."""
    if not release_path.is_file():
        return ModelState("release_missing")
    try:
        release = Release.model_validate_json(release_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ModelState("release_invalid")
    if release.input_columns != MODEL_INPUT:
        return ModelState("schema_mismatch", release)
    if not libraries_match(release.libraries):
        return ModelState("library_mismatch", release)
    try:
        content = (model_dir / release.artifact.file).read_bytes()
    except OSError:
        return ModelState("artifact_missing", release)
    if hashlib.sha256(content).hexdigest() != release.artifact.sha256:
        return ModelState("checksum_mismatch", release)
    try:
        pipeline = joblib.load(BytesIO(content))  # The very bytes that were hashed, not a second read.
    except Exception:
        return ModelState("load_failed", release)
    if not passes_smoke_test(pipeline, release.smoke_test):
        return ModelState("smoke_test_failed", release)
    return ModelState(None, release, pipeline)
