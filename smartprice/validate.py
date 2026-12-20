"""Validate the canonical cleaned dataset, not raw HTML. No ML fitting here."""
import argparse
from pathlib import Path
from urllib.parse import urlparse
import numpy as np
import pandas as pd
from .offer import url_key
from .config import COLUMNS, REQUIRED, FEATURES, NUMERIC, BINARY, TARGET, ROW_ID, GROUP


def load_dataset(path):
    # Keep raw strings for schema checks; blanks become NA; never infer IDs as numbers.
    return pd.read_csv(path, dtype=str, keep_default_na=False, na_values=[""]).apply(lambda c: c.str.strip().replace("", pd.NA))


def validate_frame(df, *, min_rows=1000, demo=False):
    errors = []
    missing = sorted(set(COLUMNS) - set(df.columns))
    if missing:
        return [f"Missing columns: {missing}"]
    if len(df) < min_rows:
        errors.append(f"Only {len(df)} rows; minimum is {min_rows}.")
    for name in REQUIRED:
        if df[name].isna().any():
            errors.append(f"{name}: {int(df[name].isna().sum())} missing required values.")
    if df[ROW_ID].duplicated().any():
        errors.append("Duplicate offer_id.")
    if df.duplicated(["retailer", "variant_id"]).any():
        errors.append("Duplicate retailer + variant_id: keep one offer per snapshot.")
    if df.groupby("variant_id")[GROUP].nunique().gt(1).any():
        errors.append("A variant_id maps to multiple model families.")
    for name in [GROUP, "variant_id"]:
        if not df[name].dropna().str.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*").all():
            errors.append(f"{name}: use lowercase ASCII slug.")
    for name in NUMERIC + BINARY + [TARGET]:
        s = df[name]
        n = pd.to_numeric(s, errors="coerce")
        valid = s.notna()
        arr = n.to_numpy(dtype=float, na_value=np.nan)
        bad = valid & ~np.isfinite(arr)
        if name in BINARY:
            bad |= valid & ~n.isin([0, 1])
        else:
            bad |= valid & (n <= 0)
        if name in [TARGET, "release_year"]:
            bad |= valid & (n % 1 != 0)
        if bad.any():
            errors.append(f"{name}: {int(bad.sum())} invalid numeric values.")
    dates = pd.to_datetime(df["collected_at"], format="%Y-%m-%d", errors="coerce")
    if dates.isna().any() or not df["collected_at"].dropna().str.fullmatch(r"\d{4}-\d{2}-\d{2}").all():
        errors.append("collected_at must be YYYY-MM-DD.")
    years = pd.to_numeric(df["release_year"], errors="coerce")
    if ((years > dates.dt.year) | (years < 1990)).fillna(False).any():
        errors.append("release_year inconsistent with collection date.")
    if df[FEATURES].notna().sum(axis=1).lt(5).any():
        errors.append("Some rows have fewer than 5 observed business features.")
    if df["source_url"].dropna().map(url_key).duplicated().any():
        errors.append("Duplicate product URL.")
    for u in df["source_url"].dropna():
        parts = urlparse(u)
        if parts.scheme not in {"http", "https"} or not parts.hostname:
            errors.append("Invalid source_url; expected HTTP(S) product link.")
            break
    if not demo and (df["source_url"].str.contains(r"example\.invalid|example\.com", case=False, na=False).any() or df["retailer"].str.contains("SYNTHETIC", case=False, na=False).any()):
        errors.append("Synthetic/example data cannot be used as official data.")
    return errors


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("path", type=Path)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--demo", action="store_true", help="Allow small synthetic test fixture only")
    mode.add_argument("--pilot", action="store_true", help="Check a small real-data pilot, not official acceptance")
    args = p.parse_args()
    df = load_dataset(args.path)
    errors = validate_frame(df, min_rows=1 if args.demo or args.pilot else 1000, demo=args.demo)
    print(f"rows={len(df)} | families={df[GROUP].nunique() if GROUP in df else '?'} | demo={args.demo} | pilot={args.pilot}")
    if errors:
        for e in errors: print("ERROR:", e)
        raise SystemExit(1)
    print("PASS: canonical schema checks. Source legality, relevance and data quality require human review.")
    print("Missing rates (%):", (df[FEATURES].isna().mean() * 100).round(1).to_dict())

if __name__ == "__main__":
    main()
