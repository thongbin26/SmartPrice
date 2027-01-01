"""Building backend/model_release.json from the TRAIN package and TV4's handoff. Offers here are generated."""
import hashlib
import json
import os
import platform
import subprocess
import sys
from importlib.metadata import version

import joblib
import pandas as pd
import pytest
from fastapi.testclient import TestClient

import backend.make_release
from backend.main import create_app
from backend.make_release import build_domain, main, make_release
from smartprice.checkpoint import ROOT
from smartprice.config import MODEL_INPUT
from tests.conftest import SAMPLE, Marker, fit, train_rows

TRAIN_SHA, FOLDS_SHA = "a" * 64, "b" * 64


def offers():
    df, price = train_rows()
    return df.assign(model_family_id=[f"fam-{i % 30}" for i in range(len(df))],
                     offer_id=[f"private-{i}" for i in range(len(df))],
                     source_url="https://example.invalid/private", sale_price_vnd=price.astype(str))


@pytest.fixture
def handoff(tmp_path, monkeypatch, fitted):
    """Write what TV4 delivers, then return the arguments for make_release()."""
    reference = pd.DataFrame({"train_sha256": [TRAIN_SHA], "folds_sha256": [FOLDS_SHA]})
    monkeypatch.setattr(backend.make_release, "frozen_train", lambda folder: (offers(), reference))

    def write(model=fitted, **changes):
        artifact = tmp_path / "best_model.joblib"
        joblib.dump(model, artifact)
        expected = model.predict(pd.DataFrame([SAMPLE], columns=MODEL_INPUT))[0] if hasattr(model, "predict") else 1
        info = {"estimator": "ridge_tuned", "run_id": "tuning-1", "train_sha256": TRAIN_SHA, "folds_sha256": FOLDS_SHA,
                "artifact_sha256": hashlib.sha256(artifact.read_bytes()).hexdigest(),
                "libraries": {"python": ".".join(platform.python_version_tuple()[:2]),
                              **{n: version(n) for n in ("scikit-learn", "numpy", "pandas", "xgboost")}},
                "smoke_test": {"input": SAMPLE, "expected_prediction_vnd": round(float(expected))}} | changes
        (tmp_path / "handoff.json").write_text(json.dumps(info), encoding="utf-8")
        return {"model_path": artifact, "handoff_path": tmp_path / "handoff.json", "train_dir": tmp_path,
                "out": tmp_path / "model_release.json", "model_version": "v1.0"}
    return write


def read(args):
    return json.loads(args["out"].read_text(encoding="utf-8"))


def serve(args):
    return TestClient(create_app(release_path=args["out"], model_dir=args["model_path"].parent))


def test_the_release_can_be_served_as_is(handoff):
    args = handoff()
    make_release(**args)
    with serve(args) as client:
        assert client.get("/health").json()["reason"] is None
        body = client.post("/predict", json=SAMPLE).json()
    assert body["prediction_vnd"] == read(args)["smoke_test"]["expected_prediction_vnd"]
    assert body["explanation"]["method"] == "linear_shap" and body["warnings"] == []


def test_the_release_records_where_the_model_came_from(handoff):
    args = handoff()
    make_release(**args)
    release = read(args)
    assert (release["model_version"], release["stage"]) == ("v1.0", "candidate")
    assert (release["estimator"], release["run_id"]) == ("ridge_tuned", "tuning-1")
    assert release["training"] == {"partition": "train", "dataset_version": "v1.2", "train_sha256": TRAIN_SHA,
                                   "folds_sha256": FOLDS_SHA, "offers": 120, "families": 30}
    assert release["data_as_of"] == "2026-12-03" and release["interval"] is None


def test_the_release_has_no_offer_identifiers(handoff):
    args = handoff()
    make_release(**args)
    text = args["out"].read_text(encoding="utf-8")
    assert "private" not in text and "fam-" not in text


