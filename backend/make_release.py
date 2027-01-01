"""Write backend/model_release.json from the frozen TRAIN package and TV4's handoff.

    uv run python -m backend.make_release --handoff handoff.json --model-version v1.0

The file is written only if the server's own checks accept it.
"""
import argparse
import hashlib
import json
import sys
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

import joblib
import numpy as np
import pandas as pd
from pydantic import BaseModel, Field, ValidationError

from experiments.tv1_evaluation import frozen_train
from smartprice.config import BINARY, CATEGORICAL, GROUP, MODEL_INPUT, NUMERIC, TARGET
from smartprice.preprocessing import MIN_CATEGORY_COUNT, clean_category

from .analytics import DATASET_VERSION, RETAILERS
from .explain import inner_pipeline
from .release import SHA256, SmokeTest, libraries_match, load_model

BACKEND = Path(__file__).resolve().parent
GROUPS = [
    ("brand", "Hãng", ["brand"]), ("chipset", "Chipset", ["chipset"]), ("ram", "RAM", ["ram_gb"]),
    ("storage", "Bộ nhớ trong", ["storage_gb"]),
    ("screen", "Màn hình", ["screen_size", "screen_type", "resolution_width", "resolution_height"]),
    ("refresh_rate", "Tần số quét", ["refresh_rate"]), ("camera", "Camera", ["rear_camera_mp", "front_camera_mp"]),
    ("ois", "Chống rung OIS", ["has_ois"]), ("battery", "Pin", ["battery_mah"]),
    ("charging", "Công suất sạc", ["charging_watt"]), ("5g", "5G", ["has_5g"]),
    ("foldable", "Màn hình gập", ["is_foldable"]), ("os", "Hệ điều hành", ["os"]),
    ("release_year", "Năm ra mắt", ["release_year"]), ("retailer", "Nơi bán", ["retailer"]),
]


class Handoff(BaseModel):
    """What TV4 delivers with the model. Other keys, such as hyperparameters, are allowed and ignored."""
    estimator: str = Field(min_length=1)
    run_id: str = Field(min_length=1)
    train_sha256: str = Field(pattern=SHA256)
    folds_sha256: str = Field(pattern=SHA256)
    artifact_sha256: str = Field(pattern=SHA256)
    libraries: dict[str, str]
    smoke_test: SmokeTest


def category_domain(name, raw):
    cleaned = pd.Series(clean_category(raw.to_frame())[:, 0], index=raw.index)
    options, rare = [], []
    for _, spellings in raw.groupby(cleaned):  # Offers without a value belong to no group.
        value = spellings.str.strip().mode()[0]  # The most common spelling; ties go to the first in order.
        if len(spellings) < MIN_CATEGORY_COUNT:
            rare.append(value)
        else:
            label = RETAILERS.get(value, value) if name == "retailer" else value
            options.append((-len(spellings), {"value": value, "label": label}))
    return {"type": "category", "options": [option for _, option in sorted(options, key=lambda o: (o[0], o[1]["value"]))],
            "rare_values": rare}


def plain(value):
    return int(value) if value == int(value) else float(value)


def build_domain(train):
    domain = {}
    for name in MODEL_INPUT:
        if name in CATEGORICAL:
            domain[name] = category_domain(name, train[name])
        elif name in NUMERIC:
            values = pd.to_numeric(train[name])
            domain[name] = {"type": "number", "train_min": plain(values.min()), "train_max": plain(values.max())}
        elif name in BINARY:
            values = pd.to_numeric(train[name]).dropna().unique()
            domain[name] = {"type": "binary", "train_values": sorted(int(v) for v in values)}
        else:
            domain[name] = {"type": "date", "train_min": train[name].min(), "train_max": train[name].max()}
    return domain


def build_groups(columns):
    groups = GROUPS
    if any(column.endswith("storage_ram_ratio") for column in columns):  # One column that belongs to both.
        memory = ("memory", "RAM và bộ nhớ", ["ram_gb", "storage_gb"])
        groups = [memory if group[0] == "ram" else group for group in GROUPS if group[0] != "storage"]
    return [{"key": key, "label": label, "fields": fields} for key, label, fields in groups]


def load_verified(model_path, handoff):
    """Unpickling runs code, so the file must be the one TV4 described, in the same environment."""
    content = model_path.read_bytes()
    if hashlib.sha256(content).hexdigest() != handoff.artifact_sha256:
        raise ValueError(f"SHA-256 của {model_path.name} khác với bản TV4 bàn giao")
    wrong = [f"{name} {wanted}" for name, wanted in handoff.libraries.items() if not libraries_match({name: wanted})]
    if wrong:
        raise ValueError(f"Máy này không có đúng phiên bản thư viện: {', '.join(wrong)}")
    pipeline = joblib.load(BytesIO(content))
    library = type(inner_pipeline(pipeline)[-1]).__module__.split(".")[0]
    if library not in {"sklearn", "smartprice"} | handoff.libraries.keys():
        raise ValueError(f"Bàn giao thiếu phiên bản của {library}")
    return pipeline


