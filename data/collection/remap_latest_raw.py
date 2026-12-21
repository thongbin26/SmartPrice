"""Offline re-mapper: tái xử lý raw_records.jsonl của lần chạy mới nhất thành data/interim/fptshop.csv (0 HTTP request)."""
from __future__ import annotations

import csv
import argparse
import html as html_lib
import json
import csv
import re
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from smartprice.config import COLUMNS, FEATURES  # noqa: E402
from smartprice.validate import load_dataset, validate_frame  # noqa: E402
from data.collection.crawl_fptshop import _atomic_write_csv, _clean_interim_row, map_spec_items  # noqa: E402

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

RAW_ROOT = ROOT / "data" / "raw" / "fptshop"
INTERIM_PATH = ROOT / "data" / "interim" / "fptshop.csv"
SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
BRAND_NORMALIZE = {"oppo": "OPPO"}

SKIP_DOM_KW = (
    "quay video", "quay phim", "thẻ nhớ", "kích thước &", "kích thước",
    "trọng lượng", "độ dày", "kháng nước", "kháng bụi", "bảo mật",
    "an toàn", "màu sắc", "tính năng", "phiên bản bộ nhớ", "tiêu chí",
    "hạng mục", "độ bền", "kính bảo vệ", "sim", "thông số", "loại ram",
    "loại pin", "chuẩn màn hình", "mật độ", "khẩu độ", "số camera",
    "bảo hành", "phụ kiện",
)


def clean_text(val) -> str:
    if val is None:
        return ""
    s = html_lib.unescape(str(val))
    s = re.sub(r"<[^>]+>", " ", s)
    s = unicodedata.normalize("NFC", s).strip()
    return re.sub(r"\s+", " ", s)


def to_slug(text: str) -> str:
    s = clean_text(text).lower().replace("đ", "d")
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


def normalize_family_slug(raw_url: str, upc_display: str) -> str:
    slug = raw_url.split("?", 1)[0].rstrip("/").rsplit("/", 1)[-1]
    slug = to_slug(slug)
    # Gộp hậu tố RAM/ROM dính trên URL (vd: honor-600-12gb -> honor-600)
    slug = re.sub(r"-(?:\d+gb|\d+tb)(?:-\d+(?:gb|tb))?$", "", slug)
    # Đồng nhất hậu tố -5g khi tên dòng máy ghi rõ 5G (vd: samsung-galaxy-a06 -> samsung-galaxy-a06-5g)
    if re.search(r"\b5G\b", upc_display, re.IGNORECASE) and not slug.endswith("-5g"):
        slug = f"{slug}-5g"
    return slug


def parse_vn_int(num_str: str) -> int:
    return int(re.sub(r"[.,\s]", "", num_str))


def parse_battery_mah(raw: str) -> str:
    m = re.search(r"(\d{1,2}[.,]\d{3}|\d{3,5})\s*mAh\b", clean_text(raw), re.IGNORECASE)
    if not m:
        return ""
    v = parse_vn_int(m.group(1))
    return str(v) if 500 <= v <= 25000 else ""


def parse_resolution(raw: str) -> tuple[str, str]:
    s = clean_text(raw).lower().replace("×", "x")
    m = re.search(r"(\d{1,2}[.,]\d{3}|\d{3,5})\s*x\s*(\d{1,2}[.,]\d{3}|\d{3,5})", s)
    if not m:
        return "", ""
    a, b = parse_vn_int(m.group(1)), parse_vn_int(m.group(2))
    if min(a, b) < 200 or max(a, b) > 10000:
        return "", ""
    return str(min(a, b)), str(max(a, b))


def parse_refresh_rate(raw: str) -> str:
    m = re.search(r"(\d{2,3})\s*Hz\b", clean_text(raw), re.IGNORECASE)
    if not m:
        return ""
    v = int(m.group(1))
    return str(v) if 30 <= v <= 240 else ""


def parse_screen_size(raw: str) -> str:
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*inch\b", clean_text(raw), re.IGNORECASE)
    if not m:
        return ""
    v = float(m.group(1).replace(",", "."))
    if not (3.0 <= v <= 12.0):
        return ""
    return str(int(v)) if v.is_integer() else str(round(v, 2))


def parse_screen_type(raw: str) -> str:
    m = re.search(
        r"(Super Retina XDR OLED|Dynamic LTPO AMOLED 2X|Dynamic AMOLED 2X|LTPO AMOLED|LTPO OLED|Super AMOLED|Fluid AMOLED|AMOLED|OLED|IPS LCD|PLS LCD|TFT LCD|LTPS LCD|LCD)",
        clean_text(raw),
        re.IGNORECASE,
    )
    return m.group(1) if m else ""


