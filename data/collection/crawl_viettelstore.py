import csv
import glob
import json
import os
import re
import time
import unicodedata
from datetime import datetime
import requests
from bs4 import BeautifulSoup

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept-Language": "vi-VN,vi;q=0.9",
}

URL_FILES = sorted(glob.glob("data/raw/viettelstore/viettel_url_*.csv"))
INPUT_CSV = URL_FILES[-1] if URL_FILES else "data/raw/viettelstore/viettel_url_2026-12-14.csv"

TODAY_STR = datetime.now().strftime("%Y-%m-%d")
RAW_OUT_CSV = f"data/raw/viettelstore/viettel_raw_{TODAY_STR}.csv"
INTERIM_OUT_CSV = "data/interim/viettelstore.csv"
FAILED_OUT_CSV = "data/raw/viettelstore/failed_urls_viettel.csv"
DUP_OUT_CSV = "data/raw/viettelstore/duplicate_urls_viettel.csv"
DELAY = 4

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
    text = unicodedata.normalize("NFD", str(text))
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
    if not text:
        return "", ""
    m = re.search(r"(\d{3,4})\s*[xX×]\s*(\d{3,4})", str(text))
    if m:
        w, h = int(m.group(1)), int(m.group(2))
        return (min(w, h), max(w, h))
    return "", ""


def parse_screen_type(text):
    if not text:
        return ""
    for st in [
        "Dynamic AMOLED 2X", "Super AMOLED", "LTPO AMOLED",
        "AMOLED", "OLED", "IPS LCD", "PLS LCD", "TFT LCD", "LCD"
    ]:
        if st.lower() in str(text).lower():
            return st
    return ""


def parse_os(text):
    if not text:
        return ""
    low = str(text).lower()
    if "android" in low:
        return "Android"
    if "ios" in low:
        return "iOS"
    return str(text).split()[0]


def get_spec_value(specs, keywords):
    for kw in keywords:
        if kw in specs and specs[kw]:
            return specs[kw]
    for k, v in specs.items():
        if any(kw in k for kw in keywords) and v:
            return v
    return ""


