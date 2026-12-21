"""Audit data/interim/fptshop.csv theo 5 chiều chất lượng và schema SmartPrice."""
from __future__ import annotations

import sys
import unicodedata
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from smartprice.config import FEATURES, GROUP, TARGET  # noqa: E402
from smartprice.validate import load_dataset, validate_frame  # noqa: E402

CSV_PATH = ROOT / "data" / "interim" / "fptshop.csv"
FIG_DIR = ROOT / "results" / "figures"


def main() -> None:
    if not CSV_PATH.exists():
        raise SystemExit(f"Chưa có file {CSV_PATH}.")

    df = load_dataset(CSV_PATH)
    print(f"=== TỔNG QUAN: {len(df)} dòng | {df[GROUP].nunique()} families | {df['variant_id'].nunique()} variants ===")

    # 1. Hợp đồng schema (pilot: cho phép < 1000 dòng)
    errors = validate_frame(df, min_rows=1, demo=False)
    print("\n[Schema Errors]:", "PASS" if not errors else errors)

    # 2. Accuracy & Consistency bổ sung
    bad_prefix = int((~df["offer_id"].str.startswith("fptshop__")).sum())
    rw = pd.to_numeric(df["resolution_width"], errors="coerce")
    rh = pd.to_numeric(df["resolution_height"], errors="coerce")
    swapped = int(((rw > rh) & rw.notna() & rh.notna()).sum())
    non_nfc = 0
    for col in ["model_name", "brand", "chipset", "screen_type", "os"]:
        vals = df[col].dropna()
        non_nfc += int(vals.apply(lambda s: s != unicodedata.normalize("NFC", s)).sum())

    print(f"[Consistency] offer_id sai tiền tố 'fptshop__': {bad_prefix}")
    print(f"[Consistency] resolution_width > resolution_height: {swapped}")
    print(f"[Uniformity]  Ô text chưa chuẩn Unicode NFC: {non_nfc}")

    # 3. Completeness
    feat_cnt = df[FEATURES].notna().sum(axis=1)
    print(f"[Completeness] Số feature nghiệp vụ/dòng: min={feat_cnt.min()}, median={feat_cnt.median()}, max={feat_cnt.max()}")
    miss_pct = (df[FEATURES].isna().mean() * 100).round(1).sort_values(ascending=False)
    print("\n[Missing rate (%) theo từng cột FEATURES]:")
    print(miss_pct.to_string())

    # 4. Outlier check (IQR + Modified Z-Score MAD) — chỉ gắn cờ rà soát, KHÔNG tự xóa flagship
    prices = pd.to_numeric(df[TARGET], errors="coerce")
    q1, q3 = prices.quantile(0.25), prices.quantile(0.75)
    iqr = q3 - q1
    med = prices.median()
    mad = np.median(np.abs(prices.dropna() - med))

    iqr_flag = (prices < q1 - 1.5 * iqr) | (prices > q3 + 1.5 * iqr)
    mad_flag = (
        (0.6745 * (prices - med) / mad).abs() > 3.5
        if mad > 0
        else pd.Series(False, index=df.index)
    )
    flagged = df[iqr_flag | mad_flag]
    print(f"\n[Outlier Check] Số dòng cần soát tay (IQR hoặc MAD): {len(flagged)}")
    if len(flagged) > 0:
        print(flagged[["offer_id", "model_name", "ram_gb", "storage_gb", TARGET]].to_string(index=False))

    # 5. Trực quan hóa missingno (nếu đã cài)
    try:
        import matplotlib.pyplot as plt
        import missingno as msno

        FIG_DIR.mkdir(parents=True, exist_ok=True)
        msno.matrix(df[FEATURES], sparkline=True)
        plt.title("FPT Shop Interim - Nullity Matrix")
        plt.tight_layout()
        plt.savefig(FIG_DIR / "fptshop_nullity_matrix.png", dpi=150)
        plt.close()

        msno.heatmap(df[FEATURES])
        plt.title("FPT Shop Interim - Nullity Correlation")
        plt.tight_layout()
        plt.savefig(FIG_DIR / "fptshop_nullity_heatmap.png", dpi=150)
        plt.close()
        print(f"\nĐã lưu biểu đồ missingno vào {FIG_DIR}")
    except ImportError:
        print("\n(Chưa cài missingno trong .venv; nếu cần vẽ chạy: uv add --dev missingno)")


if __name__ == "__main__":
    main()
