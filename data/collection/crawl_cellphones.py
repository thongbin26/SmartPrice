# Cào điện thoại từ CellphoneS
# Chạy: uv run python data\collection\crawl_cellphones.py 60   (số 0 = cào hết)
# Cần có file product-sitemap*.xml trong data/raw/cellphones/<ngày hôm nay>/
import glob
import json
import os
import pathlib
import re
import sys
import time
from datetime import date

import requests
from bs4 import BeautifulSoup

if __package__:
    from .crawler_template import save_interim
else:
    from crawler_template import save_interim
from smartprice.config import COLUMNS, FEATURES

TODAY = os.environ.get("CRAWL_DATE") or date.today().isoformat()  # CRAWL_DATE=YYYY-MM-DD: doc lai raw da luu
RAW = pathlib.Path("data/raw/cellphones") / TODAY
HEADERS = {"User-Agent": "Mozilla/5.0 (SmartPrice student project)"}
DELAY = 2.5

# những từ trong URL cho biết là máy cũ, đã kích hoạt hoặc máy tính bảng
USED_WORDS = {"cu", "da", "kich", "hoat", "dkh", "dbh", "doi", "bao", "hanh", "xuoc", "can",
              "trung", "bay", "dep", "likenew", "bhdt", "non", "tab", "ipad"}


def find(pattern, text):
    m = re.search(pattern, text or "", re.I)
    if m:
        return m.group(1)
    return None


def max_mp(text):
    """Camera sau: lấy độ phân giải CAO NHẤT trong các ống kính (thường là camera chính).
    Ổn định hơn tìm chữ "chính"/"góc rộng" vì mỗi trang ghi nhãn trước/sau con số khác nhau:
    "50MP OIS (Chính) + 8MP", "200MP (góc rộng) + 10MP (tele)", "Siêu rộng 50MP Góc rộng 200 MP"."""
    nums = re.findall(r"(\d+(?:[.,]\d+)?)\s*(?:\([^)]*\))?\s*(?:MP?(?![a-z])|\+)", text or "", re.I)   # "108M" (trang ghi thiếu P) cũng nhận
    vals = [float(n.replace(",", ".")) for n in nums]
    vals = [v for v in vals if 0 < v <= 250]
    if not vals:
        return None
    best = max(vals)
    return str(int(best)) if best.is_integer() else str(best)


def refresh_from_text(text):
    """Tần số quét màn hình: bỏ các số Hz của PWM / chống nháy / lấy mẫu cảm ứng (vd 3840Hz, 300Hz)."""
    for m in re.finditer(r"(\d+)\s*Hz", text or "", re.I):
        before = text[max(0, m.start() - 30):m.start()].lower()
        if re.search(r"pwm|nháy|lấy mẫu|cảm ứng", before):
            continue
        if 30 <= int(m.group(1)) <= 240:
            return m.group(1)
    return None


def to_gb(text):
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*(MB|GB|TB)", text or "", re.I)
    if not m:
        return None
    number = float(m.group(1).replace(",", "."))
    unit = m.group(2).upper()
    if unit == "MB":
        number = number / 1024
    elif unit == "TB":
        number = number * 1024
    if number == int(number):
        return int(number)
    return round(number, 4)


def page_text(soup):
    parts = []
    for s in soup.find_all(string=True):
        if s.parent.name not in ("script", "style") and s.strip():
            parts.append(s.strip())
    return " ".join(parts)


def get_slug(url):
    slug = url.rstrip("/").split("/")[-1]
    slug = re.sub(r"\.html$", "", slug)
    slug = re.sub(r"^dien-thoai-", "", slug)  # bỏ đầu "dien-thoai-" cho giống slug Hoàng Hà
    return slug


def get_urls():
    urls = []
    for f in sorted(glob.glob(str(RAW / "product-sitemap*.xml"))):
        text = pathlib.Path(f).read_text(encoding="utf-8")
        urls += re.findall(r"<loc>(.*?)</loc>", text)

    result = []
    for url in dict.fromkeys(urls):
        # chỉ lấy link điện thoại và iPhone
        if not re.fullmatch(r"https://cellphones\.com\.vn/(dien-thoai|iphone)-[a-z0-9-]+\.html", url):
            continue
        slug = get_slug(url)
        if set(slug.split("-")) & USED_WORDS:
            continue
        if re.search(r"-\d{5}$", slug):  # trang theo màu
            continue
        if slug.startswith("iphone-"):
            if not re.match(r"iphone-(1[1-9]|2\d|se|air|duo)(-|$)", slug):
                continue
            if re.search(r"case|cover|glass|cap|sac|op-lung|dan|kinh|combo|spigen|esr|old|cty|lock", slug):
                continue
        result.append(url)
    return result


def get_product(soup):
    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(tag.string or "{}")
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict):
            data = [data]
        if isinstance(data, list):
            for item in data:
                if isinstance(item, dict) and item.get("@type") == "Product":
                    return item
    return None


