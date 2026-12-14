import csv
import json
import os
import re
import time
import unicodedata
from datetime import datetime
import requests
from bs4 import BeautifulSoup

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
}
INPUT_CSV = "data/raw/thegioididong/dtdd_url_2026-12-04.csv"
RAW_OUT_CSV = f"data/raw/thegioididong/tgdd_raw_{datetime.now().strftime('%Y-%m-%d')}.csv"
INTERIM_OUT_CSV = "data/interim/thegioididong.csv"
FAILED_OUT_CSV = "data/raw/thegioididong/failed_urls_tgdd.csv"
DELAY = 5

SCHEMA_COLS = [
    "offer_id", "model_family_id", "variant_id", "model_name", "brand",
    "chipset", "ram_gb", "storage_gb", "screen_size", "screen_type",
    "resolution_width", "resolution_height", "refresh_rate", "rear_camera_mp",
    "front_camera_mp", "battery_mah", "charging_watt", "has_5g", "has_ois",
    "is_foldable", "os", "release_year", "retailer", "collected_at",
    "source_url", "sale_price_vnd"
]

def to_slug(text):
    if not text:
        return ""
    text = unicodedata.normalize("NFD", text)
    text = "".join(c for c in text if unicodedata.category(c) != "Mn")
    text = text.lower().replace("đ", "d")
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    return text

def extract_number(text, is_float=False):
    if not text:
        return ""
    match = re.search(r"\d+(?:\.\d+)?", str(text).replace(",", "."))
    if not match:
        return ""
    val = float(match.group())
    return val if is_float else int(val)

def parse_storage(text):
    if not text:
        return ""
    num = extract_number(text, is_float=True)
    if num == "":
        return ""
    if "tb" in str(text).lower():
        return int(num * 1024)
    return int(num)

def parse_resolution(text):
    """Tách chiều rộng và chiều cao từ chuỗi độ phân giải (vd: 1080 x 2340 Pixels -> 1080, 2340)"""
    if not text:
        return "", ""
    m = re.search(r"(\d{3,4})\s*[xX×]\s*(\d{3,4})", text)
    if m:
        w, h = int(m.group(1)), int(m.group(2))
        return (min(w, h), max(w, h))
    return "", ""

def parse_screen_type(text):
    if not text:
        return ""
    for st in ["Dynamic AMOLED 2X", "Super AMOLED", "LTPO AMOLED", "AMOLED", "OLED", "IPS LCD", "PLS LCD", "TFT LCD", "LCD"]:
        if st.lower() in text.lower():
            return st
    return ""

def parse_os(text):
    if not text:
        return ""
    low = text.lower()
    if "android" in low:
        return "Android"
    if "ios" in low:
        return "iOS"
    return text.split()[0]

