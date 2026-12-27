"""Freeze one group-based holdout and share it across models."""
import argparse
import hashlib
import json
from pathlib import Path
import pandas as pd
from sklearn.model_selection import GroupShuffleSplit, GroupKFold
from .config import SEED, GROUP, ROW_ID, TARGET, NUMERIC, BINARY, CATEGORICAL, MODEL_INPUT
from .validate import load_dataset, validate_frame


def checksum(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def make_split(df):
    df = df.sort_values(ROW_ID).reset_index(drop=True)
    if df[GROUP].nunique() < 8:
        raise ValueError("Need at least 8 model families for this starter split (more strongly recommended).")
    rem, test = next(GroupShuffleSplit(n_splits=1, test_size=.20, random_state=SEED).split(df, groups=df[GROUP]))
    remaining = df.iloc[rem]
    tr, ca = next(GroupShuffleSplit(n_splits=1, test_size=.15/.80, random_state=SEED+1).split(remaining, groups=remaining[GROUP]))
    out = df[[ROW_ID, GROUP]].copy()
    out["split"] = "train"
    out.loc[remaining.iloc[ca].index, "split"] = "calibration"
    out.loc[df.iloc[test].index, "split"] = "test"
    assert out.groupby(GROUP)["split"].nunique().max() == 1
    return out


def group_cv(groups):
    n = min(5, pd.Series(groups).nunique())
    if n < 3:
        raise ValueError("Need at least 3 training groups for CV.")
    return GroupKFold(n_splits=n)


def load_partition(dataset_path, split_dir, partition="train", *, allow_demo=False, allow_pilot=False):
    """Return X, y, groups, IDs for the selected partition. Do not open test before sign-off."""
    if partition not in {"train", "calibration", "test"}:
        raise ValueError("Unknown partition")
    split_dir = Path(split_dir)
    manifest = json.loads((split_dir / "split_manifest.json").read_text(encoding="utf-8"))
    if manifest.get("demo") and not allow_demo:
        raise ValueError("Demo split cannot be used for official experiments.")
    if manifest.get("pilot") and not allow_pilot:
        raise ValueError("Pilot split requires explicit allow_pilot=True; not official experiments.")
    if checksum(dataset_path) != manifest["dataset_sha256"] or checksum(split_dir / "splits.csv") != manifest["split_sha256"]:
        raise ValueError("Dataset or split checksum mismatch. Use frozen files.")
    df = load_dataset(dataset_path)
    membership = pd.read_csv(split_dir / "splits.csv", dtype=str)
    if membership["split"].isna().any() or set(membership["split"]) != {"train", "test", "calibration"}:
        raise ValueError("Expected three nonempty partitions with known labels.")
    if set(membership[ROW_ID]) != set(df[ROW_ID]) or membership[ROW_ID].duplicated().any():
        raise ValueError("Split IDs do not match dataset.")
    joined = df.merge(membership, on=[ROW_ID, GROUP], validate="one_to_one")
    if len(joined) != len(df) or joined.groupby(GROUP)["split"].nunique().max() != 1:
        raise ValueError("Split group mismatch or leakage.")
    part = joined.loc[joined["split"] == partition].copy()
    X = part[MODEL_INPUT].copy()
    for col in NUMERIC + BINARY:
        X[col] = pd.to_numeric(X[col], errors="raise").astype(float)
    # Convert categorical missing values to numpy NaN for sklearn.
    for col in CATEGORICAL:
        X[col] = X[col].astype(object).where(X[col].notna(), float("nan"))
    return X, pd.to_numeric(part[TARGET]), part[GROUP], part[ROW_ID]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("dataset", type=Path)
    p.add_argument("--out-dir", type=Path, default=Path("data/splits"))
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--demo", action="store_true")
    mode.add_argument("--pilot", action="store_true")
    a = p.parse_args()
    official = Path("data/splits").resolve()
    if (a.demo or a.pilot) and a.out_dir.resolve() == official:
        raise SystemExit("Use a separate --out-dir for demo or pilot splits.")
    df = load_dataset(a.dataset)
    errors = validate_frame(df, min_rows=1 if a.demo or a.pilot else 1000, demo=a.demo)
    if errors:
        raise SystemExit("; ".join(errors))
    a.out_dir.mkdir(parents=True, exist_ok=True)
    split_file = a.out_dir / "splits.csv"
    manifest_file = a.out_dir / "split_manifest.json"
    if split_file.exists() or manifest_file.exists():
        raise SystemExit("Split already exists. Use a new versioned output directory for a reviewed change.")
    result = make_split(df)
    result.to_csv(split_file, index=False, lineterminator="\n")
    counts = {name: {"rows": len(g), "families": int(g[GROUP].nunique())} for name, g in result.groupby("split")}
    manifest = {"dataset_sha256": checksum(a.dataset), "split_sha256": checksum(split_file), "demo": a.demo, "pilot": a.pilot, "seed": SEED, "group": GROUP, "counts": counts}
    manifest_file.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(json.dumps(manifest, indent=2))

if __name__ == "__main__":
    main()
