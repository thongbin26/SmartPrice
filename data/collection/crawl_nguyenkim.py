from __future__ import annotations
import argparse
import csv
import glob
import json
import re
import time
import unicodedata
from datetime import datetime
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import requests
from bs4 import BeautifulSoup

from smartprice.config import COLUMNS, FEATURES

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept-Language": "vi-VN,vi;q=0.9",
}
VALID_STORAGE = {32, 64, 128, 256, 512, 1024, 2048}
BRAND_MAP = {
    "iphone": "Apple", "apple": "Apple", "samsung": "Samsung", "xiaomi": "Xiaomi",
    "redmi": "Xiaomi", "poco": "Xiaomi", "oppo": "OPPO", "vivo": "Vivo",
    "realme": "realme", "honor": "HONOR", "tecno": "TECNO", "motorola": "Motorola",
    "nubia": "Nubia", "zte": "ZTE", "infinix": "Infinix", "tcl": "TCL",
}
COLOR_WORDS_RE = re.compile(
    r"(?i)\s+(?:đen|trắng|xanh(?:\s+(?:dương|lá|ngọc|đen|nhạt|đậm|băng|rừng|biển))?|"
    r"vàng(?:\s+(?:đồng|trắng|nhạt|sa mạc))?|hồng|tím(?:\s+nhạt)?|bạc|xám|đỏ(?:\s+burgundy)?|"
    r"cam(?:\s+vũ trụ)?|nâu|kem|titan(?:\s+(?:đen|trắng|tự nhiên|sa mạc|xanh))?|"
    r"black|white|blue|silver|gold|green|pink|purple|gray|grey|red|orange|lavender|"
    r"cosmic\s+orange|deep\s+blue|mist\s+blue|sage|dark\s+blue|băng\s+thanh)\b.*$"
)


def to_slug(text: str) -> str:
    if not text:
        return ""
    text = unicodedata.normalize("NFD", str(text))
    text = "".join(c for c in text if unicodedata.category(c) != "Mn")
    text = text.lower().replace("đ", "d")
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")


def extract_pos_number(text: str, *, is_float: bool = False):
    if not text:
        return ""
    m = re.search(r"\d+(?:[.,]\d+)?", str(text))
    if not m:
        return ""
    val = float(m.group().replace(",", "."))
    if val <= 0:
        return ""
    return round(val, 2) if is_float else int(val)


def parse_storage(text: str):
    if not text:
        return ""
    num = extract_pos_number(text, is_float=True)
    if num == "":
        return ""
    if "tb" in str(text).lower():
        val = int(round(num * 1024))
    else:
        val = int(round(num))
    return val if val in VALID_STORAGE else ""


def parse_resolution(text: str):
    if not text:
        return "", ""
    m = re.search(r"(\d{3,4})\s*[xX×]\s*(\d{3,4})", str(text))
    if m:
        w, h = int(m.group(1)), int(m.group(2))
        if w >= 400 and h >= 400:
            return min(w, h), max(w, h)
    return "", ""


def parse_screen_type(text: str) -> str:
    if not text:
        return ""
    low = str(text).lower()
    for st in [
        "Dynamic AMOLED 2X", "Super AMOLED", "LTPO AMOLED",
        "AMOLED", "OLED", "IPS LCD", "PLS LCD", "TFT LCD", "LCD",
    ]:
        if st.lower() in low:
            return st
    return ""


def parse_os(text: str, brand: str = "") -> str:
    if not text:
        return "iOS" if brand == "Apple" else ""
    low = str(text).lower()
    if "ios" in low:
        return "iOS"
    if any(k in low for k in ("android", "xiaomi", "hyperos", "miui", "originos", "coloros", "magicos")):
        return "Android"
    return str(text).split()[0]


def get_spec(specs: dict[str, str], keys: list[str]) -> str:
    for k in keys:
        if k in specs and specs[k]:
            return specs[k]
    for sk, sv in specs.items():
        if any(k in sk for k in keys) and sv:
            return sv
    return ""