def make_release(*, model_path, handoff_path, train_dir, out, model_version, stage="candidate"):
    """Return a summary for the person running this. Raises ValueError and leaves `out` alone on any problem."""
    handoff = Handoff.model_validate_json(handoff_path.read_text(encoding="utf-8"))
    train, reference = frozen_train(train_dir)
    for name in ("train", "folds"):
        if getattr(handoff, f"{name}_sha256") != reference[f"{name}_sha256"].iloc[0]:
            raise ValueError(f"TV4 dùng {name}.csv khác với gói TRAIN đã khóa")
    pipeline = load_verified(model_path, handoff)
    inner = inner_pipeline(pipeline)
    inputs, columns = train[MODEL_INPUT], list(inner[-2].get_feature_names_out())
    means = None
    if hasattr(inner[-1], "coef_"):
        means = dict(zip(columns, inner[:-1].transform(inputs).mean(axis=0).tolist()))
    domain = build_domain(inputs)
    release = {
        "model_version": model_version, "stage": stage, "estimator": handoff.estimator,
        "artifact": {"file": model_path.name, "sha256": handoff.artifact_sha256}, "run_id": handoff.run_id,
        "training": {"partition": "train", "dataset_version": DATASET_VERSION, "train_sha256": handoff.train_sha256,
                     "folds_sha256": handoff.folds_sha256, "offers": len(train), "families": int(train[GROUP].nunique())},
        "data_as_of": domain["collected_at"]["train_max"], "input_columns": MODEL_INPUT,
        "libraries": handoff.libraries, "domain": domain, "explanation_groups": build_groups(columns),
        "feature_means": means, "interval": None,
        "smoke_test": handoff.smoke_test.model_dump(mode="json", exclude_none=True),
    }
    if inner is not pipeline:
        if handoff.estimator != "ridge_selected_log":
            raise ValueError("Incorrect estimator for log Ridge")
        release["training"]["max_price_vnd"] = int(pd.to_numeric(train[TARGET]).max())
    elif handoff.estimator == "ridge_selected_log":
        raise ValueError("Expected log Ridge pipeline")
    text = json.dumps(release, ensure_ascii=False, indent=2) + "\n"
    with TemporaryDirectory() as folder:
        draft = Path(folder) / "model_release.json"
        draft.write_text(text, encoding="utf-8")
        state = load_model(draft, model_path.parent)
    if state.reason:
        raise ValueError(f"Backend không nhận tệp phát hành: {state.reason}")
    prices = np.asarray(pipeline.predict(inputs), dtype=float)
    if prices.shape != (len(train),) or not np.isfinite(prices).all():
        raise ValueError("Invalid TRAIN prediction shape or non-finite prices")
    unpriced = int((np.rint(prices) <= 0).sum())
    if stage == "final" and unpriced:
        raise ValueError(f"Cannot mark model final: {unpriced} invalid TRAIN prices after rounding")
    out.write_text(text, encoding="utf-8", newline="\n")
    return "\n".join([
        f"Đã ghi {out}: {model_version} ({stage}), {handoff.estimator}",
        f"Giải thích giá: {state.explainer.method if state.explainer else 'KHÔNG tính được'}",
        f"Tin TRAIN mà model ra giá ≤ 0, API sẽ báo lỗi: {unpriced}/{len(train)}"])


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")  # A Windows pipe defaults to cp1252, which lacks Vietnamese.
    parser = argparse.ArgumentParser(description="Tạo backend/model_release.json từ gói TRAIN và bàn giao của TV4.")
    parser.add_argument("--handoff", type=Path, required=True)
    parser.add_argument("--model-version", required=True)
    parser.add_argument("--stage", choices=["candidate", "final"], default="candidate")
    parser.add_argument("--model", type=Path, default=BACKEND / "model/best_model.joblib")
    parser.add_argument("--train-dir", type=Path, default=BACKEND.parent / "data/splits")
    parser.add_argument("--out", type=Path, default=BACKEND / "model_release.json")
    args = parser.parse_args(argv)
    try:
        summary = make_release(model_path=args.model, handoff_path=args.handoff, train_dir=args.train_dir,
                               out=args.out, model_version=args.model_version, stage=args.stage)
    except ValidationError as exc:
        fields = ", ".join(".".join(map(str, e["loc"])) or e["type"] for e in exc.errors())
        raise SystemExit(f"Tệp bàn giao chưa hợp lệ: {fields}") from None
    except (OSError, ValueError) as exc:
        raise SystemExit(f"Chưa tạo được tệp phát hành: {exc}") from None
    print(summary)


if __name__ == "__main__":
    main()
