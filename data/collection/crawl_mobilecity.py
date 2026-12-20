from __future__ import annotations
import argparse
import csv
import glob
import json
import re
import time
import unicodedata
from datetime import datetime
from pathlib import Path
import requests
from bs4 import BeautifulSoup

from smartprice.config import COLUMNS, FEATURES

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept-Language": "vi-VN,vi;q=0.9",
}
VALID_STORAGE = {32, 64, 128, 256, 512, 1024, 2048}
USED_TITLE_RE = re.compile(r"(?i)\b(?:cũ|like\s*new|99%|98%|đã\s+kích\s+hoạt|máy\s+cũ|trưng\s+bày)\b")
BRAND_MAP = {
    "iphone": "Apple", "apple": "Apple", "samsung": "Samsung", "xiaomi": "Xiaomi",
    "redmi": "Xiaomi", "poco": "Xiaomi", "oppo": "OPPO", "vivo": "Vivo", "iqoo": "Vivo",
    "realme": "realme", "honor": "HONOR", "tecno": "TECNO", "motorola": "Motorola",
    "nubia": "Nubia", "redmagic": "Nubia", "zte": "ZTE", "oneplus": "OnePlus",
    "infinix": "Infinix", "asus": "ASUS", "rog": "ASUS", "google": "Google",
    "huawei": "Huawei", "nothing": "Nothing", "meizu": "Meizu", "sony": "Sony",
}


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
    # Take base storage (first valid number, e.g. "128-256GB" -> 128)
    m_tb = re.search(r"(\d+(?:\.\d+)?)\s*TB", str(text), re.I)
    m_gb = re.search(r"(\d+)\s*(?:-\s*\d+\s*)?GB", str(text), re.I)
    if m_gb:
        val = int(m_gb.group(1))
        if val in VALID_STORAGE:
            return val
    if m_tb:
        val = int(round(float(m_tb.group(1)) * 1024))
        if val in VALID_STORAGE:
            return val
    num = extract_pos_number(text, is_float=False)
    if num != "" and int(num) in VALID_STORAGE:
        return int(num)
    return ""


def parse_resolution(text: str):
    if not text:
        return "", ""
    m = re.search(r"(\d{3,4})\s*[xX×]\s*(\d{3,4})", str(text))
    if m:
        w, h = int(m.group(1)), int(m.group(2))
        if w > 0 and h > 0:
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


def parse_os(text: str) -> str:
    if not text:
        return ""
    low = str(text).lower()
    if "android" in low or "hyperos" in low or "miui" in low or "coloros" in low or "originos" in low:
        return "Android"
    if "ios" in low:
        return "iOS"
    if "harmony" in low:
        return "HarmonyOS"
    return str(text).split()[0]


def get_spec(specs: dict[str, str], keys: list[str]) -> str:
    for k in keys:
        if k in specs and specs[k]:
            return specs[k]
    for sk, sv in specs.items():
        if any(k in sk for k in keys) and sv:
            return sv
    return ""


