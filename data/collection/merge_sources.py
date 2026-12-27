# Hợp nhất data/interim/<retailer>.csv của cả nhóm thành một bảng chuẩn (TV2-02/03/05)
# Chạy:
#   uv run python data/collection/merge_sources.py                                    (ghi pilot.csv)
#   uv run python data/collection/merge_sources.py --out data/processed/dataset.csv   (bản đầy đủ)
# Các bước:
#   1. Đọc mọi file interim (bỏ *_sample.csv), kiểm tra đủ 26 cột schema
#   2. Chuẩn hóa giá trị: brand, os, screen_type, số, cột 0/1, chữ "Đang cập nhật" -> trống
#   3. Giá trị ngoài khoảng hợp lý -> để trống (ghi lại vào file <out>_implausible.csv)
#   4. Tính lại ID theo cùng một quy tắc cho mọi nguồn:
#        model_family_id = <hãng>-<tên model>        (bỏ "điện thoại", RAM/ROM, "-5g")
#        variant_id      = <family>-<ram>gb-<rom>gb
#        offer_id        = <retailer>__<variant_id>
#   5. Loại dòng: thiếu/sai giá, thiếu ROM, < 5 feature, máy phổ thông, máy tính bảng, BHĐT
#   6. Mỗi retailer + variant giữ 1 dòng: ngày thu thập mới nhất, rồi giá thấp nhất
#   7. Ghi dataset, bảng mapping ID, thống kê chất lượng, SHA-256
# Không ghi đè data/raw, không sửa data/interim.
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

from smartprice.offer import parse_ram_storage, url_key

# các chữ có nghĩa là "không có dữ liệu" (so sánh sau khi bỏ dấu)
PLACEHOLDERS = {"dang cap nhat", "khong ro", "n/a", "na", "none", "null", "-", "khong"}

# viết hoa tên hãng cho thống nhất giữa các nguồn
BRAND_CASE = {
    "oppo": "OPPO", "honor": "HONOR", "zte": "ZTE", "tcl": "TCL", "inoi": "INOI",
    "oscal": "OSCAL", "redmagic": "REDMAGIC", "hmd": "HMD",
    "redmi": "Xiaomi", "poco": "Xiaomi",  # Redmi/POCO là dòng máy của Xiaomi
}

# khoảng hợp lý cho smartphone. Ngoài khoảng = lỗi đọc thông số (vd PWM 3840Hz, "Dài 166.89 mm",
# pin "3.1490") -> để trống (không tự sửa, không đoán). Số lượng ghi vào file quality.
PLAUSIBLE = {
    "ram_gb": (1, 24),
    "storage_gb": (8, 2048),
    "screen_size": (3.5, 8.5),
    "resolution_width": (240, 4000),
    "resolution_height": (240, 4000),
    "refresh_rate": (30, 240),
    "rear_camera_mp": (2, 250),
    "front_camera_mp": (2, 100),
    "battery_mah": (1000, 10000),
    "charging_watt": (5, 240),
}

TABLET_NAME = r"\b(?:i?pad|tab)\b"

# tên giao diện Android của các hãng -> os = Android
ANDROID_SKINS = (
    "android", "hyperos", "coloros", "magicos", "one ui", "myos", "hios", "flyme",
    "redmagic os", "nothing os", "emui", "funtouch", "realme ui", "dokeos", "doke os",
    "xos", "originos",
)


def slugify(text):
    # "Điện thoại Galaxy A56" -> "dien-thoai-galaxy-a56"
    text = str(text).replace("đ", "d").replace("Đ", "D")
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    text = re.sub(r"[^a-z0-9]+", "-", text.lower())
    return text.strip("-")


def norm_brand(value):
    if pd.isna(value):
        return pd.NA
    value = str(value).strip()
    wrapped = re.fullmatch(r"""\[\s*(['"])([^'"]+)\1\s*\]""", value)
    if wrapped:
        value = wrapped[2].strip()
    key = value.lower()
    if key in BRAND_CASE:
        return BRAND_CASE[key]
    if key.isalpha():
        return key.title()  # "SAMSUNG" -> "Samsung"
    return str(value).strip()


