"""Decide whether the released model may serve predictions.

joblib runs code while loading, so the artifact is checked against the checksum
in the Git-tracked release file before it is deserialised.
"""
import hashlib
import platform
from dataclasses import dataclass
from datetime import date
from importlib.metadata import PackageNotFoundError, version
from io import BytesIO
from typing import Annotated, Any, Literal

import joblib
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from smartprice.config import BINARY, CATEGORICAL, MODEL_INPUT, NUMERIC

from .errors import log
from .explain import Explainer, inner_pipeline
from .schemas import PredictRequest

SHA256 = r"^[0-9a-f]{64}$"
REQUIRED_LIBRARIES = {"python", "scikit-learn", "numpy", "pandas"}
FIELD_TYPES = {**dict.fromkeys(CATEGORICAL, "category"), **dict.fromkeys(NUMERIC, "number"),
               **dict.fromkeys(BINARY, "binary"), "collected_at": "date"}


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, protected_namespaces=())


class Artifact(Strict):
    file: str = Field(pattern=r"^[\w-][\w.-]*\.joblib$")  # A name inside the model folder, never a path.
    sha256: str = Field(pattern=SHA256)


class Training(Strict):
    partition: Literal["train"]
    dataset_version: str = Field(min_length=1)
    train_sha256: str = Field(pattern=SHA256)
    folds_sha256: str = Field(pattern=SHA256)
    offers: int = Field(gt=0)
    families: int = Field(gt=0)
    max_price_vnd: int | None = Field(default=None, gt=0)


class Option(Strict):
    value: str = Field(min_length=1)
    label: str = Field(min_length=1)


class CategoryDomain(Strict):
    type: Literal["category"]
    options: list[Option]
    rare_values: list[str]  # Seen in TRAIN, but merged into one bucket by the preprocessor.


class RangeDomain(Strict):
    @model_validator(mode="after")
    def is_ordered(self):
        if self.train_min > self.train_max:
            raise ValueError("train_min is above train_max")
        return self


class NumberDomain(RangeDomain):
    type: Literal["number"]
    train_min: float
    train_max: float


class DateDomain(RangeDomain):
    type: Literal["date"]
    train_min: date
    train_max: date


class BinaryDomain(Strict):
    type: Literal["binary"]
    train_values: list[Literal[0, 1]]


Domain = Annotated[CategoryDomain | NumberDomain | BinaryDomain | DateDomain, Field(discriminator="type")]


class ExplanationGroup(Strict):
    key: str = Field(min_length=1)
    label: str = Field(min_length=1)
    fields: list[str] = Field(min_length=1)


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
    data_as_of: date
    input_columns: list[str]
    libraries: dict[str, str]
    domain: dict[str, Domain]
    explanation_groups: list[ExplanationGroup]
    feature_means: dict[str, float] | None  # TRAIN means of the transformed columns, for linear models.
    interval: None  # No calibration yet, so a release cannot claim one.
    smoke_test: SmokeTest

    @field_validator("libraries")
    @classmethod
    def has_core_libraries(cls, value):
        if missing := REQUIRED_LIBRARIES - value.keys():
            raise ValueError(f"Missing versions: {sorted(missing)}")
        return value

    @model_validator(mode="after")
    def describes_every_input_once(self):
        # Compared with the release's own columns: a change in config.py must surface as schema_mismatch.
        if self.estimator == "ridge_selected_log" and self.training.max_price_vnd is None:
            raise ValueError("Log Ridge requires the TRAIN maximum for price warnings")
        if set(self.domain) != set(self.input_columns):
            raise ValueError("domain does not cover input_columns")
        if any(d.type != FIELD_TYPES.get(name, d.type) for name, d in self.domain.items()):
            raise ValueError("Wrong domain type")
        grouped = [field for group in self.explanation_groups for field in group.fields]
        if sorted(grouped) != sorted(set(self.input_columns) - {"collected_at"}):
            raise ValueError("Every business feature needs exactly one explanation group")
        if len({group.key for group in self.explanation_groups}) != len(self.explanation_groups):
            raise ValueError("Duplicate explanation group")
        dates = self.domain.get("collected_at")
        if dates and self.data_as_of != dates.train_max:
            raise ValueError("data_as_of differs from the last TRAIN date")
        return self


@dataclass(frozen=True)
class ModelState:
    reason: str | None
    release: Release | None = None
    pipeline: Any = None
    explainer: Explainer | None = None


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
    return predicted > 0.5 and abs(predicted - smoke.expected_prediction_vnd) <= 1


def build_explainer(pipeline, release):
    """A model that cannot be explained can still price; /predict then says so."""
    try:
        return Explainer(pipeline, release)
    except Exception as exc:
        log.warning("explanation unavailable: %s: %s", type(exc).__name__, exc)
        return None


def load_model(release_path, model_dir):
    """Run the checks in the order of docs/API_CONTRACT.md and stop at the first failure."""
    if not release_path.is_file():
        return ModelState("release_missing")
    try:
        release = Release.model_validate_json(release_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ModelState("release_invalid")
    if release.input_columns != MODEL_INPUT:
        return ModelState("schema_mismatch")  # Its ranges and options describe another form.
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
    try:
        inner = inner_pipeline(pipeline)
        if (inner is not pipeline) != (release.estimator == "ridge_selected_log"):
            return ModelState("release_invalid")
        if inner is not pipeline and inner[-1].alpha != 10:
            return ModelState("release_invalid")
    except (ValueError, AttributeError, TypeError, IndexError):
        return ModelState("release_invalid")
    if not passes_smoke_test(pipeline, release.smoke_test):
        return ModelState("smoke_test_failed", release)
    return ModelState(None, release, pipeline, build_explainer(pipeline, release))