def parse_chipset(raw: str) -> str:
    s = clean_text(raw)
    if not s:
        return ""
    s = re.sub(r"\s*\([^)]*\)", "", s)
    s = re.split(
        r",\s*(?:tiến trình|cpu|gpu|neural|xung nhịp|tốc độ|lõi|nhân|\d+\s*(?:nm|lõi|nhân|ghz))",
        s,
        flags=re.IGNORECASE,
    )[0]
    return s.split(",")[0].strip(" ;,")


def parse_charging_watt(raw: str) -> str:
    wired = re.split(r";\s*(?:magsafe|qi2?|sạc không dây|không dây)", clean_text(raw), flags=re.IGNORECASE)[0]
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*W\b", wired, re.IGNORECASE)
    if not m:
        return ""
    v = float(m.group(1).replace(",", "."))
    if not (1 <= v <= 300):
        return ""
    return str(int(v)) if v.is_integer() else str(round(v, 2))


def parse_camera_mp(raw: str) -> str:
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*MP\b", clean_text(raw), re.IGNORECASE)
    if not m:
        return ""
    v = float(m.group(1).replace(",", "."))
    if not (1 <= v <= 300):
        return ""
    return str(int(v)) if v.is_integer() else str(round(v, 2))


def normalize_os(raw: str) -> str:
    s = clean_text(raw)
    if not s:
        return ""
    low = s.lower()
    # Dùng \b để không khớp nhầm 'ios' bên trong 'HiOS' (Tecno)
    if re.search(r"\b(?:ios|iphone)\b", low):
        return "iOS"
    if any(
        k in low
        for k in (
            "android", "hyperos", "one ui", "coloros", "originos",
            "miui", "hios", "magicos", "xos", "funtouch", "realme ui",
        )
    ):
        return "Android"
    if "harmony" in low:
        return "HarmonyOS"
    return s


def parse_has_5g(raw: str) -> str:
    low = clean_text(raw).lower()
    if re.search(r"không hỗ trợ 5g|chỉ hỗ trợ 4g", low):
        return "0"
    if re.search(r"\b5g\b", low):
        return "1"
    if re.search(r"\b(?:4g|3g|2g|lte)\b", low):
        return "0"
    return ""


def parse_has_ois(raw: str) -> str:
    low = clean_text(raw).lower()
    if re.search(r"không\s+(?:hỗ trợ|có)?\s*(?:ois|chống rung quang học)", low):
        return "0"
    if re.search(r"\bois\b|chống rung quang học", low):
        return "1"
    return ""


def extract_from_dom_compound(dom: dict[str, str], max_year: int) -> dict[str, str]:
    res: dict[str, str] = {}
    for raw_k, raw_v in dom.items():
        k = clean_text(raw_k).lower()
        v = clean_text(raw_v)
        if not k or not v or "đồng" in v.lower() or k == "độ sáng":
            continue
        if any(sk in k for sk in SKIP_DOM_KW) and "kích thước màn hình" not in k:
            continue

        if "màn hình" in k or "tấm nền" in k or "tần số quét" in k or k == "độ phân giải":
            if not res.get("screen_type") and ("màn hình" in k or "tấm nền" in k):
                if val := parse_screen_type(v):
                    res["screen_type"] = val
            if not res.get("screen_size") and "màn hình" in k:
                if val := parse_screen_size(v):
                    res["screen_size"] = val
            if not res.get("resolution_width") and ("màn hình" in k or "độ phân giải" in k) and "camera" not in k:
                rw, rh = parse_resolution(v)
                if rw:
                    res["resolution_width"], res["resolution_height"] = rw, rh
            if not res.get("refresh_rate"):
                if val := parse_refresh_rate(v):
                    res["refresh_rate"] = val

        if any(ck in k for ck in ("chip xử lý", "bộ xử lý", "vi xử lý", "chipset", "phiên bản cpu")) or k == "chip":
            if val := parse_chipset(v):
                res.setdefault("chipset", val)

        if "pin" in k and not res.get("battery_mah"):
            if val := parse_battery_mah(v):
                res["battery_mah"] = val
        if "sạc" in k and not res.get("charging_watt"):
            if val := parse_charging_watt(v):
                res["charging_watt"] = val

        if any(ck in k for ck in ("camera sau", "camera chính", "máy ảnh 1")):
            if not res.get("rear_camera_mp"):
                if val := parse_camera_mp(v):
                    res["rear_camera_mp"] = val
            if not res.get("has_ois"):
                if val := parse_has_ois(v):
                    res["has_ois"] = val
        if "camera trước" in k or "camera selfie" in k:
            if not res.get("front_camera_mp"):
                if val := parse_camera_mp(v):
                    res["front_camera_mp"] = val
        if "chống rung" in k or "ois" in k:
            if val := parse_has_ois(v):
                res["has_ois"] = val

        if "hệ điều hành" in k:
            if val := normalize_os(v):
                res.setdefault("os", val)
        if any(ck in k for ck in ("kết nối", "hỗ trợ mạng", "mạng di động")):
            if val := parse_has_5g(v):
                res["has_5g"] = val

        if "ra mắt" in k and not res.get("release_year"):
            ym = re.search(r"\b(19\d{2}|20\d{2})\b", v)
            if ym and 1990 <= int(ym.group(1)) <= max_year:
                res["release_year"] = ym.group(1)
    return res


