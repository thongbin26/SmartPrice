"""
Crawler mẫu hợp lệ cho Di Động Việt (TV4 - SmartPrice) - Hỗ trợ chế độ chạy tiếp (Resume).
Tuân thủ robots.txt: chỉ đọc sitemap.xml và trang sản phẩm công khai; không gọi /api, /search, /dchannel.
Không vượt chặn/CAPTCHA, có delay giữa các request.
Tự động xuất 3 file:
  1. data/raw/didongviet/didongviet_YYYY-MM-DD.jsonl
  2. data/interim/didongviet.csv
  3. data/collection/source_log_tv4.csv
"""
import csv
import json
import re
import sys
import time
import unicodedata
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from smartprice.config import COLUMNS

# --- CẤU HÌNH ---
RETAILER_NAME = "Di Động Việt"
RETAILER_SLUG = "didongviet"
SITEMAP_INDEX_URL = "https://didongviet.vn/sitemap.xml"
TARGET_ROWS = 300          # 134 (FPT Shop) + ~270-300 (Di Động Việt) >= 400 dòng
REQUEST_DELAY = 1.0        # Giây nghỉ giữa mỗi request
TIMEOUT = 15

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "vi-VN,vi;q=0.9,en;q=0.8",
}

KNOWN_BRANDS = [
    "Apple", "iPhone", "Samsung", "Xiaomi", "Redmi", "POCO", "OPPO", "vivo",
    "realme", "HONOR", "Nokia", "Tecno", "Infinix", "TCL", "Masstel", "ZTE",
    "Nubia", "Nothing", "Asus", "Sony", "Motorola", "Huawei", "Benco", "Itel",
]

PHONE_KEYWORDS = [
    "iphone", "samsung", "galaxy", "xiaomi", "redmi", "poco", "oppo", "vivo",
    "realme", "honor", "tecno", "nubia", "nokia", "infinix", "dien-thoai",
    "nothing-phone", "motorola", "zte",
]

EXCLUDE_KEYWORDS = [
    "/dchannel", "/api", "/search", "/cart", "/checkout", "/account",
    "cu-dep", "likenew", "may-cu", "99-", "-cu.", "-cu-", "da-qua-su-dung",
    "op-lung", "cuong-luc", "mieng-dan", "bao-da", "cu-sac", "cap-sac",
    "sac-du-phong", "pin-du-phong", "tai-nghe", "airpods", "buds", "loa-",
    "apple-watch", "galaxy-watch", "dong-ho", "watch", "ipad", "galaxy-tab",
    "may-tinh-bang", "macbook", "laptop", "imac", "mac-mini", "ban-phim",
    "chuot-", "but-", "pencil", "airtag", "phu-kien", "tivi", "man-hinh",
]


def slugify(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"[^a-zA-Z0-9]+", "-", text.lower()).strip("-")
    return text


def load_existing_interim(retailer_slug: str) -> tuple[list[dict], set[str], set[str]]:
    path = ROOT / "data" / "interim" / f"{retailer_slug}.csv"
    if not path.exists() or path.stat().st_size == 0:
        return [], set(), set()

    rows, seen_variants, seen_urls = [], set(), set()
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            clean_row = {col: r.get(col, "") for col in COLUMNS}
            rows.append(clean_row)
            if clean_row.get("variant_id"):
                seen_variants.add(clean_row["variant_id"])
            if clean_row.get("source_url"):
                seen_urls.add(clean_row["source_url"])

    print(f"[RESUME] Đã tải {len(rows)} dòng cũ từ {path}.")
    return rows, seen_variants, seen_urls


def fetch_xml_locs(session: requests.Session, url: str) -> list[str]:
    try:
        resp = session.get(url, headers=HEADERS, timeout=TIMEOUT)
    except requests.RequestException as e:
        print(f"[WARN] Lỗi kết nối khi tải {url}: {e}")
        return []
    if resp.status_code != 200:
        print(f"[WARN] HTTP {resp.status_code} khi tải {url}")
        return []
    try:
        root = ET.fromstring(resp.content)
    except ET.ParseError as e:
        print(f"[WARN] Không đọc được XML tại {url}: {e}")
        return []
    return [elem.text.strip() for elem in root.iter() if elem.tag.endswith("loc") and elem.text]


def is_candidate_phone_url(url: str) -> bool:
    u = url.lower()
    if "?" in u or "/dchannel/" in u:
        return False
    if any(ex in u for ex in EXCLUDE_KEYWORDS):
        return False
    if not any(kw in u for kw in PHONE_KEYWORDS):
        return False
    # Bỏ URL trang chủ hoặc danh mục quá ngắn
    path = u.replace("https://didongviet.vn/", "").strip("/")
    return len(path) > 8