def norm_os(value):
    if pd.isna(value):
        return pd.NA
    v = str(value).lower()
    if "ios" in v and "hios" not in v:
        return "iOS"
    for skin in ANDROID_SKINS:
        if skin in v:
            return "Android"
    # S30+, Mocor (máy phổ thông, bị loại sau) hoặc giá trị sai cột (vd tên chip)
    return pd.NA


def norm_screen(value):
    if pd.isna(value):
        return pd.NA
    v = str(value).lower()
    if "amoled" in v:
        return "AMOLED"
    if "oled" in v or "retina xdr" in v or "promotion" in v or "dynamic island" in v:
        return "OLED"
    for word in ("lcd", "ips", "tft", "pls"):
        if word in v:
            return "LCD"
    # vd "HD+" là độ phân giải, không phải loại màn hình
    return pd.NA


def family_slug(src_family, brand):
    """Chuẩn hóa model_family_id của từng nguồn về cùng một kiểu.
    "dien-thoai-samsung-galaxy-a56-5g-8gb-256gb" -> "samsung-galaxy-a56"."""
    s = slugify(src_family)
    s = re.split(r"-(?:giam-den|giam-toi|gia-tu|tro-gia|san-mau|mong-chi)-", s)[0]
    s = re.sub(r"^dien-thoai-thong-minh-", "", s)
    s = re.sub(r"-(?:den|hong|den-vang-dong|molly-vang-trang)$", "", s)
    s = re.sub(r"(flip)5g$", r"\1", s)
    s = re.sub(r"^(dien-thoai-di-dong|dien-thoai)-", "", s)   # bỏ "điện thoại" ở đầu
    s = re.sub(r"(-(chinh-hang|vn|vn-a|bhdt))+$", "", s)       # bỏ "chính hãng", "VN/A" ở cuối
    s = re.sub(r"(-\d+(\.\d+)?(gb|tb))+$", "", s)             # bỏ đuôi -8gb-256gb, -1tb
    s = re.sub(r"-\d{1,2}-(32|64|128|256|512|1024)$", "", s)  # bỏ cặp RAM-ROM: -8-256 (giữ số model)
    s = re.sub(r"-(chinh-hang|vn|vn-a|bhdt)$", "", s)
    s = re.sub(r"-(5g|4g|lte)$", "", s)                         # bản 4G/5G cùng tên -> cùng family
    s = re.sub(r"(fold|flip)-(\d)", r"\1\2", s)                 # z-fold-8 == z-fold8
    b = slugify(brand)
    if b and not s.startswith(b + "-"):
        s = b + "-" + s                                         # thêm hãng ở đầu nếu thiếu
    s = re.sub(r"^([a-z]+)-\1-", r"\1-", s)
    s = re.sub(r"^zte-nubia-", "nubia-", s)
    s = re.sub(r"^honor-h(600s?)$", r"honor-\1", s)
    s = re.sub(r"^samsung-(s\d+)", r"samsung-galaxy-\1", s)
    s = re.sub(r"-(a076b-4|special-edition)$", "", s)
    return re.sub(r"(reno\d+)f$", r"\1-f", s)


def num_tag(x):
    # 8.0 -> "8"; 6.5 -> "6p5" (dùng trong ID, không có dấu chấm)
    x = float(x)
    if x.is_integer():
        return str(int(x))
    return str(x).replace(".", "p")


def load_interim(paths):
    frames = []
    for p in paths:
        df = pd.read_csv(p, dtype=str, encoding="utf-8-sig", keep_default_na=False, na_values=[""])
        missing = sorted(set(COLUMNS) - set(df.columns))
        if missing:
            raise SystemExit(f"{p.name}: thiếu cột {missing}")
        df = df[COLUMNS].copy()
        df["source_file"] = p.name
        frames.append(df)
        print(f"  đọc {p.name}: {len(df)} dòng")
    return pd.concat(frames, ignore_index=True)