def parse_product_page(url, lastmod=""):
    resp = None
    for attempt in range(1, 4):  # Thử tối đa 3 lần nếu lỗi mạng
        time.sleep(DELAY * attempt)
        try:
            resp = requests.get(url, headers=HEADERS, timeout=25)
            if resp.status_code == 200:
                break
            elif resp.status_code in (429, 503):
                print(f"  -> Server bận ({resp.status_code}), thử lại lần {attempt}...")
                continue
            else:
                print(f"  -> Bỏ qua (HTTP {resp.status_code})")
                return None, None, "http_error"
        except requests.RequestException as e:
            print(f"  -> Lỗi mạng lần {attempt}: {e}")
            if attempt == 3:
                return None, None, "network_error"

    if resp is None or resp.status_code != 200:
        return None, None, "http_error"

    soup = BeautifulSoup(resp.text, "html.parser")

    # 1. Lấy tên sản phẩm
    h1 = soup.find("h1")
    if not h1:
        return None, None, "no_price"
    model_name = h1.get_text(strip=True)
    model_name_clean = re.sub(r"^Điện thoại\s+", "", model_name, flags=re.IGNORECASE).strip()

    # Loại bỏ các máy đã ngừng kinh doanh / sắp về
    page_text = soup.get_text(" ", strip=True).lower()
    if any(kw in page_text for kw in ["ngừng kinh doanh", "sản phẩm ngừng kinh doanh", "hàng sắp về"]):
        print(f"  -> Bỏ qua (Ngừng kinh doanh / Sắp về): {model_name_clean}")
        return None, None, "no_price"

    # 2. Lấy giá bán công khai
    sale_price_vnd = ""
    price_tag = soup.select_one("span.text-24.font-700.text-red-5, .box-price-present, .bs_price strong")
    if price_tag:
        digits = re.sub(r"[^\d]", "", price_tag.get_text())
        if digits:
            sale_price_vnd = int(digits)

    if not sale_price_vnd:
        for s in soup.find_all("script", type="application/ld+json"):
            m = re.search(r'"price"\s*:\s*"?(\d+)"?', s.text)
            if m:
                sale_price_vnd = int(m.group(1))
                break

    if not sale_price_vnd or sale_price_vnd <= 0:
        print(f"  -> Không có giá bán hợp lệ ({model_name_clean})")
        return None, None, "no_price"

    # 3. Thông số kỹ thuật
    specs = {}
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
    if isinstance(brand, list):
        brand = brand[0] if brand else ""
    brand = str(brand).strip()
    if not brand and model_name_clean:
        first_word = model_name_clean.split()[0]
        brand = "Apple" if first_word.lower() == "iphone" else first_word

    chipset = ""
    for key_chip in ["chip xử lý (cpu)", "chip xử lý", "vi xử lý", "cpu", "chip"]:
        if specs.get(key_chip):
            chipset = specs[key_chip]
            break

    ram_gb = extract_number(specs.get("ram", ""))
    if ram_gb == "":
        m_ram = re.search(r"\b(\d+)\s*GB\s*/\s*\d+\s*(?:GB|TB)\b", model_name_clean, re.I)
        if not m_ram:
            m_ram = re.search(r"\bRAM\s*(\d+)\s*GB\b", model_name_clean, re.I)
        if m_ram:
            ram_gb = int(m_ram.group(1))

    storage_gb = parse_storage(specs.get("dung lượng lưu trữ", ""))
    if storage_gb == "":
        m_rom = re.search(r"\b\d+\s*GB\s*/\s*(\d+\s*(?:GB|TB))\b", model_name_clean, re.I)
        if not m_rom:
            m_rom = re.search(r"\b(64|128|256|512)\s*GB\b|\b(1|2)\s*TB\b", model_name_clean, re.I)
        if m_rom:
            storage_gb = parse_storage(m_rom.group(0))

    # Màn hình 
    cong_nghe_mh = specs.get("công nghệ màn hình", "")
    do_phan_giai_mh = specs.get("độ phân giải màn hình", "")
    man_hinh_rong = specs.get("màn hình rộng", "")

    screen_type = parse_screen_type(cong_nghe_mh)
    res_w, res_h = parse_resolution(do_phan_giai_mh)
    screen_size = extract_number(man_hinh_rong, is_float=True)
    hz_match = re.search(r"(\d+)\s*Hz", man_hinh_rong, re.I)
    refresh_rate = int(hz_match.group(1)) if hz_match else ""

    # Camera 
    cam_sau_str = specs.get("độ phân giải camera sau", "")
    cam_truoc_str = specs.get("độ phân giải camera trước", "")
    tinh_nang_cam = specs.get("tính năng camera sau", "")
    rear_camera_mp = extract_number(cam_sau_str)
    front_camera_mp = extract_number(cam_truoc_str)
    has_ois = 1 if ("chống rung quang học" in tinh_nang_cam.lower() or "ois" in tinh_nang_cam.lower()) else (0 if tinh_nang_cam else "")

    pin_sac = specs.get("pin, sạc", "")
    battery_mah = extract_number(specs.get("dung lượng pin", ""))
    if battery_mah == "" and pin_sac:
        m_pin = re.search(r"(\d{4,5})\s*mAh", pin_sac, re.I)
        if m_pin:
            battery_mah = int(m_pin.group(1))

    charging_watt = extract_number(specs.get("hỗ trợ sạc tối đa", ""))
    if charging_watt == "" and pin_sac:
        m_sac = re.search(r"(\d+)\s*W", pin_sac, re.I)
        if m_sac:
            charging_watt = int(m_sac.group(1))

    # Kết nối, OS, Năm ra mắt
    mang_di_dong = specs.get("mạng di động", "")
    text_5g_check = f"{model_name_clean} {mang_di_dong}".lower()
    if "5g" in text_5g_check:
        has_5g = 1
    elif any(k in mang_di_dong.lower() for k in ["4g", "3g", "2g", "không hỗ trợ"]):
        has_5g = 0
    else:
        has_5g = ""
    is_foldable = 1 if any(w in model_name_clean.lower() for w in ["fold", "flip", "gập"]) else 0
    os_name = parse_os(specs.get("hệ điều hành", ""))

    thoi_diem_ra_mat = specs.get("thời điểm ra mắt", "")
    yr_match = re.search(r"(202\d)", thoi_diem_ra_mat)
    release_year = int(yr_match.group(1)) if yr_match else ""

    # Tạo ID chuẩn canonical
    base_name = re.sub(r"\b\d+\s*(GB|TB)(/\d+\s*(GB|TB))?\b", "", model_name_clean, flags=re.I).strip()
    family_slug = to_slug(f"{brand}-{base_name}" if not base_name.lower().startswith(brand.lower()) else base_name)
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
        "collected_at": datetime.now().strftime("%Y-%m-%d"),
        "source_url": url,
        "sale_price_vnd": sale_price_vnd,
    }

    raw_row = {
        "url": url,
        "model_name": model_name,
        "sale_price_vnd": sale_price_vnd,
        "raw_specs_json": json.dumps(specs, ensure_ascii=False)
    }

    return interim_row, raw_row, "ok"