def parse_product_page(url):
    resp = None
    for attempt in range(1, 4):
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

    # 1. Lấy tên sản phẩm (Viettel Store dùng .name-product, h2 hoặc <title> thay vì <h1>)
    model_name = ""
    for sel in ["h1", ".name-product", ".detail-name", ".product-name h2", "h2"]:
        tag = soup.select_one(sel)
        if tag and len(tag.get_text(strip=True)) > 3:
            model_name = tag.get_text(strip=True)
            break

    if not model_name and soup.title:
        title_txt = soup.title.get_text(strip=True)
        # Cắt bỏ phần SEO phía sau như "(VN/A) giá rẻ, trả góp 0%"
        model_name = re.split(r"\s*\(VN/A\)|\s+giá\s+rẻ|\s+chính\s+hãng|\s*\|", title_txt, flags=re.I)[0].strip()

    if not model_name:
        return None, None, "no_price"

    model_name_clean = re.sub(r"^Điện thoại\s+", "", model_name, flags=re.IGNORECASE).strip()

    # Loại bỏ các trạng thái ngừng kinh doanh / liên hệ / sắp về
    status_box = soup.select_one(".box-price, .detail-price, .price-box, .btn-buy, .status-product, .buy-now")
    status_text = status_box.get_text(" ", strip=True).lower() if status_box else ""
    if any(kw in status_text for kw in ["ngừng kinh doanh", "hết hàng", "hàng sắp về", "liên hệ"]):
        print(f"  -> Bỏ qua (Ngừng KD / Hết hàng): {model_name_clean}")
        return None, None, "no_price"

    # 2. Lấy giá bán công khai (ưu tiên khối giá có đi kèm .price-old hoặc giá trong vùng thông tin chính)
    sale_price_vnd = ""
    for box in soup.select(".block-box-price"):
        price_div = box.select_one(".price")
        if not price_div:
            continue
        digits = re.sub(r"[^\d]", "", price_div.get_text())
        if not digits:
            continue
        val = int(digits)
        # Khối giá chính của điện thoại thường có .price-old đi kèm hoặc nằm cuối danh sách khối giá chính
        if box.select_one(".price-old") and val >= 500000:
            sale_price_vnd = val
            break
        if val >= 500000:
            sale_price_vnd = val

    # Dự phòng qua các selector khác hoặc JSON-LD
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

    if not sale_price_vnd or sale_price_vnd <= 0:
        print(f"  -> Không có giá bán hợp lệ ({model_name_clean})")
        return None, None, "no_price"

    # 3. Thu thập bảng thông số kỹ thuật
    specs = {}
    for tr in soup.select("table tr"):
        cols = tr.find_all(["td", "th"])
        if len(cols) >= 2:
            k = cols[0].get_text(" ", strip=True).rstrip(":").lower()
            v = cols[1].get_text(" ", strip=True)
            if k and v:
                specs[k] = v

    for li in soup.select(".specification li, .technical-content li, .parameter li, .digital li, li"):
        text = li.get_text(" ", strip=True)
        if ":" in text and len(text) < 150:
            k, v = text.split(":", 1)
            k_clean = k.strip().lower()
            if k_clean and v.strip() and k_clean not in specs:
                specs[k_clean] = v.strip()

    # 4. Tách thương hiệu (brand)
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

    # 5. Chuẩn hóa từng trường theo DATA_SCHEMA.md
    chipset = get_spec_value(specs, ["chip xử lý", "vi xử lý", "cpu", "chipset", "chip"])

    ram_str = get_spec_value(specs, ["ram"])
    ram_gb = extract_number(ram_str)
    if ram_gb == "":
        m_ram = re.search(r"\b(\d+)\s*GB\s*/\s*\d+\s*(?:GB|TB)\b", model_name_clean, re.I)
        if not m_ram:
            m_ram = re.search(r"\bRAM\s*(\d+)\s*GB\b", model_name_clean, re.I)
        if m_ram:
            ram_gb = int(m_ram.group(1))

    rom_str = get_spec_value(specs, ["bộ nhớ trong", "dung lượng lưu trữ", "rom", "dung lượng"])
    storage_gb = parse_storage(rom_str)
    if storage_gb == "":
        m_rom = re.search(r"\b\d+\s*GB\s*/\s*(\d+\s*(?:GB|TB))\b", model_name_clean, re.I)
        if not m_rom:
            m_rom = re.search(r"\b(64|128|256|512)\s*GB\b|\b(1|2)\s*TB\b", model_name_clean, re.I)
        if m_rom:
            storage_gb = parse_storage(m_rom.group(0))

    # Màn hình
    man_hinh_tong = get_spec_value(specs, ["màn hình", "kích thước màn hình", "màn hình rộng"])
    cong_nghe_mh = get_spec_value(specs, ["công nghệ màn hình", "loại màn hình"]) or man_hinh_tong
    do_phan_giai_mh = get_spec_value(specs, ["độ phân giải"]) or man_hinh_tong

    screen_type = parse_screen_type(cong_nghe_mh)
    res_w, res_h = parse_resolution(do_phan_giai_mh)
    screen_size = extract_number(man_hinh_tong, is_float=True)

    hz_str = get_spec_value(specs, ["tần số quét"]) or man_hinh_tong
    hz_match = re.search(r"(\d{2,3})\s*Hz", hz_str, re.I)
    refresh_rate = int(hz_match.group(1)) if hz_match else ""

    # Camera
    cam_sau_str = get_spec_value(specs, ["camera sau", "camera chính"])
    cam_truoc_str = get_spec_value(specs, ["camera trước", "camera selfie"])
    tinh_nang_cam = get_spec_value(specs, ["tính năng camera", "quay phim"]) + " " + cam_sau_str
    rear_camera_mp = extract_number(cam_sau_str)
    front_camera_mp = extract_number(cam_truoc_str)
    has_ois = 1 if ("chống rung quang học" in tinh_nang_cam.lower() or "ois" in tinh_nang_cam.lower()) else (0 if cam_sau_str else "")

    # Pin & Sạc
    pin_str = get_spec_value(specs, ["dung lượng pin", "pin"])
    sac_str = get_spec_value(specs, ["công nghệ sạc", "hỗ trợ sạc", "sạc nhanh", "sạc"]) or pin_str
    m_pin = re.search(r"(\d{4,5})\s*mAh", pin_str, re.I)
    battery_mah = int(m_pin.group(1)) if m_pin else extract_number(pin_str)

    m_sac = re.search(r"(\d{2,3})\s*W", sac_str, re.I)
    charging_watt = int(m_sac.group(1)) if m_sac else ""

    # Kết nối 5G 
    mang_di_dong = get_spec_value(specs, ["mạng di động", "hỗ trợ 5g", "kết nối"])
    text_5g_check = f"{model_name_clean} {mang_di_dong}".lower()
    if "5g" in text_5g_check:
        has_5g = 1
    elif any(k in mang_di_dong.lower() for k in ["4g", "3g", "2g", "không hỗ trợ"]):
        has_5g = 0
    else:
        has_5g = ""

    is_foldable = 1 if any(w in model_name_clean.lower() for w in ["fold", "flip", "gập"]) else 0
    os_name = parse_os(get_spec_value(specs, ["hệ điều hành"]))

    # Thời điểm ra mắt
    thoi_diem_ra_mat = get_spec_value(specs, ["thời điểm ra mắt", "năm ra mắt", "ngày ra mắt"])
    yr_match = re.search(r"(202\d)", thoi_diem_ra_mat)
    release_year = int(yr_match.group(1)) if yr_match else ""

    # 6. Tạo định danh canonical
    base_name = re.sub(r"\b\d+\s*(GB|TB)(/\d+\s*(GB|TB))?\b", "", model_name_clean, flags=re.I).strip()
    family_slug = to_slug(f"{brand}-{base_name}" if not base_name.lower().startswith(brand.lower()) else base_name)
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
        "collected_at": TODAY_STR,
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
    if not os.path.exists(INPUT_CSV):
        print(f"Không tìm thấy file danh sách URL: {INPUT_CSV}")
        return

    os.makedirs("data/raw/viettelstore", exist_ok=True)
    os.makedirs("data/interim", exist_ok=True)

    with open(INPUT_CSV, "r", encoding="utf-8-sig") as f:
        rows_in = list(csv.DictReader(f))

    rows_to_crawl = rows_in
    print(f"Đọc từ: {INPUT_CSV}")
    print(f"Bắt đầu cào {len(rows_to_crawl)} sản phẩm Viettel Store...")

    interim_results = []
    raw_results = []
    seen_offers = set()
    failed_urls = []
    duplicate_rows = []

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
        print(f"[{idx}/{len(rows_to_crawl)}] Đang xử lý: {url}")
        interim_row, raw_row, status = parse_product_page(url)

        if status == "network_error":
            stats["loi_mang"] += 1
            failed_urls.append(r)
        elif status == "http_error":
            stats["loi_http"] += 1
        elif status == "no_price" or interim_row is None:
            stats["khong_co_gia"] += 1
        elif interim_row["offer_id"] in seen_offers:
            stats["trung_id"] += 1
            duplicate_rows.append({
                "offer_id": interim_row["offer_id"],
                "model_name": interim_row["model_name"],
                "ram_gb": interim_row["ram_gb"],
                "storage_gb": interim_row["storage_gb"],
                "sale_price_vnd": interim_row["sale_price_vnd"],
                "url": url,
            })
            print(f"  -> Bỏ qua (Trùng offer_id: {interim_row['offer_id']})")
        else:
            seen_offers.add(interim_row["offer_id"])
            interim_results.append(interim_row)
            raw_results.append(raw_row)
            stats["hop_le"] += 1
            print(f"  => OK: {interim_row['model_name']} | Giá: {interim_row['sale_price_vnd']:,}đ | RAM/ROM: {interim_row['ram_gb']}/{interim_row['storage_gb']}GB | Chip: {interim_row['chipset']}")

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

    if duplicate_rows:
        with open(DUP_OUT_CSV, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=["offer_id", "model_name", "ram_gb", "storage_gb", "sale_price_vnd", "url"])
            writer.writeheader()
            writer.writerows(duplicate_rows)

    elapsed_min = round((time.time() - start_time) / 60, 2)

    print(f"\nHoàn tất! Đã lưu {len(interim_results)} dòng hợp lệ vào {INTERIM_OUT_CSV}")
    print("\n" + "=" * 45)
    print("BẢNG TỔNG KẾT VIETTEL STORE (CHO SOURCE_LOG)")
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