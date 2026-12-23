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
    "oppo": "OPPO", "vivo": "Vivo", "iqoo": "Vivo", "realme": "realme",
    "honor": "HONOR", "tecno": "TECNO", "motorola": "Motorola", "nubia": "Nubia", "zte": "ZTE",
}
VALID_STORAGE = {32, 64, 128, 256, 512, 1024, 2048}

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept-Language": "vi-VN,vi;q=0.9",
}
DEFAULT_DELAY = 1.5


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
    m = re.search(r"(\d{3,4})\s*[xX×*]\s*(\d{3,4})", str(text))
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


def get_spec_value(specs: dict[str, str], keywords: list[str]) -> str:
    for kw in keywords:
        if kw in specs and specs[kw]:
            return specs[kw]
    for k, v in specs.items():
        if any(kw in k for kw in keywords) and v:
            return v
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
    model_name = ""
    for sel in ["h1", ".name-product", ".detail-name", ".product-name h2", "h2"]:
        tag = soup.select_one(sel)
        if tag and len(tag.get_text(strip=True)) > 3:
            model_name = tag.get_text(strip=True)
            break
    if not model_name and soup.title:
        title_txt = soup.title.get_text(strip=True)
        model_name = re.split(r"\s*\(VN/A\)|\s+giá\s+rẻ|\s+chính\s+hãng|\s*\|", title_txt, flags=re.I)[0].strip()
    if not model_name:
        return None, None, "no_title"

    model_name_clean = unicodedata.normalize("NFC", model_name)
    model_name_clean = re.sub(r"(?i)^(?:đặt\s*trước\s*|điện\s+thoại\s+)", "", model_name_clean).strip()
    model_name_clean = re.sub(r"(?i)duoch[ií]nh", "Duo chính", model_name_clean)
    # Skip keypad feature phones (outside smartphone scope)
    if re.search(r"(?i)\b(?:masstel|nokia\s+(?:105|110|220|3210)|itel\s+it)\b", model_name_clean):
        return None, None, "feature_phone"
    # Strip promotional suffixes from Viettel Store product titles (after NFC normalization)
    model_name_clean = re.split(
        r"\s+(?:ưu\s+đãi|giá\s+tốt|giá\s+từ|giảm\s+tới|giảm\s+đến|trợ\s+giá|sẵn\s+màu|siêu\s+mỏng|mỏng\s+chỉ|bh\s+đến|trả\s+góp|khuyến\s+mại|vn/a|chính\s+hãng|hãng\s+tại|tại\s+viettel)",
        model_name_clean,
        flags=re.I,
    )[0].strip(" ,-|!")
    status_box = soup.select_one(".box-price, .detail-price, .price-box, .btn-buy, .status-product, .buy-now")
    status_text = status_box.get_text(" ", strip=True).lower() if status_box else ""
    if any(kw in status_text for kw in ["ngừng kinh doanh", "hết hàng", "hàng sắp về", "liên hệ"]):
        return None, None, "discontinued"

    sale_price_vnd = ""
    for box in soup.select(".block-box-price"):
        price_div = box.select_one(".price")
        if not price_div:
            continue
        digits = re.sub(r"[^\d]", "", price_div.get_text())
        if not digits:
            continue
        val = int(digits)
        if box.select_one(".price-old") and val >= 500000:
            sale_price_vnd = val
            break
        if val >= 500000:
            sale_price_vnd = val

    if not sale_price_vnd:
        for sel in ["#price_new", "#_price_new", ".price-new", ".txt-price", ".detail-price .price"]:
            tag = soup.select_one(sel)
            if tag:
                digits = re.sub(r"[^\d]", "", tag.get_text())
                if digits and int(digits) >= 500000:
                    sale_price_vnd = int(digits)
                    break

    if not sale_price_vnd:
        for s in soup.find_all("script", type="application/ld+json"):
            m = re.search(r'"price"\s*:\s*"?(\d+)"?', s.text)
            if m and int(m.group(1)) >= 500000:
                sale_price_vnd = int(m.group(1))
                break

    if not sale_price_vnd:
        return None, None, "no_price"

    specs: dict[str, str] = {}
    # 3a. Parse structured JSON-LD additionalProperty (primary source on Viettel Store)
    for s in soup.find_all("script", type="application/ld+json"):
        try:
            data_json = json.loads(s.text)
            objs = data_json if isinstance(data_json, list) else [data_json]
            for obj in objs:
                if not isinstance(obj, dict):
                    continue
                props = obj.get("additionalProperty") or []
                if isinstance(props, list):
                    for prop in props:
                        if isinstance(prop, dict):
                            k = str(prop.get("name", "")).strip().rstrip(":").lower()
                            v = str(prop.get("value", "")).strip()
                            if k and v and v.lower() not in ("đang cập nhật", "không có", "không", "-"):
                                specs[k] = v
        except Exception:
            pass
    # 3b. Fallback: regex for PropertyValue pairs if JSON-LD has minor syntax issues
    if not specs:
        for m in re.finditer(r'"name"\s*:\s*"([^"]+)"\s*,\s*"value"\s*:\s*"([^"]*)"', resp.text):
            k = m.group(1).strip().rstrip(":").lower()
            v = m.group(2).replace("\\n", " ").strip()
            if k and v and v.lower() not in ("đang cập nhật", "không có", "-"):
                specs.setdefault(k, v)
    # 3c. Fallback: HTML tables and spec lists
    for tr in soup.select("table tr"):
        cols = tr.find_all(["td", "th"])
        if len(cols) >= 2:
            k = cols[0].get_text(" ", strip=True).rstrip(":").lower()
            v = cols[1].get_text(" ", strip=True)
            if k and v and k not in specs:
                specs[k] = v
    for li in soup.select(".specification li, .technical-content li, .parameter li, .digital li"):
        text = li.get_text(" ", strip=True)
        if ":" in text and len(text) < 150:
            k, v = text.split(":", 1)
            k_clean = k.strip().lower()
            if k_clean and v.strip() and k_clean not in specs:
                specs[k_clean] = v.strip()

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
    brand = str(brand).strip()
    if "iphone" in model_name_clean.lower():
        brand = "Apple"
    elif not brand and model_name_clean:
        brand = model_name_clean.split()[0]
    brand = BRAND_MAP.get(brand.lower(), brand)

    chipset = get_spec_value(specs, ["chipset", "chip xử lý", "vi xử lý", "cpu", "chip"])

    ram_gb = extract_pos_number(get_spec_value(specs, ["ram"]))
    if ram_gb == "":
        m_ram = re.search(r"\b(\d+)\s*GB\s*(?:/|\s)\s*\d+\s*(?:GB|TB)\b", model_name_clean, re.I)
        if not m_ram:
            m_ram = re.search(r"\bRAM\s*(\d+)\s*GB\b", model_name_clean, re.I)
        if m_ram and int(m_ram.group(1)) > 0:
            ram_gb = int(m_ram.group(1))

    storage_gb = parse_storage(get_spec_value(specs, ["bộ nhớ trong", "dung lượng lưu trữ", "rom"]))
    if storage_gb == "" or int(storage_gb) not in VALID_STORAGE:
        storage_gb = ""
        ctx = f"{model_name_clean} {url}"
        m_rom = re.search(r"(?i)\b\d+\s*gb\s*[/\- ]\s*(32|64|128|256|512)\s*gb?\b", ctx)
        if m_rom:
            storage_gb = int(m_rom.group(1))
        else:
            m_rom = re.search(r"(?i)(?:^|[^0-9])(32|64|128|256|512)\s*gb?\b", ctx)
            if m_rom:
                storage_gb = int(m_rom.group(1))
            else:
                m_tb = re.search(r"(?i)(?:^|[^0-9])(1|2)\s*tb\b", ctx)
                if m_tb:
                    storage_gb = int(m_tb.group(1)) * 1024

    man_hinh_tong = get_spec_value(specs, ["màn hình", "kích thước màn hình", "màn hình rộng"])
    screen_type = parse_screen_type(get_spec_value(specs, ["công nghệ màn hình", "loại màn hình"]) or man_hinh_tong)
    res_w, res_h = parse_resolution(get_spec_value(specs, ["độ phân giải"]) or man_hinh_tong)
    screen_size = extract_pos_number(man_hinh_tong, is_float=True)
    if screen_size != "" and not (4.5 <= float(screen_size) <= 10.5):
        screen_size = ""

    hz_str = get_spec_value(specs, ["tần số quét"]) or man_hinh_tong
    hz_match = re.search(r"(\d{2,3})\s*Hz", hz_str, re.I)
    refresh_rate = int(hz_match.group(1)) if hz_match and int(hz_match.group(1)) > 0 else ""

    dpg = specs.get("độ phân giải", "")
    cam_sau_str = get_spec_value(specs, ["camera sau", "camera chính"]) or (dpg if "mp" in dpg.lower() else "")
    cam_truoc_str = get_spec_value(specs, ["camera trước", "camera selfie"])
    tinh_nang_cam = " ".join([
        get_spec_value(specs, ["tính năng camera", "tính năng", "quay phim"]),
        cam_sau_str,
    ])
    m_rcam = re.search(r"(\d{1,3})\s*(?:\+\d+)*\s*MP", cam_sau_str, re.I)
    rear_camera_mp = int(m_rcam.group(1)) if (m_rcam and int(m_rcam.group(1)) >= 5) else ""
    if cam_truoc_str:
        m_fcam = re.search(r"(\d{1,3})\s*MP", cam_truoc_str, re.I)
        front_camera_mp = int(m_fcam.group(1)) if (m_fcam and int(m_fcam.group(1)) >= 4) else ""
    else:
        all_mps = [int(x) for x in re.findall(r"(\d{1,3})\s*MP", dpg, re.I) if 4 <= int(x) <= 200]
        front_camera_mp = all_mps[-1] if len(all_mps) >= 2 else ""
    has_ois = (
        1 if ("chống rung quang" in tinh_nang_cam.lower() or "ois" in tinh_nang_cam.lower())
        else (0 if tinh_nang_cam.strip() else "")
    )

    pin_str = get_spec_value(specs, ["dung lượng pin", "pin"])
    sac_str = get_spec_value(specs, ["công nghệ sạc", "hỗ trợ sạc", "sạc nhanh", "sạc"]) or pin_str
    m_pin = re.search(r"(\d[.,]?\d{3,4})\s*mAh", pin_str, re.I)
    if m_pin:
        val_pin = int(re.sub(r"[^\d]", "", m_pin.group(1)))
        battery_mah = val_pin if 1500 <= val_pin <= 15000 else ""
    elif "giờ" in pin_str.lower() or "video" in pin_str.lower():
        battery_mah = ""
    else:
        cand = extract_pos_number(re.sub(r"(\d)[.,](\d{3})\b", r"\1\2", pin_str))
        battery_mah = cand if (cand != "" and 1500 <= int(cand) <= 15000) else ""

    m_sac = re.search(r"(\d{1,3})\s*W\b", sac_str, re.I)
    charging_watt = int(m_sac.group(1)) if m_sac and 5 <= int(m_sac.group(1)) <= 300 else ""

    mang_di_dong = get_spec_value(specs, ["mạng di động", "hỗ trợ 5g", "kết nối"])
    v5 = specs.get("5g", "").strip().lower()
    v4 = specs.get("4g", "").strip().lower()
    text_5g = f"{model_name_clean} {mang_di_dong}".lower()
    if "5g" in text_5g or (v5 and not any(k in v5 for k in ("không", "no", "chưa"))):
        has_5g = 1
    elif v4 or any(k in mang_di_dong.lower() for k in ["4g", "3g", "2g", "không hỗ trợ"]):
        has_5g = 0
    else:
        has_5g = ""

    is_foldable = 1 if any(w in model_name_clean.lower() for w in ["fold", "flip", "gập", "find n", "iphone duo"]) else 0
    os_name = parse_os(get_spec_value(specs, ["hệ điều hành"]), brand)

    thoi_diem = get_spec_value(specs, ["thời điểm ra mắt", "năm ra mắt", "ngày ra mắt"])
    yr_match = re.search(r"(20\d{2})", thoi_diem)
    cur_year = int(collected_at[:4])
    release_year = ""
    if yr_match:
        yr_val = int(yr_match.group(1))
        if 1990 <= yr_val <= cur_year:
            release_year = yr_val

    base_name = re.sub(r"\b\d+\s*(GB|TB)([/\s]\d+\s*(GB|TB))?\b", "", model_name_clean, flags=re.I)
    base_name = re.sub(r"\s*\(NFC\)\s*", " ", base_name, flags=re.I).strip()
    family_slug = to_slug(f"{brand}-{base_name}" if not base_name.lower().startswith(brand.lower()) else base_name)
    if not family_slug:
        return None, None, "bad_slug"
    if ram_gb != "" and storage_gb != "":
        variant_slug = f"{family_slug}-{ram_gb}-{storage_gb}"
    elif storage_gb != "":
        variant_slug = f"{family_slug}-{storage_gb}"
    else:
        variant_slug = family_slug
    offer_id = f"viettelstore__{variant_slug}"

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
        "retailer": "Viettel Store",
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
    parser.add_argument("--input", type=Path, default=None, help="Input URL CSV from survey_viettelstore.py")
    parser.add_argument("--limit", type=int, default=0, help="Max URLs to crawl (0 = all)")
    parser.add_argument("--delay", type=float, default=DEFAULT_DELAY, help="Polite delay in seconds")
    args = parser.parse_args()

    if args.input is None:
        files = sorted(glob.glob("data/raw/viettelstore/viettel_urls_*.csv"))
        if not files:
            raise SystemExit("Run survey_viettelstore.py first to generate URL list.")
        input_path = Path(files[-1])
    else:
        input_path = args.input

    today = datetime.now().strftime("%Y-%m-%d")
    raw_dir = Path("data/raw/viettelstore")
    interim_dir = Path("data/interim")
    raw_dir.mkdir(parents=True, exist_ok=True)
    interim_dir.mkdir(parents=True, exist_ok=True)

    with input_path.open("r", encoding="utf-8-sig") as f:
        rows_in = list(csv.DictReader(f))
    if args.limit > 0:
        rows_in = rows_in[: args.limit]

    print(f"Crawling {len(rows_in)} Viettel Store URLs (delay={args.delay}s)...")
    interim_rows, raw_rows, failed_rows = [], [], []
    seen_offers: set[str] = set()
    stats: dict[str, int] = {"total": len(rows_in), "ok": 0, "dup": 0, "skipped": 0, "error": 0}

    for idx, r in enumerate(rows_in, start=1):
        url = r["url"]
        interim_row, raw_row, status = parse_product_page(url, delay=args.delay, collected_at=today)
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

    raw_out = raw_dir / f"viettel_raw_{today}.csv"
    with raw_out.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["url", "model_name", "sale_price_vnd", "raw_specs_json"])
        w.writeheader()
        w.writerows(raw_rows)

    interim_out = interim_dir / "viettelstore.csv"
    with interim_out.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(interim_rows)

    if failed_rows:
        with (raw_dir / f"failed_urls_viettel_{today}.csv").open("w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=list(failed_rows[0].keys()))
            w.writeheader()
            w.writerows(failed_rows)

    print(f"Done Viettel Store: {stats} -> {interim_out}")


if __name__ == "__main__":
    main()