def extract_offer(url, html):
    soup = BeautifulSoup(html, "html.parser")

    prod = get_product(soup)
    if prod is None:
        return None, "không có ld+json Product"

    offers = prod.get("offers")
    if isinstance(offers, list):
        offers = offers[0] if offers else None
    if offers is None:
        offers = {}
    try:
        price = float(offers.get("price") or 0)
    except ValueError:
        price = 0
    if re.search(r"OutOfStock|Discontinued|SoldOut", str(offers.get("availability", ""))):
        return None, "hết hàng/ngừng bán"
    if re.search(r"PreOrder|BackOrder", str(offers.get("availability", ""))):
        return None, "đặt trước (chưa bán, giá có cọc)"
    if price <= 0:
        return None, "không có giá"
    if "NewCondition" not in str(offers.get("itemCondition", "NewCondition")):
        return None, "không phải hàng mới"

    # chỉ đọc đúng bảng thông số của sản phẩm
    table = soup.select_one("table[class*=TechnicalInfo_technical-info]")
    if table is None:
        return None, "không có bảng thông số"
    specs = {}
    for tr in table.find_all("tr"):
        cells = [c.get_text(" ", strip=True) for c in tr.find_all(["th", "td"])]
        if len(cells) >= 2:
            specs.setdefault(cells[0], cells[1])

    slug = get_slug(url)
    family = re.sub(r"(-\d+gb)?-\d+(gb|tb)$", "", slug)

    screen = specs.get("Công nghệ màn hình", "") + " " + specs.get("Tính năng màn hình", "") + " " + specs.get("Độ phân giải màn hình", "")
    m = re.search(r"(\d{3,4})\s*[x×]\s*(\d{3,4})", specs.get("Độ phân giải màn hình", "") + " " + screen)
    if m:
        res_w, res_h = sorted(map(int, m.groups()))
    else:
        res_w, res_h = None, None

    cam = specs.get("Camera sau", "")
    rear = max_mp(cam)
    front = find(r"(\d+)\s*MP", specs.get("Camera trước", ""))
    if rear == "0":
        rear = None
    if front == "0":
        front = None

    battery = find(r"(\d[\d.,]*)\s*mAh", specs.get("Pin", ""))
    if battery:
        battery = re.sub(r"[.,]", "", battery)

    charge = find(r"sạc\s+(?:siêu\s+)?nhanh\s+(?:[\w-]+\s+){0,3}?(\d{2,3})\s*W\b", page_text(soup))

    chip = re.sub(r"\(.*?\)", "", specs.get("Chipset", "")).strip()
    if chip == "":
        chip = None

    screen_size = find(r"(\d+(?:[.,]\d+)?)", specs.get("Kích thước màn hình"))
    if screen_size:
        screen_size = screen_size.replace(",", ".")

    network = specs.get("Hỗ trợ mạng")
    has_5g = None
    if network is not None:
        has_5g = int("5G" in network)

    has_ois = None
    if "OIS" in cam.upper():
        has_ois = 1

    os_name = re.sub(r"\s*[（(].*?[）)]", "", specs.get("Hệ điều hành khi ra mắt", ""))
    if os_name == "":
        os_name = None

    # nếu ld+json không có brand thì lấy từ đầu slug
    brand = prod.get("brand")
    if isinstance(brand, dict):
        brand = brand.get("name")
    if not brand:
        first_word = slug.split("-")[0]
        if first_word == "iphone":
            brand = "Apple"
        else:
            brand = first_word.title()

    row = dict.fromkeys(COLUMNS)
    row["offer_id"] = "cellphones__" + slug
    row["model_family_id"] = family
    row["variant_id"] = slug
    row["model_name"] = prod.get("name")
    row["brand"] = brand
    row["chipset"] = chip
    row["ram_gb"] = to_gb(specs.get("Dung lượng RAM"))
    row["storage_gb"] = to_gb(specs.get("Bộ nhớ trong"))
    row["screen_size"] = screen_size
    row["screen_type"] = specs.get("Công nghệ màn hình")
    row["resolution_width"] = res_w
    row["resolution_height"] = res_h
    row["refresh_rate"] = refresh_from_text(screen)
    row["rear_camera_mp"] = rear
    row["front_camera_mp"] = front
    row["battery_mah"] = battery
    row["charging_watt"] = charge
    row["has_5g"] = has_5g
    row["has_ois"] = has_ois
    row["is_foldable"] = int(bool(re.search(r"fold|flip", slug)))
    row["os"] = os_name
    row["release_year"] = find(r"(\d{4})", specs.get("Thời điểm ra mắt"))
    row["retailer"] = "cellphones"
    row["collected_at"] = TODAY
    row["source_url"] = url
    row["sale_price_vnd"] = int(price)

    # bỏ dòng có quá ít thông số
    so_cot_co_du_lieu = 0
    for col in FEATURES:
        if row[col] not in (None, ""):
            so_cot_co_du_lieu += 1
    if so_cot_co_du_lieu < 8:
        return None, "thiếu thông số"
    return row, None


def main():
    n = 25
    if len(sys.argv) > 1:
        n = int(sys.argv[1])

    urls = get_urls()
    print("URL sau khi lọc:", len(urls))
    if n > 0:
        step = max(1, len(urls) // n)
        urls = urls[::step][:n]
    print("số URL sẽ cào:", len(urls))

    rows = []
    skipped = []
    for i, url in enumerate(urls, 1):
        slug = get_slug(url)
        raw_file = RAW / (slug + ".html")

        if raw_file.exists():
            html = raw_file.read_text(encoding="utf-8")
        else:
            try:
                r = requests.get(url, headers=HEADERS, timeout=30)
                r.raise_for_status()
            except requests.RequestException as e:
                skipped.append((url, "lỗi mạng: " + str(e)))
                time.sleep(DELAY)
                continue
            html = r.text
            raw_file.write_text(html, encoding="utf-8")
            time.sleep(DELAY)

        row, why = extract_offer(url, html)
        if row:
            rows.append(row)
            print(f"[{i}/{len(urls)}] {slug}: OK")
        else:
            skipped.append((url, why))
            print(f"[{i}/{len(urls)}] {slug}: BỎ - {why}")

    print(f"\nhợp lệ: {len(rows)} | bỏ qua: {len(skipped)}")
    for url, why in skipped:
        print("  -", url, "|", why)

    name = "cellphones"
    if n > 0:
        name = "cellphones_sample"
    print("đã lưu:", save_interim(rows, name))


if __name__ == "__main__":
    main()
