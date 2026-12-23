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

BRAND_MAP = {
    "iphone": "Apple", "iphone (apple)": "Apple", "apple": "Apple",
    "samsung": "Samsung", "xiaomi": "Xiaomi", "redmi": "Xiaomi", "poco": "Xiaomi",
    "oppo": "OPPO", "vivo": "Vivo", "realme": "realme", "honor": "HONOR", "motorola": "Motorola",
}

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept-Language": "vi-VN,vi;q=0.9",
}
MIN_DELAY = 5.0  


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
        return int(round(num * 1024))
    return int(round(num))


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


def parse_product_page(url: str, delay: float, collected_at: str):
    resp = None
    for attempt in range(1, 4):
        time.sleep(delay * attempt)
        try:
            resp = requests.get(url, headers=HEADERS, timeout=25)
            if resp.status_code == 200:
                break
            if resp.status_code in (429, 503):
                print(f"  -> Busy ({resp.status_code}), retry {attempt}/3...")
                continue
            return None, None, f"http_{resp.status_code}"
        except requests.RequestException as exc:
            print(f"  -> Network error {attempt}/3: {exc}")
            if attempt == 3:
                return None, None, "network_error"

    if resp is None or resp.status_code != 200:
        return None, None, "http_error"

    soup = BeautifulSoup(resp.text, "html.parser")
    h1 = soup.find("h1")
    if not h1:
        return None, None, "no_title"
    model_name = h1.get_text(strip=True)
    model_name_clean = re.sub(r"^Điện thoại\s+", "", model_name, flags=re.IGNORECASE).strip()

    page_text = soup.get_text(" ", strip=True).lower()
    if any(kw in page_text for kw in ["ngừng kinh doanh", "sản phẩm ngừng kinh doanh", "hàng sắp về"]):
        return None, None, "discontinued"

    sale_price_vnd = ""
    price_tag = soup.select_one("span.text-24.font-700.text-red-5, .box-price-present, .bs_price strong")
    if price_tag:
        digits = re.sub(r"[^\d]", "", price_tag.get_text())
        if digits and int(digits) >= 500000:
            sale_price_vnd = int(digits)

    if not sale_price_vnd:
        for s in soup.find_all("script", type="application/ld+json"):
            m = re.search(r'"price"\s*:\s*"?(\d+)"?', s.text)
            if m and int(m.group(1)) >= 500000:
                sale_price_vnd = int(m.group(1))
                break

    if not sale_price_vnd:
        return None, None, "no_price"

    specs: dict[str, str] = {}
    for li in soup.select("li.flex"):
        text = li.get_text(" ", strip=True)
        if ":" in text:
            k, v = text.split(":", 1)
            specs[k.strip().lower()] = v.strip()

    brand = ""
    for s in soup.find_all("script", type="application/ld+json"):
        try:
            data_json = json.loads(s.text)
            if isinstance(data_json, dict) and "brand" in data_json:
                b = data_json["brand"]
                if isinstance(b, list) and b:
                    b = b[0]
                brand = b.get("name", "") if isinstance(b, dict) else str(b)
                if brand:
                    break
        except Exception:
            pass
    brand = re.sub(r"[\[\]'\"]", "", str(brand)).strip()
    if "iphone" in model_name_clean.lower():
        brand = "Apple"
    elif not brand and model_name_clean:
        brand = model_name_clean.split()[0]
    brand = BRAND_MAP.get(brand.lower(), brand)

    chipset = ""
    for key_chip in ["chip xử lý (cpu)", "chip xử lý", "vi xử lý", "cpu", "chip"]:
        if specs.get(key_chip):
            chipset = specs[key_chip]
            break

    ram_gb = extract_pos_number(specs.get("ram", ""))
    if ram_gb == "":
        m_ram = re.search(r"\b(\d+)\s*GB\s*/\s*\d+\s*(?:GB|TB)\b", model_name_clean, re.I)
        if not m_ram:
            m_ram = re.search(r"\bRAM\s*(\d+)\s*GB\b", model_name_clean, re.I)
        if m_ram and int(m_ram.group(1)) > 0:
            ram_gb = int(m_ram.group(1))

    storage_gb = parse_storage(specs.get("dung lượng lưu trữ", ""))
    if storage_gb == "":
        m_rom = re.search(r"\b\d+\s*GB\s*/\s*(\d+\s*(?:GB|TB))\b", model_name_clean, re.I)
        if not m_rom:
            m_rom = re.search(r"\b(64|128|256|512)\s*GB\b|\b(1|2)\s*TB\b", model_name_clean, re.I)
        if m_rom:
            storage_gb = parse_storage(m_rom.group(0))

    screen_type = parse_screen_type(specs.get("công nghệ màn hình", ""))
    res_w, res_h = parse_resolution(specs.get("độ phân giải màn hình", ""))
    man_hinh_rong = specs.get("màn hình rộng", "")
    screen_size = extract_pos_number(man_hinh_rong, is_float=True)
    if screen_size != "" and not (4.5 <= float(screen_size) <= 10.5):
        screen_size = ""
    hz_match = re.search(r"(\d{2,3})\s*Hz", man_hinh_rong, re.I)
    refresh_rate = int(hz_match.group(1)) if hz_match and int(hz_match.group(1)) > 0 else ""

    rear_camera_mp = extract_pos_number(specs.get("độ phân giải camera sau", ""))
    front_camera_mp = extract_pos_number(specs.get("độ phân giải camera trước", ""))
    tinh_nang_cam = specs.get("tính năng camera sau", "")
    has_ois = (
        1 if ("chống rung quang học" in tinh_nang_cam.lower() or "ois" in tinh_nang_cam.lower())
        else (0 if tinh_nang_cam else "")
    )

    pin_sac = specs.get("pin, sạc", "")
    pin_raw = specs.get("dung lượng pin", "")
    m_pin = re.search(r"(\d[.,]?\d{3,4})\s*mAh", f"{pin_raw} {pin_sac}", re.I)
    if m_pin:
        val_pin = int(re.sub(r"[^\d]", "", m_pin.group(1)))
        battery_mah = val_pin if 1500 <= val_pin <= 15000 else ""
    elif "giờ" in pin_raw.lower() or "video" in pin_raw.lower():
        battery_mah = ""
    else:
        cand = extract_pos_number(re.sub(r"(\d)[.,](\d{3})\b", r"\1\2", pin_raw))
        battery_mah = cand if (cand != "" and 1500 <= int(cand) <= 15000) else ""

    charging_watt = extract_pos_number(specs.get("hỗ trợ sạc tối đa", ""))
    if charging_watt == "" and pin_sac:
        m_sac = re.search(r"(\d+)\s*W", pin_sac, re.I)
        if m_sac and int(m_sac.group(1)) > 0:
            charging_watt = int(m_sac.group(1))

    mang_di_dong = specs.get("mạng di động", "")
    text_5g = f"{model_name_clean} {mang_di_dong}".lower()
    if "5g" in text_5g:
        has_5g = 1
    elif any(k in mang_di_dong.lower() for k in ["4g", "3g", "2g", "không hỗ trợ"]):
        has_5g = 0
    else:
        has_5g = ""

    is_foldable = 1 if any(w in model_name_clean.lower() for w in ["fold", "flip", "gập", "find n", "iphone duo"]) else 0
    os_name = parse_os(specs.get("hệ điều hành", ""), brand)

    thoi_diem = specs.get("thời điểm ra mắt", "")
    yr_match = re.search(r"(20\d{2})", thoi_diem)
    cur_year = int(collected_at[:4])
    release_year = ""
    if yr_match:
        yr_val = int(yr_match.group(1))
        if 1990 <= yr_val <= cur_year:
            release_year = yr_val

    base_name = re.sub(r"\b\d+\s*(GB|TB)(/\d+\s*(GB|TB))?\b", "", model_name_clean, flags=re.I).strip()
    family_slug = to_slug(f"{brand}-{base_name}" if not base_name.lower().startswith(brand.lower()) else base_name)
    if not family_slug:
        return None, None, "bad_slug"
    if ram_gb != "" and storage_gb != "":
        variant_slug = f"{family_slug}-{ram_gb}-{storage_gb}"
    elif storage_gb != "":
        variant_slug = f"{family_slug}-{storage_gb}"
    else:
        variant_slug = family_slug
    offer_id = f"thegioididong__{variant_slug}"

    interim_row = {
        "offer_id": offer_id,
        "model_family_id": family_slug,
        "variant_id": variant_slug,
        "model_name": model_name_clean,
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
        "retailer": "The Gioi Di Dong",
        "collected_at": collected_at,
        "source_url": url,
        "sale_price_vnd": sale_price_vnd,
    }
    observed_features = sum(1 for col in FEATURES if interim_row[col] != "")
    if observed_features < 5:
        return None, None, "too_few_features"

    raw_row = {
        "url": url,
        "model_name": model_name,
        "sale_price_vnd": sale_price_vnd,
        "raw_specs_json": json.dumps(specs, ensure_ascii=False),
    }
    return interim_row, raw_row, "ok"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=None, help="Input URL CSV from survey_tgdd.py")
    parser.add_argument("--limit", type=int, default=0, help="Max URLs to crawl (0 = all)")
    parser.add_argument("--delay", type=float, default=MIN_DELAY, help="Crawl delay in seconds (min 5s)")
    args = parser.parse_args()

    delay = max(args.delay, MIN_DELAY)
    if args.input is None:
        files = sorted(glob.glob("data/raw/thegioididong/dtdd_urls_*.csv"))
        if not files:
            raise SystemExit("Run survey_tgdd.py first to generate URL list.")
        input_path = Path(files[-1])
    else:
        input_path = args.input

    today = datetime.now().strftime("%Y-%m-%d")
    raw_dir = Path("data/raw/thegioididong")
    interim_dir = Path("data/interim")
    raw_dir.mkdir(parents=True, exist_ok=True)
    interim_dir.mkdir(parents=True, exist_ok=True)

    with input_path.open("r", encoding="utf-8-sig") as f:
        rows_in = list(csv.DictReader(f))
    if args.limit > 0:
        rows_in = rows_in[: args.limit]

    print(f"Crawling {len(rows_in)} TGDD URLs (delay={delay}s)...")
    interim_rows, raw_rows, failed_rows = [], [], []
    seen_offers: set[str] = set()
    stats: dict[str, int] = {"total": len(rows_in), "ok": 0, "dup": 0, "skipped": 0, "error": 0}

    for idx, r in enumerate(rows_in, start=1):
        url = r["url"]
        interim_row, raw_row, status = parse_product_page(url, delay=delay, collected_at=today)
        if status == "ok" and interim_row is not None:
            if interim_row["offer_id"] in seen_offers:
                stats["dup"] += 1
            else:
                seen_offers.add(interim_row["offer_id"])
                interim_rows.append(interim_row)
                raw_rows.append(raw_row)
                stats["ok"] += 1
                print(f"[{idx}/{len(rows_in)}] OK: {interim_row['model_name']} | {interim_row['sale_price_vnd']:,} VND")
        elif status in ("network_error",) or status.startswith("http_"):
            stats["error"] += 1
            failed_rows.append({**r, "reason": status})
            print(f"[{idx}/{len(rows_in)}] ERR ({status}): {url}")
        else:
            stats["skipped"] += 1
            print(f"[{idx}/{len(rows_in)}] SKIP ({status}): {url}")

    raw_out = raw_dir / f"tgdd_raw_{today}.csv"
    with raw_out.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["url", "model_name", "sale_price_vnd", "raw_specs_json"])
        w.writeheader()
        w.writerows(raw_rows)

    interim_out = interim_dir / "thegioididong.csv"
    with interim_out.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(interim_rows)

    if failed_rows:
        with (raw_dir / f"failed_urls_tgdd_{today}.csv").open("w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=list(failed_rows[0].keys()))
            w.writeheader()
            w.writerows(failed_rows)

    print(f"Done TGDD: {stats} -> {interim_out}")


if __name__ == "__main__":
    main()
