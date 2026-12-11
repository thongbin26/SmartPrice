"""Hop nhat data/interim/<retailer>.csv thanh mot bang chuan (TV2-02/03/05).

Cac buoc:
  1. Doc moi interim CSV (bo qua *_sample.csv), kiem tra du 26 cot schema.
  2. Chuan hoa gia tri: brand, os, screen_type, so, nhi phan, placeholder "Dang cap nhat".
  3. Tinh lai ID canonical cho moi nguon theo cung mot quy tac:
       model_family_id = <brand-slug>-<ten model> (bo "dien-thoai", RAM/ROM, "-5g")
       variant_id      = <family>-<ram>gb-<storage>gb  (RAM thieu -> lay tu nguon khac
                         neu cung family+storage chi co 1 gia tri RAM; khong sua feature)
       offer_id        = <retailer>__<variant_id>
  4. Gia tri ngoai khoang hop ly (PLAUSIBLE) -> de trong, ghi <out>_implausible.csv.
     Loai dong: thieu/sai gia, thieu storage, < 5 feature, may pho thong, may tinh bang, BHDT.
  5. Moi retailer+variant giu 1 dong: ngay thu thap moi nhat, roi gia thap nhat.
  6. Ghi dataset, bang mapping ID, thong ke chat luong, SHA-256.

Chay:
  uv run python data/collection/merge_sources.py                       # pilot
  uv run python data/collection/merge_sources.py --out data/processed/dataset.csv
Khong ghi de data/raw, khong sua data/interim.
"""
import argparse
import hashlib
import re
import sys
import unicodedata
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from smartprice.config import BINARY, COLUMNS, FEATURES, NUMERIC, TARGET  # noqa: E402

PLACEHOLDERS = {"dang cap nhat", "khong ro", "n/a", "na", "none", "null", "-", "khong"}
BRAND_CASE = {"oppo": "OPPO", "honor": "HONOR", "zte": "ZTE", "tcl": "TCL", "inoi": "INOI",
              "oscal": "OSCAL", "redmagic": "REDMAGIC", "hmd": "HMD"}
# Khoang hop ly cho smartphone. Ngoai khoang = loi doc thong so (vd PWM 3840Hz, "Dai 166.89 mm",
# pin "3.1490") -> de trong (khong tu sua, khong doan). So luong ghi vao file quality.
PLAUSIBLE = {"ram_gb": (1, 24), "storage_gb": (8, 2048), "screen_size": (3.5, 8.5),
             "resolution_width": (240, 4000), "resolution_height": (240, 4000), "refresh_rate": (30, 240),
             "rear_camera_mp": (2, 250), "front_camera_mp": (2, 100), "battery_mah": (1000, 10000),
             "charging_watt": (5, 240)}
TABLET_NAME = r"\b(?:i?pad|tab)\b"
ANDROID_SKINS = ("android", "hyperos", "coloros", "magicos", "one ui", "myos", "hios", "flyme",
                 "redmagic os", "nothing os", "emui", "funtouch", "realme ui", "dokeos", "doke os",
                 "xos", "originos")


def slugify(text):
    text = str(text).replace("đ", "d").replace("Đ", "D")
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def norm_brand(value):
    if pd.isna(value):
        return pd.NA
    key = str(value).strip().lower()
    return BRAND_CASE.get(key, key.title() if key.isalpha() else str(value).strip())


def norm_os(value):
    if pd.isna(value):
        return pd.NA
    v = str(value).lower()
    if "ios" in v and "hios" not in v:
        return "iOS"
    if any(s in v for s in ANDROID_SKINS):
        return "Android"
    return pd.NA  # S30+, Mocor (may pho thong, bi loai sau) hoac gia tri sai cot (vd ten chip)


def norm_screen(value):
    if pd.isna(value):
        return pd.NA
    v = str(value).lower()
    if "amoled" in v:
        return "AMOLED"
    if "oled" in v or "retina xdr" in v or "promotion" in v or "dynamic island" in v:
        return "OLED"
    if any(s in v for s in ("lcd", "ips", "tft", "pls")):
        return "LCD"
    return pd.NA  # vd "HD+" la do phan giai, khong phai loai man hinh


