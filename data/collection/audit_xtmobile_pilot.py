"""Read-only quality audit for the XTmobile pilot hand-off."""
from __future__ import annotations

import json
import re
import sys
import unicodedata
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from smartprice.config import BINARY, COLUMNS, FEATURES, GROUP  # noqa: E402
DATA = ROOT / "data" / "interim" / "xtmobile.csv"
FPT = ROOT / "data" / "interim" / "fptshop.csv"
RUN = ROOT / "data" / "raw" / "xtmobile" / "20261218_234929_525271"
USED = re.compile(r"(?i)cũ|\bcu\b|like[ -]?new|99%|98%|97%|95%|xách tay|lock|nobox|refurbished|cpo|đã kích hoạt|nội địa|LL/A|CH/A")
PII = re.compile(r"(?i)[\w.+-]+@[\w.-]+\.[a-z]{2,}|(?<!\d)(?:\+?84|0)(?:[ .()-]*\d){8,10}(?!\d)")


def main() -> None:
    df = pd.read_csv(DATA, dtype=str, keep_default_na=False)
    fpt = pd.read_csv(FPT, dtype=str, keep_default_na=False) if FPT.exists() else pd.DataFrame()
    events = [json.loads(line) for line in (RUN / "events.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    raw_records = [json.loads(line) for line in (RUN / "raw_records.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    feature_missing = {c: round(float((df[c] == "").mean() * 100), 1) for c in FEATURES}
    all_missing = {c: round(float((df[c] == "").mean() * 100), 1) for c in COLUMNS}
    prices = pd.to_numeric(df["sale_price_vnd"], errors="coerce")
    q1, q3 = prices.quantile(.25), prices.quantile(.75)
    mad = float((prices - prices.median()).abs().median())
    outliers = []
    monotonic = []
    for family, group in df.assign(_price=prices, _storage=pd.to_numeric(df["storage_gb"], errors="coerce")).groupby(GROUP):
        ordered = group.dropna(subset=["_storage"]).sort_values("_storage")
        if len(ordered) > 1:
            pairs = ordered[["_storage", "_price", "variant_id", "source_url"]].to_dict("records")
            if any(pairs[i + 1]["_price"] < pairs[i]["_price"] for i in range(len(pairs) - 1)):
                monotonic.append({"family": family, "variants": pairs})
        if len(group) >= 3:
            med = group["_price"].median()
            fam_mad = (group["_price"] - med).abs().median()
            for _, row in group.iterrows():
                if (fam_mad and abs(row["_price"] - med) > 3 * 1.4826 * fam_mad) or (med and abs(row["_price"] / med - 1) > .30):
                    outliers.append({"family": family, "variant_id": row["variant_id"], "price": int(row["_price"]), "family_median": int(med)})
    check = {
        "rows": len(df),
        "families": int(df[GROUP].nunique()),
        "columns_match_COLUMNS": list(df.columns) == COLUMNS,
        "utf8_bom": DATA.read_bytes().startswith(b"\xef\xbb\xbf"),
        "nfc_violations": int(sum(1 for value in df.astype(str).values.ravel() if unicodedata.normalize("NFC", value) != value)),
        "sentinel_cells": int(sum(
            1 for col in FEATURES + ["sale_price_vnd"] for value in df[col]
            if value.casefold() in {"n/a", "na", "nan", "null", "none", "-", "không", "đang cập nhật", "chưa cập nhật", "-1"}
            or (col not in BINARY and value == "0")
        )),
        "duplicate_offer_id": int(df["offer_id"].duplicated().sum()),
        "duplicate_retailer_variant": int(df.duplicated(["retailer", "variant_id"]).sum()),
        "duplicate_source_url": int(df["source_url"].duplicated().sum()),
        "non_apple_ios": int(((df["brand"] != "Apple") & (df["os"].str.casefold() == "ios")).sum()),
        "resolution_label_in_screen_type": int(df["screen_type"].str.contains(r"(?i)HD\+|FHD\+|2K\+|QHD\+|WQHD\+|1\.5K|4K", regex=True).sum()),
        "used_markers_in_url_or_title": int((df["source_url"] + " " + df["model_name"]).str.contains(USED).sum()),
        "pii_patterns_in_csv": int(df.astype(str).apply(lambda col: col.str.contains(PII, regex=True)).sum().sum()),
        "pii_patterns_in_raw_records": int(sum(len(PII.findall(json.dumps(record, ensure_ascii=False))) for record in raw_records)),
        "missing_pct_all_columns": all_missing,
        "missing_pct_features": feature_missing,
        "price_stats": {
            "count": int(prices.count()), "mean": round(float(prices.mean()), 0), "median": int(prices.median()),
            "std": round(float(prices.std(ddof=1)), 0), "min": int(prices.min()), "Q1": int(q1),
            "Q3": int(q3), "max": int(prices.max()), "IQR": int(q3 - q1), "MAD": int(mad),
        },
        "family_price_outliers": outliers,
        "non_monotone_storage_prices": monotonic,
        "event_counts": pd.Series([event["status"] for event in events]).value_counts().to_dict(),
        "samples": df[["model_family_id", "variant_id", "model_name", "brand", "storage_gb", "sale_price_vnd", "source_url"]].head(8).to_dict("records"),
        "fpt_rows": len(fpt),
        "shared_family_ids_with_fpt": sorted(set(df[GROUP]) & set(fpt[GROUP])) if len(fpt) else [],
    }
    print(json.dumps(check, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
