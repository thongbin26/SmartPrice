import pandas as pd
import pytest
from sklearn.base import clone

from experiments.tv1_evaluation import METRICS, candidates, run, summarize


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