def parse_product_page(url: str, delay: float, collected_at: str):
    resp = None
    for attempt in range(1, 4):
        time.sleep(delay * attempt)
        try:
            resp = requests.get(url, headers=HEADERS, timeout=25)
            if resp.status_code == 200:
                break
            if resp.status_code in (429, 503):
                continue
            return None, None, f"http_{resp.status_code}"
        except requests.RequestException:
            if attempt == 3:
                return None, None, "network_error"

    if resp is None or resp.status_code != 200:
        return None, None, "http_error"

    soup = BeautifulSoup(resp.text, "html.parser")
    h1 = soup.find("h1")
    if not h1:
        return None, None, "no_title"
    raw_title = h1.get_text(" ", strip=True)
    if re.search(r"(?i)\b(?:nokia\s+(?:105|110|220|3210)|hmd\s+105|masstel|itel\s+it)\b", raw_title):
        return None, None, "feature_phone"

    # Parse JSON-LD Product
    ld_product = {}
    for s in soup.find_all("script", type="application/ld+json"):
        try:
            obj = json.loads(s.text)
            if isinstance(obj, dict) and obj.get("@type") == "Product":
                ld_product = obj
                break
        except Exception:
            pass

    offers = ld_product.get("offers") or {}
    if isinstance(offers, list) and offers:
        offers = offers[0]
    avail = str(offers.get("availability", ""))
    if "OutOfStock" in avail or "Discontinued" in avail:
        return None, None, "out_of_stock"

    sale_price_vnd = ""
    raw_price = offers.get("price")
    if raw_price is not None:
        digits = re.sub(r"[^\d]", "", str(raw_price))
        if digits and int(digits) >= 500000:
            sale_price_vnd = int(digits)
    if not sale_price_vnd:
        return None, None, "no_price"

    # Parse spec list (<span class="label"> / <span class="value">)
    specs: dict[str, str] = {}
    for li in soup.select("li"):
        lbl = li.select_one(".label")
        val = li.select_one(".value")
        if lbl and val:
            k = lbl.get_text(" ", strip=True).rstrip(":").lower()
            v = val.get_text(" ", strip=True)
            if k and v:
                specs[k] = v

    # Clean model_name (remove prefix "Điện thoại (di động)", SKU in parentheses, and color suffix)
    model_name = re.sub(r"(?i)^điện\s+thoại(?:\s+di\s+động)?\s+", "", raw_title).strip()
    model_name = re.sub(r"\s*\([^)]*\)\s*$", "", model_name).strip()
    color_spec = specs.get("màu sắc", "").strip()
    if color_spec:
        model_name = re.sub(rf"(?i)\s+{re.escape(color_spec)}\b.*$", "", model_name).strip()
    model_name = COLOR_WORDS_RE.sub("", model_name).strip(" ,-/|")

    # Brand
    brand = ""
    ld_brand = ld_product.get("brand")
    if isinstance(ld_brand, dict):
        brand = str(ld_brand.get("name", "")).strip()
    elif isinstance(ld_brand, str):
        brand = ld_brand.strip()
    if not brand:
        brand = specs.get("thương hiệu", "").strip()
    if not brand and model_name:
        brand = model_name.split()[0]
    brand = BRAND_MAP.get(brand.lower(), brand)
    if "iphone" in model_name.lower():
        brand = "Apple"

    chipset = re.sub(r"\s+", " ", get_spec(specs, ["chip xử lý (cpu)", "chip xử lý", "vi xử lý", "chipset", "cpu"])).strip()

    ram_gb = extract_pos_number(get_spec(specs, ["ram"]))
    if ram_gb == "":
        m_ram = re.search(r"\b(\d+)\s*GB\s*/\s*\d+\s*(?:GB|TB)\b", model_name, re.I)
        if m_ram and int(m_ram.group(1)) > 0:
            ram_gb = int(m_ram.group(1))

    storage_gb = parse_storage(get_spec(specs, ["dung lượng lưu trữ", "bộ nhớ trong", "rom"]))
    if storage_gb == "":
        m_rom = re.search(r"\b\d+\s*GB\s*/\s*(\d+\s*(?:GB|TB))\b", model_name, re.I)
        if not m_rom:
            m_rom = re.search(r"\b(32|64|128|256|512)\s*GB\b|\b(1|2)\s*TB\b", model_name, re.I)
        if m_rom:
            storage_gb = parse_storage(m_rom.group(0))

    screen_type = parse_screen_type(get_spec(specs, ["công nghệ màn hình", "loại màn hình"]))
    res_w, res_h = parse_resolution(get_spec(specs, ["độ phân giải", "độ phân giải màn hình"]))
    man_hinh_rong = get_spec(specs, ["màn hình rộng", "kích thước màn hình"])
    screen_size = extract_pos_number(man_hinh_rong, is_float=True)
    if screen_size != "" and not (4.5 <= float(screen_size) <= 10.5):
        screen_size = ""
    hz_match = re.search(r"(\d{2,3})\s*Hz", man_hinh_rong + " " + get_spec(specs, ["tần số quét"]), re.I)
    refresh_rate = int(hz_match.group(1)) if hz_match and int(hz_match.group(1)) > 0 else ""

    cam_sau = get_spec(specs, ["camera sau", "độ phân giải camera sau"])
    cam_truoc = get_spec(specs, ["camera trước", "độ phân giải camera trước"])
    m_rcam = re.search(r"(\d{1,3})\s*MP", cam_sau, re.I)
    m_fcam = re.search(r"(\d{1,3})\s*MP", cam_truoc, re.I)
    rear_camera_mp = int(m_rcam.group(1)) if (m_rcam and int(m_rcam.group(1)) >= 5) else ""
    front_camera_mp = int(m_fcam.group(1)) if (m_fcam and int(m_fcam.group(1)) >= 4) else ""
    cam_feat = get_spec(specs, ["tính năng camera", "tính năng camera sau"]) + " " + cam_sau
    has_ois = (
        1 if ("chống rung quang học" in cam_feat.lower() or "ois" in cam_feat.lower())
        else (0 if cam_sau else "")
    )

    pin_sac = get_spec(specs, ["pin & sạc", "pin, sạc", "dung lượng pin", "pin"])
    m_pin = re.search(r"(\d{4,5})\s*mAh", pin_sac, re.I)
    battery_mah = int(m_pin.group(1)) if m_pin else extract_pos_number(get_spec(specs, ["dung lượng pin"]))
    sac_str = get_spec(specs, ["hỗ trợ sạc tối đa", "công nghệ sạc", "sạc"]) + " " + pin_sac
    m_sac = re.search(r"(\d{1,3})\s*W\b", sac_str, re.I)
    charging_watt = int(m_sac.group(1)) if m_sac and 5 <= int(m_sac.group(1)) <= 300 else ""

    mang = get_spec(specs, ["mạng di động", "kết nối", "sim & nghe gọi"])
    text_5g = f"{model_name} {chipset} {mang}".lower()
    if "4g" in model_name.lower() and "5g" not in model_name.lower():
        has_5g = 0
    elif "5g" in text_5g:
        has_5g = 1
    elif any(k in text_5g for k in ["4g", "lte"]):
        has_5g = 0
    else:
        has_5g = ""

    is_foldable = 1 if any(w in model_name.lower() for w in ["fold", "flip", "gập", "find n", "iphone duo"]) else 0
    os_name = parse_os(get_spec(specs, ["hệ điều hành"]), brand)

    yr_str = get_spec(specs, ["thời điểm ra mắt", "năm ra mắt"])
    yr_match = re.search(r"(20\d{2})", yr_str)
    cur_year = int(collected_at[:4])
    yr_val = int(yr_match.group(1)) if yr_match else None
    release_year = yr_val if (yr_val and 2020 <= yr_val <= cur_year) else ""

    # Canonical slugs
    base = re.sub(r"\b\d+\s*(?:GB|TB)(?:\s*/\s*\d+\s*(?:GB|TB))?\b", "", model_name, flags=re.I).strip()
    family_slug = to_slug(f"{brand}-{base}" if not base.lower().startswith(brand.lower()) else base)
    if not family_slug:
        return None, None, "bad_slug"
    if ram_gb != "" and storage_gb != "":
        variant_slug = f"{family_slug}-{ram_gb}-{storage_gb}"
    elif storage_gb != "":
        variant_slug = f"{family_slug}-{storage_gb}"
    else:
        variant_slug = family_slug
    offer_id = f"nguyenkim__{variant_slug}"

    interim_row = {
        "offer_id": offer_id,
        "model_family_id": family_slug,
        "variant_id": variant_slug,
        "model_name": model_name,
        "brand": brand,
        "chipset": chipset,
        "ram_gb": ram_gb,
        "storage_gb": storage_gb,
        "screen_size": screen_size,
        "screen_type": screen_type,
        "resolution_width": res_w,
        "resolution_height": res_h,
        "refresh_rate": refresh_rate,
        "rear_camera_mp": rear_camera_mp,
        "front_camera_mp": front_camera_mp,
        "battery_mah": battery_mah,
        "charging_watt": charging_watt,
        "has_5g": has_5g,
        "has_ois": has_ois,
        "is_foldable": is_foldable,
        "os": os_name,
        "release_year": release_year,
        "retailer": "Nguyen Kim",
        "collected_at": collected_at,
        "source_url": url,
        "sale_price_vnd": sale_price_vnd,
    }
    if sum(1 for col in FEATURES if interim_row[col] != "") < 5:
        return None, None, "too_few_features"

    raw_row = {
        "url": url,
        "model_name": raw_title,
        "sale_price_vnd": sale_price_vnd,
        "raw_specs_json": json.dumps(specs, ensure_ascii=False),
    }
    return interim_row, raw_row, "ok"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=None)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--delay", type=float, default=1.0)
    args = parser.parse_args()

    if args.input is None:
        files = sorted(glob.glob("data/raw/nguyenkim/nguyenkim_urls_*.csv"))
        if not files:
            raise SystemExit("Run survey_nguyenkim.py first.")
        input_path = Path(files[-1])
    else:
        input_path = args.input

    today = datetime.now().strftime("%Y-%m-%d")
    raw_dir = Path("data/raw/nguyenkim")
    interim_dir = Path("data/interim")
    raw_dir.mkdir(parents=True, exist_ok=True)
    interim_dir.mkdir(parents=True, exist_ok=True)

    with input_path.open("r", encoding="utf-8-sig") as f:
        rows_in = list(csv.DictReader(f))
    if args.limit > 0:
        rows_in = rows_in[: args.limit]

    print(f"Crawling {len(rows_in)} Nguyen Kim URLs (delay={args.delay}s)...")
    interim_rows, raw_rows, failed_rows = [], [], []
    seen_offers: set[str] = set()
    stats = {"total": len(rows_in), "ok": 0, "dup_color_or_id": 0, "skipped": 0, "error": 0}

    for idx, r in enumerate(rows_in, start=1):
        url = r["url"]
        interim_row, raw_row, status = parse_product_page(url, delay=args.delay, collected_at=today)
        if status == "ok" and interim_row is not None:
            if interim_row["offer_id"] in seen_offers:
                stats["dup_color_or_id"] += 1
            else:
                seen_offers.add(interim_row["offer_id"])
                interim_rows.append(interim_row)
                raw_rows.append(raw_row)
                stats["ok"] += 1
                print(f"[{idx}/{len(rows_in)}] OK: {interim_row['model_name']} | {interim_row['sale_price_vnd']:,} VND")
        elif status == "network_error" or status.startswith("http_"):
            stats["error"] += 1
            failed_rows.append({**r, "reason": status})
            print(f"[{idx}/{len(rows_in)}] ERR ({status}): {url}")
        else:
            stats["skipped"] += 1

    raw_out = raw_dir / f"nguyenkim_raw_{today}.csv"
    with raw_out.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["url", "model_name", "sale_price_vnd", "raw_specs_json"])
        w.writeheader()
        w.writerows(raw_rows)

    interim_out = interim_dir / "nguyenkim.csv"
    with interim_out.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(interim_rows)

    if failed_rows:
        with (raw_dir / f"failed_urls_nguyenkim_{today}.csv").open("w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=list(failed_rows[0].keys()))
            w.writeheader()
            w.writerows(failed_rows)

    print(f"Done Nguyen Kim: {stats} -> {interim_out}")


if __name__ == "__main__":
    main()