def get_phone_urls_from_sitemap(session: requests.Session) -> list[str]:
    print(f"[INFO] Đang đọc sitemap chính: {SITEMAP_INDEX_URL}")
    top_locs = fetch_xml_locs(session, SITEMAP_INDEX_URL)
    phone_urls = []

    sub_sitemaps = [u for u in top_locs if u.endswith(".xml") and "/dchannel/" not in u]
    if sub_sitemaps:
        prioritized = [u for u in sub_sitemaps if "product" in u.lower()]
        target_sitemaps = prioritized if prioritized else sub_sitemaps
        for sm in target_sitemaps:
            time.sleep(0.5)
            locs = fetch_xml_locs(session, sm)
            for u in locs:
                if is_candidate_phone_url(u):
                    phone_urls.append(u)
            if len(phone_urls) >= TARGET_ROWS * 4:
                break
    else:
        phone_urls = [u for u in top_locs if is_candidate_phone_url(u)]

    unique_urls = list(dict.fromkeys(phone_urls))
    print(f"[INFO] Tìm thấy {len(unique_urls)} URL smartphone ứng viên tại Di Động Việt.")
    return unique_urls


def extract_json_ld_product(soup: BeautifulSoup) -> dict:
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or "")
        except Exception:
            continue
        items = data if isinstance(data, list) else [data]
        for item in items:
            if isinstance(item, dict) and item.get("@type") == "Product":
                return item
    return {}


def parse_brand(name: str, json_ld: dict) -> str:
    brand_obj = json_ld.get("brand")
    if isinstance(brand_obj, dict) and brand_obj.get("name"):
        b = brand_obj["name"].strip()
        return "Apple" if b.lower() == "iphone" else b
    if isinstance(brand_obj, str) and brand_obj.strip():
        return "Apple" if brand_obj.lower() == "iphone" else brand_obj.strip()

    lower_name = name.lower()
    for b in KNOWN_BRANDS:
        if b.lower() in lower_name:
            return "Apple" if b.lower() == "iphone" else b
    return ""


def parse_ram_storage(text: str) -> tuple[str, str]:
    ram, storage = "", ""

    m = re.search(r"\b(\d{1,2})\s*GB\s*[/\-|]\s*(\d{2,4})\s*(GB|TB)\b", text, re.I)
    if m:
        ram = m.group(1)
        val = int(m.group(2))
        storage = str(val * 1024 if m.group(3).upper() == "TB" else val)
        return ram, storage

    m_tb = re.search(r"\b([12])\s*TB\b", text, re.I)
    if m_tb:
        storage = str(int(m_tb.group(1)) * 1024)
    else:
        m_gb = re.findall(r"\b(32|64|128|256|512)\s*GB\b", text, re.I)
        if m_gb:
            storage = m_gb[-1]

    m_ram = re.search(r"RAM[:\s]*(\d{1,2})\s*GB", text, re.I)
    if m_ram:
        ram = m_ram.group(1)

    return ram, storage


def parse_price(json_ld: dict, page_text: str) -> str:
    offers = json_ld.get("offers")
    candidates = [offers] if isinstance(offers, dict) else (offers if isinstance(offers, list) else [])

    for off in candidates:
        if not isinstance(off, dict):
            continue
        price = off.get("price") or off.get("lowPrice")
        if price is not None:
            digits = re.sub(r"[^\d]", "", str(price))
            if digits and int(digits) > 100_000:
                return digits

    m = re.search(r"(\d{1,2}\.\d{3}\.\d{3})\s*[₫đ]", page_text)
    if m:
        return m.group(1).replace(".", "")
    return ""