def is_placeholder(value):
    # "Đang cập nhật", "Không rõ", "N/A"... -> True
    if not isinstance(value, str):
        return False
    return slugify(value).replace("-", " ") in PLACEHOLDERS


def clean(df):
    df = df.copy()

    # bỏ khoảng trắng; ô rỗng hoặc chữ "đang cập nhật" -> trống
    for c in df.columns:
        df[c] = df[c].str.strip()
        empty = df[c].map(is_placeholder) | (df[c] == "")
        df.loc[empty, c] = pd.NA

    df["brand"] = df["brand"].map(norm_brand)
    df["os"] = df["os"].map(norm_os)
    df["screen_type"] = df["screen_type"].map(norm_screen)
    df["retailer"] = df["retailer"].map(lambda v: slugify(v) if pd.notna(v) else v)

    df["retailer"] = df["retailer"].replace({
        "viettelstore": "viettel-store", "thegioididong": "the-gioi-di-dong",
        "nguyenkim": "nguyen-kim", "fptshop": "fpt-shop", "didongviet": "di-dong-viet",
    })
    # cột số: chữ -> số, số <= 0 -> trống
    for c in NUMERIC + [TARGET]:
        n = pd.to_numeric(df[c], errors="coerce")
        df[c] = n.where(n > 0)
    # Some crawlers read RAM twice for "12GB/256GB". Only repair explicit title evidence.
    for idx in df.index[df["storage_gb"].eq(df["ram_gb"]) & df["storage_gb"].le(24)]:
        _, storage = parse_ram_storage(str(df.at[idx, "model_name"]))
        if storage:
            df.at[idx, "storage_gb"] = int(storage)
    # cột 0/1: giá trị khác 0 và 1 -> trống
    for c in BINARY:
        n = pd.to_numeric(df[c], errors="coerce")
        df[c] = n.where(n.isin([0, 1]))

    df["collected_at"] = pd.to_datetime(df["collected_at"], errors="coerce").dt.strftime("%Y-%m-%d")
    return df


def plausibility(df):
    """Giá trị ngoài khoảng hợp lý -> trống. Trả về (df, bảng log từng ô bị xóa)."""
    df = df.copy()
    logs = []
    for c, (lo, hi) in PLAUSIBLE.items():
        bad = df[c].notna() & ((df[c] < lo) | (df[c] > hi))
        # máy phổ thông (bị loại ở bước sau) giữ nguyên để luật feature_phone còn nhận ra
        if c in ("storage_gb", "screen_size", "ram_gb"):
            phone_basic = (df["storage_gb"] < 8) | (df["screen_size"] < 4)
            bad = bad & ~phone_basic
        # màn 8.5-14 inch là máy tính bảng, để luật tablet xử lý
        if c == "screen_size":
            tablet_size = (df[c] > hi) & (df[c] <= 14)
            bad = bad & ~tablet_size

        for i in df.index[bad]:
            logs.append({
                "retailer": df.at[i, "retailer"],
                "model_name": df.at[i, "model_name"],
                "column": c,
                "value": df.at[i, c],
                "range": f"{lo}-{hi}",
            })
        df.loc[bad, c] = pd.NA
    log_df = pd.DataFrame(logs, columns=["retailer", "model_name", "column", "value", "range"])
    return df, log_df