def parse_product_page(session: requests.Session, url: str, delay: float, collected_at: str):
    resp = None
    for attempt in range(1, 4):
        time.sleep(delay * attempt)
        try:
            resp = session.get(url, timeout=25)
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
    if USED_TITLE_RE.search(raw_title):
        return None, None, "used_phone"

    # Extract public price (exclude "Liên hệ" / out of stock)
    sale_price_vnd = ""
    price_tag = soup.select_one(".price-product, .price_product, .product-price")
    if price_tag:
        ptxt = price_tag.get_text(" ", strip=True).lower()
        if any(kw in ptxt for kw in ("liên hệ", "hết hàng", "ngừng", "sắp về")):
            return None, None, "no_price"
        # Match ONLY the first VND price (sale price), ignoring strikethrough old price
        m_price = re.search(r"\b(\d{1,3}(?:[.,]\d{3}){2})\b", ptxt)
        if m_price:
            val = int(re.sub(r"[^\d]", "", m_price.group(1)))
            if 500000 <= val <= 150000000:
                sale_price_vnd = val

    if not sale_price_vnd:
        for s in soup.find_all("script", type="application/ld+json"):
            m = re.search(r'"price"\s*:\s*"?(\d+)"?', s.text)
            if m and int(m.group(1)) >= 500000:
                sale_price_vnd = int(m.group(1))
                break

    if not sale_price_vnd:
        return None, None, "no_price"

    # Extract spec table rows
    specs: dict[str, str] = {}
    for tr in soup.select("table tr"):
        cols = tr.find_all(["td", "th"])
        if len(cols) >= 2:
            k = cols[0].get_text(" ", strip=True).rstrip(":").lower()
            v = cols[1].get_text(" ", strip=True)
            if k and v and k not in specs:
                specs[k] = v

    # Clean model_name
    model_name = re.sub(r"(?i)^điện\s+thoại\s+", "", raw_title).strip()
    model_name = re.sub(r"(?i)\s*(?:\([^)]*\)|chính\s+hãng|giá\s+rẻ|xách\s+tay|fullbox).*$", "", model_name).strip(" ,-|")
    if not model_name:
        return None, None, "no_title"

    # Infer brand
    brand = ""
    first_tok = model_name.split()[0].lower()
    if first_tok in BRAND_MAP:
        brand = BRAND_MAP[first_tok]
    else:
        for k, bname in BRAND_MAP.items():
            if re.search(rf"\b{k}\b", model_name.lower()):
                brand = bname
                break
    if not brand:
        brand = model_name.split()[0]

    chipset = get_spec(specs, ["cpu", "chipset", "chip xử lý", "vi xử lý"])
    if chipset:
        # Keep concise chipset name before CPU core breakdown
        chipset = re.split(r"\s+\d+x\d|\s+GPU:|\s+Octa-core|\s+Hexa-core", chipset, flags=re.I)[0].strip()

    ram_str = get_spec(specs, ["ram"])
    ram_gb = extract_pos_number(ram_str)
    if ram_gb != "" and not (2 <= int(ram_gb) <= 32):
        ram_gb = ""

    storage_gb = parse_storage(get_spec(specs, ["bộ nhớ trong", "dung lượng lưu trữ", "rom"]))

    man_hinh = get_spec(specs, ["màn hình", "chuẩn màn hình"])
    screen_type = parse_screen_type(get_spec(specs, ["loại màn hình"]) or man_hinh)
    res_w, res_h = parse_resolution(get_spec(specs, ["độ phân giải"]) or man_hinh)
    screen_size = extract_pos_number(get_spec(specs, ["màn hình rộng"]) or man_hinh, is_float=True)
    if screen_size != "" and not (3.0 <= float(screen_size) <= 12.0):
        screen_size = ""
    hz_match = re.search(r"(\d{2,3})\s*Hz", man_hinh + " " + get_spec(specs, ["tần số quét"]), re.I)
    refresh_rate = int(hz_match.group(1)) if hz_match and 60 <= int(hz_match.group(1)) <= 240 else ""

    cam_sau = get_spec(specs, ["camera sau", "camera chính"])
    cam_truoc = get_spec(specs, ["camera trước", "camera selfie"])
    rear_camera_mp = extract_pos_number(cam_sau)
    front_camera_mp = extract_pos_number(cam_truoc)
    has_ois = (
        1 if ("ois" in cam_sau.lower() or "chống rung quang học" in cam_sau.lower())
        else (0 if cam_sau else "")
    )

    pin_str = get_spec(specs, ["dung lượng pin", "pin"])
    m_pin = re.search(r"(\d{4,5})\s*mAh", pin_str, re.I)
    battery_mah = int(m_pin.group(1)) if m_pin else extract_pos_number(pin_str)
    if battery_mah != "" and not (1000 <= int(battery_mah) <= 20000):
        battery_mah = ""
    m_sac = re.search(r"(\d{1,3})\s*W\b", pin_str + " " + get_spec(specs, ["sạc nhanh", "công nghệ sạc"]), re.I)
    charging_watt = int(m_sac.group(1)) if m_sac and 5 <= int(m_sac.group(1)) <= 300 else ""

    mang = get_spec(specs, ["mạng di động", "công nghệ mạng", "kết nối"])
    text_5g = f"{model_name} {chipset} {mang}".lower()
    if "5g" in text_5g:
        has_5g = 1
    elif any(k in text_5g for k in ("4g", "lte")):
        has_5g = 0
    else:
        has_5g = ""

    is_foldable = 1 if any(w in model_name.lower() for w in ("fold", "flip", "gập")) else 0
    os_name = parse_os(get_spec(specs, ["hệ điều hành"]))

    yr_str = get_spec(specs, ["thời điểm ra mắt", "năm ra mắt", "ra mắt"])
    yr_match = re.search(r"(20\d{2})", yr_str)
    cur_year = int(collected_at[:4])
    release_year = int(yr_match.group(1)) if (yr_match and 1990 <= int(yr_match.group(1)) <= cur_year) else ""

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
    offer_id = f"mobilecity__{variant_slug}"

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
        "retailer": "MobileCity",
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
        files = sorted(glob.glob("data/raw/mobilecity/mobilecity_urls_*.csv"))
        if not files:
            raise SystemExit("Run survey_mobilecity.py first.")
        input_path = Path(files[-1])
    else:
        input_path = args.input

    today = datetime.now().strftime("%Y-%m-%d")
    raw_dir = Path("data/raw/mobilecity")
    interim_dir = Path("data/interim")
    raw_dir.mkdir(parents=True, exist_ok=True)
    interim_dir.mkdir(parents=True, exist_ok=True)

    with input_path.open("r", encoding="utf-8-sig") as f:
        rows_in = list(csv.DictReader(f))
    if args.limit > 0:
        rows_in = rows_in[: args.limit]

    print(f"Crawling {len(rows_in)} MobileCity URLs (delay={args.delay}s)...")
    session = requests.Session()
    session.headers.update(HEADERS)

    interim_rows, raw_rows, failed_rows = [], [], []
    seen_offers: set[str] = set()
    stats = {"total": len(rows_in), "ok": 0, "dup": 0, "skipped": 0, "error": 0}

    for idx, r in enumerate(rows_in, start=1):
        url = r["url"]
        interim_row, raw_row, status = parse_product_page(session, url, delay=args.delay, collected_at=today)
        if status == "ok" and interim_row is not None:
            if interim_row["offer_id"] in seen_offers:
                stats["dup"] += 1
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

    raw_out = raw_dir / f"mobilecity_raw_{today}.csv"
    with raw_out.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["url", "model_name", "sale_price_vnd", "raw_specs_json"])
        w.writeheader()
        w.writerows(raw_rows)

    interim_out = interim_dir / "mobilecity.csv"
    with interim_out.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(interim_rows)

    if failed_rows:
        with (raw_dir / f"failed_urls_mobilecity_{today}.csv").open("w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=list(failed_rows[0].keys()))
            w.writeheader()
            w.writerows(failed_rows)

    print(f"Done MobileCity: {stats} -> {interim_out}")


if __name__ == "__main__":
    main()