def family_slug(src_family, brand):
    s = slugify(src_family)
    s = re.sub(r"^(dien-thoai-di-dong|dien-thoai)-", "", s)
    s = re.sub(r"(-(chinh-hang|vn|vn-a|bhdt))+$", "", s)
    s = re.sub(r"(-\d+(\.\d+)?(gb|tb))+$", "", s)      # bo duoi -8gb-256gb, -1tb
    s = re.sub(r"-\d{1,2}-(32|64|128|256|512|1024)$", "", s)  # bo cap RAM-ROM: -8-256 (giu so model)
    s = re.sub(r"-(chinh-hang|vn|vn-a|bhdt)$", "", s)
    s = re.sub(r"-(5g|4g|lte)$", "", s)                 # ban 4G/5G cung ten -> cung family (variant tach rieng)
    s = re.sub(r"(fold|flip)-(\d)", r"\1\2", s)         # z-fold-8 == z-fold8
    b = slugify(brand)
    if b and not s.startswith(b + "-"):
        s = f"{b}-{s}"
    return s


def num_tag(x):
    x = float(x)
    return str(int(x)) if x.is_integer() else str(x).replace(".", "p")


def load_interim(paths):
    frames = []
    for p in paths:
        df = pd.read_csv(p, dtype=str, encoding="utf-8-sig", keep_default_na=False, na_values=[""])
        missing = sorted(set(COLUMNS) - set(df.columns))
        if missing:
            raise SystemExit(f"{p.name}: thieu cot {missing}")
        df = df[COLUMNS].copy()
        df["source_file"] = p.name
        frames.append(df)
        print(f"  doc {p.name}: {len(df)} dong")
    return pd.concat(frames, ignore_index=True)


def clean(df):
    df = df.copy()
    for c in df.columns:
        df[c] = df[c].str.strip()
        is_ph = df[c].map(lambda v: isinstance(v, str) and slugify(v).replace("-", " ") in PLACEHOLDERS)
        df.loc[is_ph | (df[c] == ""), c] = pd.NA
    df["brand"] = df["brand"].map(norm_brand)
    df["os"] = df["os"].map(norm_os)
    df["screen_type"] = df["screen_type"].map(norm_screen)
    df["retailer"] = df["retailer"].map(lambda v: slugify(v) if pd.notna(v) else v)
    for c in NUMERIC + [TARGET]:
        n = pd.to_numeric(df[c], errors="coerce")
        df[c] = n.where(n > 0)
    for c in BINARY:
        n = pd.to_numeric(df[c], errors="coerce")
        df[c] = n.where(n.isin([0, 1]))
    df["collected_at"] = pd.to_datetime(df["collected_at"], errors="coerce").dt.strftime("%Y-%m-%d")
    return df


def plausibility(df):
    """Gia tri ngoai khoang hop ly -> NA. Tra ve (df, bang log tung o bi xoa)."""
    df = df.copy()
    logs = []
    for c, (lo, hi) in PLAUSIBLE.items():
        bad = df[c].notna() & ((df[c] < lo) | (df[c] > hi))
        # may phong thuong (bi loai sau) giu nguyen de luat feature_phone con nhan ra
        if c in ("storage_gb", "screen_size", "ram_gb"):
            bad &= ~((df["storage_gb"] < 8) | (df["screen_size"] < 4))
        if c == "screen_size":
            bad &= ~((df[c] > hi) & (df[c] <= 14))   # 8.5-14": may tinh bang, luat tablet xu ly
        for i in df.index[bad]:
            logs.append({"retailer": df.at[i, "retailer"], "model_name": df.at[i, "model_name"],
                         "column": c, "value": df.at[i, c], "range": f"{lo}-{hi}"})
        df.loc[bad, c] = pd.NA
    return df, pd.DataFrame(logs, columns=["retailer", "model_name", "column", "value", "range"])