def assign_ids(df):
    df = df.copy()

    # giữ lại ID gốc của từng nguồn để đối chiếu trong file mapping
    df["src_offer_id"] = df["offer_id"]
    df["src_family_id"] = df["model_family_id"]
    df["src_variant_id"] = df["variant_id"]

    # 1) family: chuẩn hóa từ family của nguồn (thiếu thì dùng tên máy)
    families = []
    for src_family, name, brand in zip(df["src_family_id"], df["model_name"], df["brand"]):
        if brand == "Samsung" and re.search(r"(?i)\bS26\s*\+(?!\d)", str(name)):
            families.append("samsung-galaxy-s26-plus")
        elif pd.notna(src_family):
            families.append(family_slug(src_family, brand))
        else:
            families.append(family_slug(name, brand))
    df["model_family_id"] = families
    # Only map ZTE to the sub-brand when the family explicitly identifies Nubia.
    nubia = df["model_family_id"].str.startswith("nubia-") & df["brand"].eq("ZTE")
    df.loc[nubia, "brand"] = "Nubia"

    # 2) RAM dùng cho ID: RAM thật; nguồn nào thiếu RAM (vd iPhone) thì lấy RAM của cùng
    #    family + ROM ở nguồn khác, nhưng chỉ khi các nguồn đó cùng ghi MỘT giá trị RAM
    known = df.dropna(subset=["ram_gb", "storage_gb"]).groupby(["model_family_id", "storage_gb"])["ram_gb"]
    unique_ram = known.agg(lambda s: s.iloc[0] if s.nunique() == 1 else pd.NA)
    ram_for_id = []
    for ram, family, storage in zip(df["ram_gb"], df["model_family_id"], df["storage_gb"]):
        if pd.notna(ram):
            ram_for_id.append(ram)
        else:
            ram_for_id.append(unique_ram.get((family, storage), pd.NA))
    df["ram_for_id"] = df["ram_gb"].fillna(pd.Series(ram_for_id, index=df.index))

    # 3) variant = family + RAM + ROM (thiếu ROM thì không có variant, dòng bị loại sau)
    variants = []
    for family, ram, storage in zip(df["model_family_id"], df["ram_for_id"], df["storage_gb"]):
        if pd.isna(storage):
            variants.append(pd.NA)
        elif pd.notna(ram):
            variants.append(f"{family}-{num_tag(ram)}gb-{num_tag(storage)}gb")
        else:
            variants.append(f"{family}-{num_tag(storage)}gb")
    df["variant_id"] = variants

    # 4) 4G và 5G cùng tên: chỉ tách variant khi dữ liệu CÓ CẢ bản 4G rõ ràng và bản 5G rõ ràng
    #    (tên có 4g/lte hoặc has_5g=0 / tên có 5g hoặc has_5g=1). Bản 5G thêm hậu tố "-5g".
    text = (df["model_name"].fillna("") + " " + df["src_family_id"].fillna("")).map(slugify)
    name_5g = text.str.contains(r"(?:^|-)5g(?:-|$)")
    name_4g = text.str.contains(r"(?:^|-)(?:4g|lte)(?:-|$)") & ~name_5g
    is_5g = name_5g | (~name_4g & (df["has_5g"] == 1))   # tên sản phẩm ưu tiên hơn cột has_5g
    is_4g = name_4g | (~name_5g & (df["has_5g"] == 0))

    seen_5g = set()
    seen_4g = set()
    for variant, g5, g4 in zip(df["variant_id"], is_5g, is_4g):
        if pd.isna(variant):
            continue
        if g5:
            seen_5g.add(variant)
        if g4:
            seen_4g.add(variant)
    split_variants = seen_5g & seen_4g
    df.loc[df["variant_id"].isin(split_variants) & is_5g, "variant_id"] += "-5g"

    df["offer_id"] = df["retailer"] + "__" + df["variant_id"]
    return df