def parse_specs_from_text(full_text: str, name: str, brand: str) -> dict:
    specs = {
        "chipset": "",
        "screen_size": "",
        "screen_type": "",
        "resolution_width": "",
        "resolution_height": "",
        "refresh_rate": "",
        "rear_camera_mp": "",
        "front_camera_mp": "",
        "battery_mah": "",
        "charging_watt": "",
        "has_5g": "1" if re.search(r"\b5G\b", name + " " + full_text) else "",
        "has_ois": "1" if re.search(r"\bOIS\b|chống rung quang học", full_text, re.I) else "",
        "is_foldable": "1" if re.search(r"\b(fold|flip|gập)\b", name, re.I) else "0",
        "os": "iOS" if brand == "Apple" else ("Android" if brand else ""),
        "release_year": "",
    }

    m_screen = re.search(r"(\d\.\d{1,2})\s*inch", full_text, re.I)
    if m_screen:
        specs["screen_size"] = m_screen.group(1)

    for stype in ["Dynamic AMOLED", "Super AMOLED", "LTPO OLED", "AMOLED", "OLED", "IPS LCD", "LCD"]:
        if stype.lower() in full_text.lower():
            specs["screen_type"] = stype
            break

    m_res = re.search(r"(\d{3,4})\s*[x×]\s*(\d{3,4})\s*(?:pixel|px)?", full_text, re.I)
    if m_res:
        a, b = int(m_res.group(1)), int(m_res.group(2))
        specs["resolution_width"] = str(min(a, b))
        specs["resolution_height"] = str(max(a, b))

    m_hz = re.search(r"\b(60|90|120|144|165)\s*Hz\b", full_text, re.I)
    if m_hz:
        specs["refresh_rate"] = m_hz.group(1)

    m_bat = re.search(r"\b([3-9]\d{3})\s*mAh\b", full_text, re.I)
    if m_bat:
        specs["battery_mah"] = m_bat.group(1)

    m_chg = re.search(r"sạc[^\d]{0,20}(\d{2,3})\s*W\b", full_text, re.I)
    if m_chg:
        specs["charging_watt"] = m_chg.group(1)

    m_rear = re.search(r"camera\s*(?:sau|chính)[^\d]{0,25}(\d{2,3})\s*MP", full_text, re.I)
    if m_rear:
        specs["rear_camera_mp"] = m_rear.group(1)

    m_front = re.search(r"camera\s*(?:trước|selfie)[^\d]{0,25}(\d{1,2})\s*MP", full_text, re.I)
    if m_front:
        specs["front_camera_mp"] = m_front.group(1)

    m_chip = re.search(
        r"(Apple A\d{2}(?:\s*Pro|\s*Bionic)?|Snapdragon\s+[A-Za-z0-9\s\+]+?|Dimensity\s+\d+[A-Za-z\s\+]*|Exynos\s+\d+|Helio\s+[A-Za-z0-9]+|Unisoc\s+[A-Za-z0-9]+)",
        full_text,
        re.I,
    )
    if m_chip:
        specs["chipset"] = re.sub(r"\s+", " ", m_chip.group(1)).strip()[:40]

    return specs


def clean_model_family(name: str) -> str:
    cleaned = re.sub(r"điện thoại|chính hãng|vn/a|\(vn/a\)", "", name, flags=re.I)
    cleaned = re.sub(r"\b\d{1,2}\s*GB\s*[/\-|]\s*\d{2,4}\s*(?:GB|TB)\b", "", cleaned, flags=re.I)
    cleaned = re.sub(r"\b(4|6|8|12|16|24|32|64|128|256|512)\s*GB\b|\b[12]\s*TB\b", "", cleaned, flags=re.I)
    cleaned = re.sub(r"\b5G\b|\b4G\b", "", cleaned, flags=re.I)
    return slugify(cleaned)


