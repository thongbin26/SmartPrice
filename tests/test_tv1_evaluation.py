import json

import pandas as pd
import pytest
from sklearn.base import clone

from experiments.tv1_evaluation import METRICS, candidates, run, summarize
from experiments.tv1_verify import read_report
from smartprice.checkpoint import ROOT


def test_cv_candidates():
    models = candidates()
    assert len(models) == 9
    for model in models.values():
        clone(model)
    assert models["xgboost_selected"]["features"].selected_features == ("chipset_family", "screen_tier")
    assert "features" not in models["random_forest"].named_steps


def test_mae_ranking_and_sample_std():
    rows = [dict(model=m, **dict.fromkeys(METRICS, v))
            for m, values in {"dummy_median": [10, 10], "a": [2, 8], "b": [5, 5]}.items()
            for v in values]
    ranked = summarize(pd.DataFrame(rows))
    assert list(ranked.model) == ["b", "a", "dummy_median"]
    assert ranked.iloc[0].mae_gain_pct == 50
    assert ranked.iloc[1].mae_vnd_std == pytest.approx(18 ** .5)


def test_reject_existing_output(tmp_path):
    with pytest.raises(FileExistsError):
        run(tmp_path / "missing", tmp_path)


@pytest.mark.parametrize("fault", ["fold", "size", "score", "summary", "candidate", "partition", "run"])
def test_report_integrity(tmp_path, fault):
    meta, cv, summary = read_report(ROOT / "results/metrics")
    if fault == "fold":
        cv.loc[0, "fold"] = 6
    elif fault == "size":
        cv.loc[0, "n_val"] = 129
    elif fault == "score":
        cv.loc[0, "mae_vnd"] = float("inf")
    elif fault == "summary":
        summary.loc[1, "mae_vnd_std"] += 100
    elif fault == "candidate":
        meta["candidate"] = summary.iloc[1].model
    elif fault == "partition":
        meta["partition"] = "other"
    else:
        cv.loc[0, "run_id"] = "unrelated"
    cv.to_csv(tmp_path / "tv1_cv_folds.csv", index=False)
    summary.to_csv(tmp_path / "model_comparison.csv", index=False)
    (tmp_path / "tv1_run.json").write_text(json.dumps(meta), encoding="utf-8")
    with pytest.raises(ValueError):
        read_report(tmp_path)