def main():
    os.makedirs("data/raw/thegioididong", exist_ok=True)
    os.makedirs("data/interim", exist_ok=True)

    with open(INPUT_CSV, "r", encoding="utf-8-sig") as f:
        rows_in = list(csv.DictReader(f))

    rows_to_crawl = rows_in
    print(f"Bắt đầu cào {len(rows_to_crawl)} sản phẩm...")

    interim_results = []
    raw_results = []
    seen_offers = set()
    failed_urls = []

    stats = {
        "tong_url": len(rows_to_crawl),
        "hop_le": 0,
        "trung_id": 0,
        "khong_co_gia": 0,
        "loi_http": 0,
        "loi_mang": 0,
    }
    start_time = time.time()

    for idx, r in enumerate(rows_to_crawl, 1):
        url = r["url"]
        lastmod = r.get("lastmod", "")
        print(f"[{idx}/{len(rows_to_crawl)}] Đang xử lý: {url}")
        interim_row, raw_row, status = parse_product_page(url, lastmod)

        if status == "network_error":
            stats["loi_mang"] += 1
            failed_urls.append(r)
        elif status == "http_error":
            stats["loi_http"] += 1
        elif status == "no_price" or interim_row is None:
            stats["khong_co_gia"] += 1
        elif interim_row["offer_id"] in seen_offers:
            stats["trung_id"] += 1
            print(f"  -> Bỏ qua (Trùng offer_id: {interim_row['offer_id']})")
        else:
            seen_offers.add(interim_row["offer_id"])
            interim_results.append(interim_row)
            raw_results.append(raw_row)
            stats["hop_le"] += 1
            print(f"  => OK: {interim_row['model_name']} | Giá: {interim_row['sale_price_vnd']:,}đ | RAM/ROM: {interim_row['ram_gb']}/{interim_row['storage_gb']}GB")

    with open(RAW_OUT_CSV, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=["url", "model_name", "sale_price_vnd", "raw_specs_json"])
        writer.writeheader()
        writer.writerows(raw_results)

    with open(INTERIM_OUT_CSV, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=SCHEMA_COLS)
        writer.writeheader()
        writer.writerows(interim_results)

    if failed_urls:
        with open(FAILED_OUT_CSV, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=["url", "lastmod", "nguon_sitemap"])
            writer.writeheader()
            writer.writerows(failed_urls)

    elapsed_min = round((time.time() - start_time) / 60, 2)

    print(f"\nHoàn tất! Đã lưu {len(interim_results)} dòng hợp lệ vào {INTERIM_OUT_CSV}")
    print("\n" + "=" * 45)
    print("BẢNG TỔNG KẾT CHO SOURCE_LOG_TEMPLATE.CSV")
    print("=" * 45)
    print(f"- Tổng URL đã quét        : {stats['tong_url']}")
    print(f"- Số dòng hợp lệ (lưu CSV): {stats['hop_le']}")
    print(f"- Bỏ qua do ngừng KD/0 giá: {stats['khong_co_gia']}")
    print(f"- Bỏ qua do trùng ID      : {stats['trung_id']}")
    print(f"- Lỗi HTTP (404/403...)   : {stats['loi_http']}")
    print(f"- Lỗi mạng (network_error): {stats['loi_mang']}")
    print(f"- Thời gian chạy          : {elapsed_min} phút")
    print("=" * 45)

if __name__ == "__main__":
    main()