def extract_record_specs(rec: dict, max_year: int) -> dict[str, str]:
    """Read the current grouped drawer schema; retain compatibility with older raw runs."""
    items = rec.get("spec_items") or []
    if items:
        mapped, _ = map_spec_items(items, max_year)
        return mapped
    return extract_from_dom_compound(rec.get("dom_specs_raw") or {}, max_year)


def is_feature_phone_record(rec: dict, specs: dict[str, str]) -> bool:
    identity = " ".join(
        clean_text(rec.get(key, ""))
        for key in ("product_type", "upc_display", "url")
    ).casefold()
    if any(token in identity for token in ("điện thoại phổ thông", "feature phone", "basic phone", "nokia-105", "sumo-t2")):
        return True
    try:
        return bool(specs.get("screen_size")) and float(specs["screen_size"]) < 3.0
    except ValueError:
        return False


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", help="Raw run directory to remap; defaults to latest run")
    args = parser.parse_args()
    if args.run_dir:
        run_dir = Path(args.run_dir)
        if not run_dir.is_absolute():
            run_dir = ROOT / run_dir
        if RAW_ROOT.resolve() not in run_dir.resolve().parents:
            raise SystemExit("--run-dir must be inside data/raw/fptshop/")
        if not (run_dir / "raw_records.jsonl").exists():
            raise SystemExit(f"No raw_records.jsonl in {run_dir}")
    else:
        runs = sorted([p for p in RAW_ROOT.iterdir() if p.is_dir() and (p / "raw_records.jsonl").exists()], key=lambda p: p.name)
        if not runs:
            raise SystemExit("Không tìm thấy raw_records.jsonl trong data/raw/fptshop/.")
        run_dir = runs[-1]
    raw_path = run_dir / "raw_records.jsonl"
    print(f"Re-mapping offline from: {raw_path}")

    # Gom spec cấp family (chia sẻ giữa honor-600 và honor-600-12gb)
    records = [json.loads(ln) for ln in raw_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    family_specs: dict[str, dict[str, str]] = {}
    for rec in records:
        upc = clean_text(rec.get("upc_display"))
        fam = normalize_family_slug(rec.get("url", ""), upc)
        max_year = int(rec.get("collected_at", "2026-12-18")[:4])
        extracted = extract_record_specs(rec, max_year)
        bucket = family_specs.setdefault(fam, {})
        for k, v in extracted.items():
            if v and not bucket.get(k):
                bucket[k] = v

    rows: list[dict[str, str]] = []
    skipped: list[str] = []
    for rec in records:
        ptype = clean_text(rec.get("product_type"))
        upc_display = clean_text(rec.get("upc_display"))
        fam = normalize_family_slug(rec.get("url", ""), upc_display)
        dom_f = family_specs.get(fam, {})
        if is_feature_phone_record(rec, dom_f):
            skipped.append(f"{rec.get('url')} (feature phone: {ptype})")
            continue

        brand_raw = clean_text(rec.get("brand"))
        brand = BRAND_NORMALIZE.get(brand_raw.lower(), brand_raw)
        canonical_url = clean_text(rec.get("url")).split("?", 1)[0]
        collected_at = clean_text(rec.get("collected_at"))
        hl = rec.get("highlight_specs") or {}
        ldp = rec.get("ld_additional_property") or {}
        record_specs = extract_record_specs(rec, int(collected_at[:4]) if collected_at else 2026)

        os_val = dom_f.get("os") or normalize_os(ptype)
        if brand.lower() != "apple" and os_val == "iOS":
            os_val = ""

        screen_size = dom_f.get("screen_size") or parse_screen_size(hl.get("ScreenSize") or ldp.get("Kích thước màn hình") or "")
        rear_cam = dom_f.get("rear_camera_mp") or parse_camera_mp(hl.get("Camera1Resolution") or ldp.get("Camera") or "")
        has_5g = dom_f.get("has_5g") or ("1" if re.search(r"\b5G\b", upc_display, re.IGNORECASE) else "")

        for vg in rec.get("variant_groups") or []:
            # Use a physical RAM value only when the same product page publishes it.
            # Variant-specific raw attributes take precedence over model-page specs.
            ram_gb = clean_text(vg.get("ram_gb")) or clean_text(record_specs.get("ram_gb"))
            storage_gb = clean_text(vg.get("storage_gb"))
            price = vg.get("price_vnd")
            if not price or int(price) <= 0:
                continue
            is_default = bool(vg.get("is_default"))
            sku = clean_text(vg.get("sku"))
            if ram_gb and storage_gb:
                variant_id = f"{fam}-{ram_gb}-{storage_gb}"
            elif storage_gb:
                variant_id = f"{fam}-{storage_gb}"
            elif sku:
                variant_id = f"{fam}-{to_slug(sku)}"
            else:
                variant_id = fam

            if not (SLUG_RE.match(fam) and SLUG_RE.match(variant_id)):
                continue

            row = {c: "" for c in COLUMNS}
            row.update({
                "offer_id": f"fptshop__{variant_id}",
                "model_family_id": fam,
                "variant_id": variant_id,
                "model_name": clean_text(vg.get("display_name")),
                "brand": brand,
                "chipset": dom_f.get("chipset", ""),
                "ram_gb": ram_gb,
                "storage_gb": storage_gb,
                "screen_size": screen_size,
                "screen_type": dom_f.get("screen_type", ""),
                "resolution_width": dom_f.get("resolution_width", ""),
                "resolution_height": dom_f.get("resolution_height", ""),
                "refresh_rate": dom_f.get("refresh_rate", ""),
                "rear_camera_mp": rear_cam,
                "front_camera_mp": dom_f.get("front_camera_mp", ""),
                "battery_mah": dom_f.get("battery_mah", ""),
                "charging_watt": dom_f.get("charging_watt", ""),
                "has_5g": has_5g,
                "has_ois": dom_f.get("has_ois", ""),
                "is_foldable": "",
                "os": os_val,
                "release_year": dom_f.get("release_year", ""),
                "retailer": "FPT Shop",
                "collected_at": collected_at,
                "source_url": canonical_url if is_default else f"{canonical_url}?sku={sku}",
                "sale_price_vnd": str(int(price)),
            })

            for feature in FEATURES:
                value = row[feature].casefold()
                if value in {"n/a", "na", "nan", "null", "none", "-", "unknown", "đang cập nhật", "chưa cập nhật", "-1"}:
                    row[feature] = ""
            if row["screen_type"].casefold() in {"fhd+", "hd+", "qhd+", "2k+", "wqhd+", "qqvga", "4k"}:
                row["screen_type"] = ""

            n_feat = sum(1 for f in FEATURES if row[f] != "")
            if n_feat < 5:
                skipped.append(f"{row['offer_id']} (<5 features: {n_feat})")
                continue
            rows.append(row)

    prior_rows: list[dict[str, str]] = []
    if INTERIM_PATH.exists():
        with INTERIM_PATH.open("r", encoding="utf-8-sig", newline="") as stream:
            prior_rows = list(csv.DictReader(stream))
    cleaned = [candidate for row in prior_rows + rows if (candidate := _clean_interim_row(row))]
    from data.collection.crawl_fptshop import deduplicate_rows  # noqa: E402
    ordered = deduplicate_rows(cleaned)
    if not ordered:
        raise SystemExit("Không còn dòng hợp lệ sau remap; CSV cũ được giữ nguyên.")
    _atomic_write_csv(INTERIM_PATH, ordered)

    print(f"Skipped ({len(skipped)}):")
    for s in skipped:
        print("  -", s)
    df = load_dataset(INTERIM_PATH)
    errs = validate_frame(df, min_rows=1, demo=False)
    print(f"\nSaved {len(df)} rows | {df['model_family_id'].nunique()} families -> {INTERIM_PATH}")
    print("validate_frame(--pilot):", "PASS" if not errs else errs)
    print("\nMissing rates (%):")
    print((df[FEATURES].isna().mean() * 100).round(1).sort_values(ascending=False).to_string())


if __name__ == "__main__":
    main()
