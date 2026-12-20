"""Train-only diagnostics from PRs #2 and #5, using the common pipeline."""
import argparse
from pathlib import Path

import pandas as pd
from sklearn.model_selection import GridSearchCV

from smartprice.checkpoint import DATA, SPLIT, pipelines, training_data
from smartprice.split import group_cv


def compare(model, grid, X, y, groups):
    search = GridSearchCV(model, grid, scoring="neg_mean_absolute_error",
                          return_train_score=True, refit=False, error_score="raise",
                          cv=group_cv(groups), n_jobs=1)
    search.fit(X, y, groups=groups)
    scores = pd.DataFrame(search.cv_results_)
    out = scores[["params", "mean_fit_time", "rank_test_score"]].copy()
    out["train_mae_vnd"] = -scores.mean_train_score
    out["validation_mae_vnd"] = -scores.mean_test_score
    out["gap_vnd"] = out.validation_mae_vnd - out.train_mae_vnd
    out["ratio"] = out.validation_mae_vnd / out.train_mae_vnd.where(out.train_mae_vnd > 0)
    return out.sort_values("rank_test_score")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=DATA)
    parser.add_argument("--split-dir", type=Path, default=SPLIT)
    parser.add_argument("--official", action="store_true")
    parser.add_argument("--rf-grid", action="store_true")
    args = parser.parse_args()
    meta, X, y, groups, ids = training_data(args.dataset, args.split_dir, pilot=not args.official)
    print(meta["dataset_sha256"], meta["split_sha256"])
    models = dict(pipelines())
    if args.rf_grid:
        grid = {"model__n_estimators": [500], "model__min_samples_leaf": [1, 2, 4],
                "model__max_features": [1.0, 0.5, "sqrt"]}
        print(compare(models["random_forest"], grid, X, y, groups).to_string(index=False))
    else:
        for name in ("random_forest", "xgboost", "xgboost_fe"):
            print(name, compare(models[name], {}, X, y, groups).to_string(index=False))
