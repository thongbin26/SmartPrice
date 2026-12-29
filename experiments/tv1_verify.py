"""Validate the published v1.2 CV tables without loading any offer data."""
import json

import numpy as np
import pandas as pd

from experiments.tv1_evaluation import METRICS, candidates, summarize
from smartprice.config import SEED


def read_report(folder):
    meta = json.loads((folder / "tv1_run.json").read_text(encoding="utf-8"))
    cv = pd.read_csv(folder / "tv1_cv_folds.csv")
    summary = pd.read_csv(folder / "model_comparison.csv")
    expected = dict(partition="train", rows=650, groups=139, folds=5, seed=SEED)
    if any(meta.get(key) != value for key, value in expected.items()):
        raise ValueError("Unexpected TRAIN manifest")
    rid = meta.get("run_id")
    if not rid or not cv.run_id.eq(rid).all():
        raise ValueError("Inconsistent run ID")
    pairs = {(model, k) for model in candidates() for k in range(1, 6)}
    if len(cv) != len(pairs) or set(zip(cv.model, cv.fold)) != pairs:
        raise ValueError("Missing, duplicate or unknown model/fold")
    families = cv.fold.map({1: 27, 2: 28, 3: 28, 4: 28, 5: 28})
    if not (cv.n_train.eq(520) & cv.n_val.eq(130) & cv.families_val.eq(families)).all():
        raise ValueError("Unexpected v1.2 fold sizes")
    if not np.isfinite(cv[METRICS]).all().all():
        raise ValueError("Non-finite score")
    ranked = summarize(cv)
    ranked.insert(0, "run_id", rid)
    try:
        pd.testing.assert_frame_equal(summary, ranked, rtol=1e-10, atol=1e-10)
    except AssertionError as exc:
        raise ValueError("Comparison differs from fold results") from exc
    if meta.get("candidate") != ranked.iloc[0].model:
        raise ValueError("Incorrect tuning candidate")
    return meta, cv, summary