def assign_ids(df):
    df = df.copy()
    df["src_offer_id"], df["src_family_id"], df["src_variant_id"] = df["offer_id"], df["model_family_id"], df["variant_id"]
    df["model_family_id"] = [family_slug(f if pd.notna(f) else m, b)
                             for f, m, b in zip(df["src_family_id"], df["model_name"], df["brand"])]
    # RAM dung cho ID: gia tri that, hoac gia tri duy nhat cua cung family+storage o nguon khac.
    known = df.dropna(subset=["ram_gb", "storage_gb"]).groupby(["model_family_id", "storage_gb"])["ram_gb"]
    unique_ram = known.agg(lambda s: s.iloc[0] if s.nunique() == 1 else pd.NA)
    key = list(zip(df["model_family_id"], df["storage_gb"]))
    id_ram = df["ram_gb"].fillna(pd.Series([unique_ram.get(k, pd.NA) for k in key], index=df.index))
    df["ram_for_id"] = id_ram

    def vid(row):
        if pd.isna(row["storage_gb"]):
            return pd.NA
        ram = f"-{num_tag(row['ram_for_id'])}gb" if pd.notna(row["ram_for_id"]) else ""
        return f"{row['model_family_id']}{ram}-{num_tag(row['storage_gb'])}gb"

    df["variant_id"] = df.apply(vid, axis=1)
    # 4G va 5G cung ten: chi tach variant khi du lieu CO CA ban 4G ro rang va 5G ro rang
    # (ten co 4g/lte hoac has_5g=0 / ten co 5g hoac has_5g=1). Ban 5G them hau to "-5g".
    text = (df["model_name"].fillna("") + " " + df["src_family_id"].fillna("")).map(slugify)
    name5 = text.str.contains(r"(?:^|-)5g(?:-|$)")
    name4 = text.str.contains(r"(?:^|-)(?:4g|lte)(?:-|$)") & ~name5
    is5g = name5 | (~name4 & (df["has_5g"] == 1))      # ten san pham uu tien hon has_5g
    is4g = name4 | (~name5 & (df["has_5g"] == 0))
    has_both = pd.DataFrame({"v": df["variant_id"], "g5": is5g, "g4": is4g}).groupby("v")[["g5", "g4"]].any().all(axis=1)
    split_v = set(has_both[has_both].index)
    df.loc[df["variant_id"].isin(split_v) & is5g, "variant_id"] += "-5g"
    df["offer_id"] = df["retailer"] + "__" + df["variant_id"]
    return df


def filter_and_dedup(df):
    df = df.copy()
    df["status"] = "kept"
    df.loc[df["storage_gb"].isna(), "status"] = "rejected:missing_storage"
    df.loc[df[TARGET].isna(), "status"] = "rejected:invalid_price"
    df.loc[df["collected_at"].isna() | df["source_url"].isna(), "status"] = "rejected:missing_metadata"
    df.loc[df[FEATURES].notna().sum(axis=1) < 5, "status"] = "rejected:lt5_features"
    # May pho thong (khong phai smartphone): bo nho < 8GB hoac man hinh < 4 inch.
    feature_phone = (df["storage_gb"] < 8) | (df["screen_size"] < 4)
    df.loc[feature_phone, "status"] = "rejected:feature_phone"
    # May tinh bang: ten co Pad/Tab/iPad, hoac man hinh > 8.5" ma khong phai may gap
    tablet = (df["model_name"].fillna("").str.contains(TABLET_NAME, case=False)
              | ((df["screen_size"] > PLAUSIBLE["screen_size"][1]) & (df["is_foldable"] != 1)))
    df.loc[tablet, "status"] = "rejected:tablet"
    # BHĐT = may da kich hoat bao hanh dien tu, khong phai gia may moi khong dieu kien.
    df.loc[df["model_name"].fillna("").map(slugify).str.contains(r"(?:^|-)bhdt(?:-|$)"), "status"] = "rejected:activated_bhdt"
    ok = df["status"] == "kept"
    order = df[ok].sort_values(["collected_at", TARGET], ascending=[False, True], kind="stable")
    dup_idx = order[order.duplicated(["retailer", "variant_id"])].index
    df.loc[dup_idx, "status"] = "duplicate:same_retailer_variant"
    return df