def test_domain_offers_values_seen_three_times_and_merges_spellings():
    df = train_rows()[0]
    df["brand"] = ["Acme"] * (len(df) - 7) + ["ACME ", "Zeta", "Zeta", "ZETA®", "Rare", "rare", pd.NA]
    df["retailer"] = "the-gioi-di-dong"
    domain = build_domain(df)
    assert domain["brand"] == {"type": "category", "rare_values": ["Rare"], "options": [
        {"value": "Acme", "label": "Acme"}, {"value": "Zeta", "label": "Zeta"}]}
    assert domain["retailer"]["options"] == [{"value": "the-gioi-di-dong", "label": "Thế Giới Di Động"}]


def test_domain_covers_every_input_with_the_values_of_train():
    domain = build_domain(train_rows()[0])
    assert list(domain) == MODEL_INPUT
    assert domain["ram_gb"] == {"type": "number", "train_min": 6, "train_max": 12}
    assert domain["has_ois"] == {"type": "binary", "train_values": [1]}
    assert domain["is_foldable"] == {"type": "binary", "train_values": [0, 1]}
    assert domain["collected_at"] == {"type": "date", "train_min": "2026-12-01", "train_max": "2026-12-03"}


def test_tree_model_needs_no_train_means(handoff):
    args = handoff(model=fit("xgboost_selected"))
    make_release(**args)
    assert read(args)["feature_means"] is None
    with serve(args) as client:
        assert client.post("/predict", json=SAMPLE).json()["explanation"]["method"] == "tree_shap"


def test_ram_and_storage_share_a_group_when_the_model_uses_their_ratio(handoff):
    args = handoff()
    make_release(**args)
    assert {"ram", "storage"} <= {g["key"] for g in read(args)["explanation_groups"]}
    args = handoff(model=fit("ridge_fe"))
    make_release(**args)
    assert ["ram_gb", "storage_gb"] in [g["fields"] for g in read(args)["explanation_groups"]]
    with serve(args) as client:
        assert client.post("/predict", json=SAMPLE).json()["explanation"] is not None


def test_other_model_file_is_refused_before_it_is_loaded(handoff, tmp_path):
    marker = tmp_path / "marker"
    args = handoff(model=Marker(marker), artifact_sha256="0" * 64)
    with pytest.raises(ValueError, match="SHA-256"):
        make_release(**args)
    assert not marker.exists() and not args["out"].exists()