def filter_and_dedup(df):
    df = df.copy()
    df["status"] = "kept"

    # luật sau ghi đè luật trước (một dòng chỉ mang một lý do)
    df.loc[df["storage_gb"].isna(), "status"] = "rejected:missing_storage"
    df.loc[df[TARGET].isna(), "status"] = "rejected:invalid_price"
    df.loc[df["collected_at"].isna() | df["source_url"].isna(), "status"] = "rejected:missing_metadata"
    df.loc[df[FEATURES].notna().sum(axis=1) < 5, "status"] = "rejected:lt5_features"

    # máy phổ thông (không phải smartphone): bộ nhớ < 8GB hoặc màn hình < 4 inch
    feature_phone = (df["storage_gb"] < 8) | (df["screen_size"] < 4)
    df.loc[feature_phone, "status"] = "rejected:feature_phone"

    # máy tính bảng: tên có Pad/Tab/iPad, hoặc màn hình > 8.5" mà không phải máy gập
    tablet_name = df["model_name"].fillna("").str.contains(TABLET_NAME, case=False)
    big_screen = (df["screen_size"] > PLAUSIBLE["screen_size"][1]) & (df["is_foldable"] != 1)
    df.loc[tablet_name | big_screen, "status"] = "rejected:tablet"

    # BHĐT = máy đã kích hoạt bảo hành điện tử, không phải giá máy mới
    bhdt = df["model_name"].fillna("").map(slugify).str.contains(r"(?:^|-)bhdt(?:-|$)")
    df.loc[bhdt, "status"] = "rejected:activated_bhdt"

    # Source review: exclude restricted sources and the flagged Viettel quote.
    restricted = df["retailer"].isin(["mobilecity", "mobile-city"]) | df["source_url"].str.contains(
        r"(?i)://(?:www\.)?mobilecity\.vn/", na=False)
    df.loc[restricted, "status"] = "rejected:source_review"
    suspect = df["source_url"].str.contains("iphone-15-256gb-pid317054", regex=False, na=False)
    df.loc[suspect & df[TARGET].eq(4490000), "status"] = "rejected:flagged_quote"

    # trùng retailer + variant: sắp ngày mới nhất trước, rồi giá thấp nhất -> giữ dòng đầu
    kept = df[df["status"] == "kept"]
    kept = kept.sort_values(["collected_at", TARGET], ascending=[False, True], kind="stable")
    duplicate_url = kept["source_url"].map(url_key).duplicated()
    df.loc[kept.index[duplicate_url], "status"] = "duplicate:source_url"
    kept = kept.loc[~duplicate_url]
    dup_index = kept[kept.duplicated(["retailer", "variant_id"])].index
    df.loc[dup_index, "status"] = "duplicate:same_retailer_variant"
    return df


def quality_summary(out, mapping):
    rows = []
    rows.append(("rows", "all", len(out)))
    rows.append(("families", "all", out["model_family_id"].nunique()))
    rows.append(("variants", "all", out["variant_id"].nunique()))

    for retailer, n in out["retailer"].value_counts().items():
        rows.append(("rows", retailer, n))
    for retailer, n in out.groupby("retailer")["model_family_id"].nunique().items():
        rows.append(("families", retailer, n))
    for status, n in mapping["status"].value_counts().items():
        rows.append(("status", status, n))

    # mỗi variant được bán ở bao nhiêu nhà bán lẻ
    n_retailers = out.groupby("variant_id")["retailer"].nunique()
    for k, v in n_retailers.value_counts().sort_index().items():
        rows.append(("variants_in_n_retailers", str(k), v))

    for c in COLUMNS:
        rows.append(("missing_pct", c, round(out[c].isna().mean() * 100, 1)))
    return pd.DataFrame(rows, columns=["metric", "key", "value"])


def to_text(value):
    # số -> chữ gọn cho file CSV: 8.0 -> "8", 6.5 -> "6.5"
    if pd.isna(value):
        return value
    return num_tag(value).replace("p", ".")