def quality_summary(out, mapping):
    rows = [("rows", "all", len(out)), ("families", "all", out["model_family_id"].nunique()),
            ("variants", "all", out["variant_id"].nunique())]
    rows += [("rows", r, n) for r, n in out["retailer"].value_counts().items()]
    rows += [("families", r, n) for r, n in out.groupby("retailer")["model_family_id"].nunique().items()]
    rows += [("status", s, n) for s, n in mapping["status"].value_counts().items()]
    rows += [("variants_in_n_retailers", str(k), v)
             for k, v in out.groupby("variant_id")["retailer"].nunique().value_counts().sort_index().items()]
    rows += [("missing_pct", c, round(out[c].isna().mean() * 100, 1)) for c in COLUMNS]
    return pd.DataFrame(rows, columns=["metric", "key", "value"])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--interim", type=Path, default=ROOT / "data/interim")
    ap.add_argument("--out", type=Path, default=ROOT / "data/processed/pilot.csv")
    args = ap.parse_args()

    paths = sorted(p for p in args.interim.glob("*.csv") if not p.stem.endswith("_sample"))
    if not paths:
        raise SystemExit(f"Khong co file interim trong {args.interim}")
    print(f"Hop nhat {len(paths)} file:")
    df, implausible = plausibility(clean(load_interim(paths)))
    df = filter_and_dedup(assign_ids(df))

    out = df[df["status"] == "kept"][COLUMNS].sort_values(["retailer", "variant_id"]).reset_index(drop=True)
    for c in NUMERIC + BINARY + [TARGET]:
        out[c] = out[c].map(lambda v: num_tag(v).replace("p", ".") if pd.notna(v) else v)
    out["release_year"] = out["release_year"].map(lambda v: str(int(float(v))) if pd.notna(v) else v)

    mapping = df[["source_file", "retailer", "src_offer_id", "src_family_id", "src_variant_id", "model_name",
                  "model_family_id", "variant_id", "offer_id", "ram_gb", "ram_for_id", "storage_gb",
                  TARGET, "collected_at", "status"]]

    args.out.parent.mkdir(parents=True, exist_ok=True)
    stem = args.out.with_suffix("")
    out.to_csv(args.out, index=False, encoding="utf-8")
    mapping.to_csv(f"{stem}_id_mapping.csv", index=False, encoding="utf-8-sig")
    summary = quality_summary(out, mapping)
    kept_names = set(out["model_name"])
    implausible = implausible[implausible["model_name"].isin(kept_names)]
    if len(implausible):
        summary = pd.concat([summary, pd.DataFrame([("implausible_set_na", c, n) for c, n in
                             implausible["column"].value_counts().items()], columns=summary.columns)])
    implausible.to_csv(f"{stem}_implausible.csv", index=False, encoding="utf-8-sig")
    summary.to_csv(f"{stem}_quality.csv", index=False, encoding="utf-8-sig")
    sha = hashlib.sha256(args.out.read_bytes()).hexdigest()
    Path(f"{args.out}.sha256").write_text(f"{sha}  {args.out.name}\n", encoding="utf-8")

    print("\nTrang thai dong:", mapping["status"].value_counts().to_dict())
    print("O ngoai khoang hop ly -> de trong:", implausible["column"].value_counts().to_dict(),
          f"(chi tiet: {Path(f'{stem}_implausible.csv').name})")
    print(f"Ket qua: {len(out)} dong | {out['model_family_id'].nunique()} family | "
          f"{out['variant_id'].nunique()} variant | theo nguon: {out['retailer'].value_counts().to_dict()}")
    print(f"Ghi: {args.out.name}, {Path(f'{stem}_id_mapping.csv').name}, {Path(f'{stem}_quality.csv').name}")
    print(f"SHA-256: {sha}")
    print(f"Kiem tra tiep: uv run python -m smartprice.validate {args.out.relative_to(ROOT).as_posix()} --pilot")


if __name__ == "__main__":
    main()