def collect_offers() -> tuple[list[dict], dict]:
    session = requests.Session()
    today_str = datetime.now().strftime("%Y-%m-%d")

    rows, seen_variants, seen_urls = load_existing_interim(RETAILER_SLUG)
    urls = get_phone_urls_from_sitemap(session)
    issues = []

    raw_dir = ROOT / "data" / "raw" / RETAILER_SLUG
    raw_dir.mkdir(parents=True, exist_ok=True)
    raw_file = raw_dir / f"{RETAILER_SLUG}_{today_str}.jsonl"

    if len(rows) >= TARGET_ROWS:
        print(f"[INFO] Đã có sẵn {len(rows)}/{TARGET_ROWS} dòng.")
    else:
        with raw_file.open("a", encoding="utf-8") as raw_out:
            for url in urls:
                if len(rows) >= TARGET_ROWS:
                    break
                if url in seen_urls:
                    continue

                time.sleep(REQUEST_DELAY)
                try:
                    resp = session.get(url, headers=HEADERS, timeout=TIMEOUT)
                except requests.RequestException as e:
                    issues.append(f"RequestError: {type(e).__name__}")
                    continue

                if resp.status_code in (403, 429):
                    issues.append(f"Stopped at HTTP {resp.status_code}")
                    print(f"[STOP] Bị giới hạn truy cập (HTTP {resp.status_code}) tại {url}. Dừng ngay.")
                    break
                if resp.status_code != 200:
                    continue

                soup = BeautifulSoup(resp.text, "html.parser")
                json_ld = extract_json_ld_product(soup)
                h1 = soup.find("h1")
                model_name = (json_ld.get("name") or (h1.get_text(" ", strip=True) if h1 else "")).strip()
                if not model_name:
                    continue

                # Loại bỏ máy cũ nếu lọt qua bộ lọc URL
                if re.search(r"\b(cũ|likenew|like new|99%|đã kích hoạt)\b", model_name, re.I):
                    seen_urls.add(url)
                    continue

                page_text = soup.get_text(" ", strip=True)
                sale_price = parse_price(json_ld, page_text)
                if not sale_price:
                    continue

                brand = parse_brand(model_name, json_ld)
                if not brand:
                    continue

                ram_gb, storage_gb = parse_ram_storage(model_name + " " + page_text[:3000])
                family_id = clean_model_family(model_name)
                if not family_id:
                    continue

                suffix_parts = [p for p in [ram_gb, storage_gb] if p]
                variant_id = f"{family_id}-{'-'.join(suffix_parts)}" if suffix_parts else family_id

                if variant_id in seen_variants:
                    seen_urls.add(url)
                    continue
                seen_variants.add(variant_id)
                seen_urls.add(url)

                specs = parse_specs_from_text(page_text, model_name, brand)

                raw_out.write(json.dumps({
                    "collected_at": today_str,
                    "source_url": url,
                    "model_name": model_name,
                    "price": sale_price,
                    "json_ld": json_ld,
                }, ensure_ascii=False) + "\n")

                row = {col: "" for col in COLUMNS}
                row.update({
                    "offer_id": f"{RETAILER_SLUG}__{variant_id}",
                    "model_family_id": family_id,
                    "variant_id": variant_id,
                    "model_name": model_name,
                    "brand": brand,
                    "ram_gb": ram_gb,
                    "storage_gb": storage_gb,
                    "retailer": RETAILER_NAME,
                    "collected_at": today_str,
                    "source_url": url,
                    "sale_price_vnd": sale_price,
                    **specs,
                })
                rows.append(row)
                print(f"[{len(rows)}/{TARGET_ROWS}] OK: {row['offer_id']} | {sale_price} VND")

        print(f"[DONE] Đã lưu raw tại: {raw_file}")

    missing_summary = []
    if rows:
        total = len(rows)
        for col in COLUMNS:
            miss = sum(1 for r in rows if not str(r.get(col, "")).strip())
            if miss > 0:
                missing_summary.append(f"{col}:{round(miss / total * 100)}%")

    stats = {
        "retailer": RETAILER_NAME,
        "source_url": SITEMAP_INDEX_URL,
        "checked_on": today_str,
        "permission_status": "allowed_via_sitemap",
        "method": "requests+bs4+jsonld",
        "products_found": len(urls),
        "unique_variants": len(seen_variants),
        "valid_rows": len(rows),
        "missing_notes": "; ".join(missing_summary[:8]) if missing_summary else "none",
        "issues": "; ".join(sorted(set(issues))) if issues else "none",
        "owner": "TV4",
    }
    return rows, stats


def save_interim(rows: list[dict], retailer_slug: str) -> Path:
    if not rows:
        raise ValueError("No data collected; do not create misleading output.")
    path = ROOT / "data" / "interim" / f"{retailer_slug}.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    return path


def append_source_log(stats: dict) -> Path:
    log_path = ROOT / "data" / "collection" / "source_log_tv4.csv"
    fieldnames = [
        "retailer", "source_url", "checked_on", "permission_status",
        "method", "products_found", "unique_variants", "valid_rows",
        "missing_notes", "issues", "owner",
    ]
    file_exists = log_path.exists() and log_path.stat().st_size > 0
    with log_path.open("a", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        if not file_exists:
            writer.writeheader()
        writer.writerow(stats)
    return log_path


if __name__ == "__main__":
    collected, log_stats = collect_offers()
    log_path = append_source_log(log_stats)
    print(f"[LOGGED] Đã ghi báo cáo khảo sát vào: {log_path}")

    if collected:
        out_path = save_interim(collected, RETAILER_SLUG)
        print(f"[SAVED] Hiện có tổng cộng {len(collected)} dòng hợp lệ tại: {out_path}")
    else:
        print("[WARN] Không thu được dòng hợp lệ nào. Kiểm tra log và cấu trúc HTML của trang.")