def main():
    ap = argparse.ArgumentParser(description="Hợp nhất data/interim thành dataset chuẩn")
    ap.add_argument("--interim", type=Path, default=ROOT / "data/interim")
    ap.add_argument("--out", type=Path, default=ROOT / "data/processed/pilot.csv")
    args = ap.parse_args()
    args.out = args.out.resolve()  # cho phép truyền đường dẫn tương đối

    outputs = [args.out, Path(f"{args.out}.sha256")]
    outputs.extend(args.out.with_name(args.out.stem + suffix + ".csv")
                   for suffix in ("_quality", "_implausible", "_id_mapping"))
    for path in outputs:
        if path.exists():
            ap.error(f"Output exists: {path}. Choose a new --out path.")
    if args.out.parent == args.interim.resolve():
        ap.error("Keep processed files outside the interim directory.")
    paths = []
    for p in sorted(args.interim.glob("*.csv")):
        if not p.stem.endswith("_sample"):
            paths.append(p)
    if len(paths) == 0:
        raise SystemExit(f"Không có file interim trong {args.interim}")

    print(f"Hợp nhất {len(paths)} file:")
    df = load_interim(paths)
    df = clean(df)
    df, implausible = plausibility(df)
    df = assign_ids(df)
    df = filter_and_dedup(df)

    # bảng kết quả: chỉ dòng "kept", sắp theo retailer + variant
    out = df[df["status"] == "kept"][COLUMNS]
    out = out.sort_values(["retailer", "variant_id"]).reset_index(drop=True)
    for c in NUMERIC + BINARY + [TARGET]:
        out[c] = out[c].map(to_text)
    out["release_year"] = out["release_year"].map(lambda v: str(int(float(v))) if pd.notna(v) else v)

    # bảng mapping: ID gốc của nguồn -> ID chuẩn, kèm trạng thái giữ/loại của từng dòng
    mapping = df[["source_file", "retailer", "src_offer_id", "src_family_id", "src_variant_id", "model_name",
                  "model_family_id", "variant_id", "offer_id", "ram_gb", "ram_for_id", "storage_gb",
                  TARGET, "collected_at", "status"]]

    args.out.parent.mkdir(parents=True, exist_ok=True)
    stem = args.out.with_suffix("")
    out.to_csv(args.out, index=False, lineterminator="\n", encoding="utf-8")
    mapping.to_csv(f"{stem}_id_mapping.csv", index=False, lineterminator="\n", encoding="utf-8-sig")

    # thống kê chất lượng (+ số ô bị xóa vì ngoài khoảng hợp lý, chỉ tính dòng được giữ)
    summary = quality_summary(out, mapping)
    kept_names = set(out["model_name"])
    implausible = implausible[implausible["model_name"].isin(kept_names)]
    if len(implausible) > 0:
        extra = []
        for col, n in implausible["column"].value_counts().items():
            extra.append(("implausible_set_na", col, n))
        summary = pd.concat([summary, pd.DataFrame(extra, columns=summary.columns)])
    implausible.to_csv(f"{stem}_implausible.csv", index=False, lineterminator="\n", encoding="utf-8-sig")
    summary.to_csv(f"{stem}_quality.csv", index=False, lineterminator="\n", encoding="utf-8-sig")

    # checksum để cả nhóm dùng đúng một bản dữ liệu
    sha = hashlib.sha256(args.out.read_bytes()).hexdigest()
    Path(f"{args.out}.sha256").write_text(f"{sha}  {args.out.name}\n", encoding="utf-8")

    print("\nTrạng thái dòng:", mapping["status"].value_counts().to_dict())
    print("Ô ngoài khoảng hợp lý -> để trống:", implausible["column"].value_counts().to_dict(),
          f"(chi tiết: {Path(f'{stem}_implausible.csv').name})")
    print(f"Kết quả: {len(out)} dòng | {out['model_family_id'].nunique()} family | "
          f"{out['variant_id'].nunique()} variant | theo nguồn: {out['retailer'].value_counts().to_dict()}")
    print(f"Ghi: {args.out.name}, {Path(f'{stem}_id_mapping.csv').name}, {Path(f'{stem}_quality.csv').name}")
    print(f"SHA-256: {sha}")
    print(f"Kiểm tra tiếp: uv run python -m smartprice.validate {args.out.as_posix()} --pilot")


if __name__ == "__main__":
    main()