@pytest.mark.parametrize("changes, message", [
    ({"train_sha256": "c" * 64}, "train.csv"),
    ({"folds_sha256": "c" * 64}, "folds.csv"),
    ({"run_id": ""}, "run_id"),
    ({"smoke_test": {"input": SAMPLE, "expected_prediction_vnd": 1}}, "smoke_test_failed"),
    ({"libraries": {"python": "3.12", "scikit-learn": "1.0", "numpy": "1", "pandas": "1"}}, "scikit-learn"),
])
def test_wrong_handoff_keeps_the_previous_release(handoff, changes, message):
    args = handoff(**changes)
    args["out"].write_text("previous", encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        make_release(**args)
    assert args["out"].read_text(encoding="utf-8") == "previous"


def test_library_that_built_the_model_must_be_declared(handoff):
    libraries = {"python": ".".join(platform.python_version_tuple()[:2]),
                 **{n: version(n) for n in ("scikit-learn", "numpy", "pandas")}}
    with pytest.raises(ValueError, match="xgboost"):
        make_release(**handoff(model=fit("xgboost_selected"), libraries=libraries))


def command(args, *extra):
    return ["--model", str(args["model_path"]), "--handoff", str(args["handoff_path"]), "--out", str(args["out"]),
            "--train-dir", str(args["train_dir"]), "--model-version", "v1.0", *extra]


def test_command_reports_how_many_train_offers_get_no_price(handoff, capsys, fitted):
    fitted_low = fit("ridge_selected")
    fitted_low[-1].intercept_ -= 25_000_000
    negative = int((fitted_low.predict(train_rows()[0]) <= 0).sum())
    assert 0 < negative < 120
    args = handoff(model=fitted_low, smoke_test={"input": SAMPLE | {"storage_gb": 2048}, "expected_prediction_vnd": round(
        float(fitted_low.predict(pd.DataFrame([SAMPLE | {"storage_gb": 2048}], columns=MODEL_INPUT))[0]))})
    main(command(args, "--stage", "candidate"))
    assert f"{negative}/120" in capsys.readouterr().out
    assert read(args)["stage"] == "candidate"
    with pytest.raises(SystemExit, match=f"Cannot mark model final: {negative}"):
        main(command(args, "--stage", "final"))
    assert read(args)["stage"] == "candidate"


def test_valid_final_release_still_supported(handoff):
    args = handoff()
    main(command(args, "--stage", "final"))
    assert read(args)["stage"] == "final"


def test_command_fails_with_a_reason(handoff, capsys):
    with pytest.raises(SystemExit) as caught:
        main(command(handoff(run_id="")))
    assert "run_id" in str(caught.value)


@pytest.mark.parametrize("arguments, code, expected", [
    (["--help"], 0, "Tạo backend/model_release.json"),
    (["--handoff", "absent.json", "--model-version", "v1.0"], 1, "Chưa tạo được")])
def test_vietnamese_output_survives_a_windows_pipe(arguments, code, expected):
    done = subprocess.run([sys.executable, "-m", "backend.make_release", *arguments], capture_output=True, cwd=ROOT,
                          env={k: v for k, v in os.environ.items() if k != "PYTHONUTF8"} | {"PYTHONIOENCODING": "cp1252"})
    assert done.returncode == code
    assert expected in (done.stdout + done.stderr).decode("utf-8")


@pytest.mark.parametrize("price", [-1.0, 0.4, float("nan"), float("inf")])
def test_final_release_rejects_invalid_batch_before_write(handoff, monkeypatch, price):
    args = handoff()
    args["out"].write_text("previous", encoding="utf-8")
    original = backend.make_release.load_verified

    def load(*args):
        model = original(*args)
        predict = model.predict

        def invalid(frame):
            result = predict(frame).astype(float)
            if len(frame) > 1:
                result[0] = price
            return result

        model.predict = invalid
        return model

    monkeypatch.setattr(backend.make_release, "load_verified", load)
    with pytest.raises(ValueError, match="TRAIN"):
        make_release(**args, stage="final")
    assert args["out"].read_text(encoding="utf-8") == "previous"


def test_log_ridge_price_and_group_shap(handoff):
    from experiments.deployment_review import models
    features, target = train_rows()
    model = models()["ridge_selected_log"].fit(features, target)
    args = handoff(model, estimator="ridge_selected_log")
    make_release(**args)
    with serve(args) as client:
        body = client.post("/predict", json=SAMPLE).json()
    assert "minimal_input" in {w["code"] for w in body["warnings"]}
    assert read(args)["training"]["max_price_vnd"] == int(offers().sale_price_vnd.astype(float).max())
    with serve(args) as client:
        client.app.state.model.release.training.max_price_vnd = 1
        high = client.post("/predict", json=SAMPLE).json()
        assert "above_train_max" in {w["code"] for w in high["warnings"]}
        assert high["prediction_vnd"] == body["prediction_vnd"]
    e = body["explanation"]
    assert e["method"] == "log_ridge_group_shap" and e["unit"] == "vnd"
    assert abs(e["base_value"] + sum(c["contribution"] for c in e["contributions"])
               - body["prediction_vnd"]) <= 100


@pytest.mark.parametrize("values", [[0], [1, -1], [0.1, -0.4, 0, 0.5], [1, 0, -0.7, 0.3, -0.1]])
def test_reference_shap_against_all_orders(values):
    import itertools
    import numpy as np
    from backend.explain import reference_shap
    base, phi = reference_shap(np.log(1e7), np.array(values))
    expected = []
    for order in itertools.permutations(range(len(values))):
        price = base
        row = np.zeros(len(values))
        for i in order:
            new = price * np.exp(values[i])
            row[i] = new - price
            price = new
        expected.append(row)
    np.testing.assert_allclose(phi, np.mean(expected, axis=0), atol=1e-6, rtol=1e-12)
