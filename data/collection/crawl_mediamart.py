# Cào điện thoại từ MediaMart
# Chạy: uv run python data\collection\crawl_mediamart.py 25   (số 0 = cào hết)
# robots.txt chỉ chặn /register /login /admin /user (kiểm tra 2026-12-10)
import html as htmllib
import json
import os
import pathlib
import re
import sys
import time
import unicodedata
from datetime import date

import requests
from bs4 import BeautifulSoup

if __package__:
    from .crawler_template import save_interim
else:
    from crawler_template import save_interim
from smartprice.config import COLUMNS, FEATURES

TODAY = os.environ.get("CRAWL_DATE") or date.today().isoformat()  # CRAWL_DATE=YYYY-MM-DD: doc lai raw da luu
RAW = pathlib.Path("data/raw/mediamart") / TODAY
HEADERS = {"User-Agent": "Mozilla/5.0 (SmartPrice student project)"}
DELAY = 2.5

SITEMAPS = [
    "https://mediamart.vn/sitemap_product_ph.xml",
    "https://mediamart.vn/sitemap_product_pm.xml",
    "https://mediamart.vn/sitemap_product_pl.xml",
]

# từ chỉ màu (không dấu) để cắt khỏi cuối tên máy
COLORS = {
    "den", "trang", "xanh", "tim", "vang", "hong", "bac", "xam", "do", "cam", "nau", "be", "kem",
    "duong", "la", "ngoc", "reu", "mong", "ket", "bang", "thanh", "titan", "sa", "mac", "tu", "nhien",
    "black", "white", "blue", "green", "gold", "silver", "gray", "grey", "purple", "pink", "red",
    "graphite", "phantom", "violet", "mint", "cream", "lavender", "yellow", "orange", "dm",
}

ANDROID_NAMES = r"android|one ui|miui|hyperos|coloros|funtouch|origin|realme ui|magicos|xos|hios"


def find(pattern, text):
    if text is None:
        text = ""
    m = re.search(pattern, text, re.I)
    if m:
        return m.group(1)
    return None


def max_mp(text):
    """Camera sau: lấy độ phân giải CAO NHẤT trong các ống kính (thường là camera chính)."""
    nums = re.findall(r"(\d+(?:[.,]\d+)?)\s*(?:\([^)]*\))?\s*(?:MP?(?![a-z])|\+)", text or "", re.I)
    vals = [float(n.replace(",", ".")) for n in nums]
    vals = [v for v in vals if 0 < v <= 250]
    if not vals:
        return None
    best = max(vals)
    return str(int(best)) if best.is_integer() else str(best)


def to_gb(text):
    """Đổi dung lượng về GB: "1 TB" -> 1024, "512 MB" -> 0.5."""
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


def slugify(text):
    text = (text or "").replace("đ", "d").replace("Đ", "D")
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    text = text.lower()
    text = re.sub(r"[^a-z0-9]+", "-", text)
    return text.strip("-")


def is_model_code(word):
    """Mã máy như cph2847, sma515, rmx2185, v2027, a185g."""
    pattern = r"sm|cph\d+|sma?\d+\w*|rmx\d+|v\d{4}\w*|[a-z]\d{3}[a-z]{1,2}"
    return re.fullmatch(pattern, word) is not None


def is_ram_word(word):
    # giữ lại 3g/4g/5g vì đó là mạng (A18 4G khác A18 5G)
    if re.fullmatch(r"\d+(gb|tb)", word):
        return True
    if re.fullmatch(r"\d+g", word) and word not in ("3g", "4g", "5g"):
        return True
    return False


def model_slug(name, brand):
    """Tạo model_family_id từ tên: bỏ RAM/ROM, màu, mã máy.
    "Samsung Galaxy A18 4G A185G (6+128G) Đen" -> "samsung-galaxy-a18-4g"."""
    name = re.sub(r"^\s*(điện thoại|dtdd)(\s+di động)?\s+", "", name, flags=re.I)
    name = name.split("(")[0]
    name = name.split(" - ")[0]
    name = re.split(r"\s\d+\s*(?:GB?)?\s*\+", name, maxsplit=1, flags=re.I)[0]  # cắt "8GB+256GB ..."
    # cắt "128GB Xanh"; chỉ cắt ở dung lượng thật để không cắt nhầm "4G"/"5G"
    name = re.split(r"\s(?:16|32|64|128|256|512)\s*GB?\b|\s[12]\s*TB?\b", name, maxsplit=1, flags=re.I)[0]

    words = []
    for w in slugify(name).split("-"):
        if w == "" or is_model_code(w) or is_ram_word(w):
            continue
        words.append(w)

    while len(words) > 0 and words[-1] in COLORS:
        words.pop()

    slug = "-".join(words)

    # thêm tên hãng ở đầu nếu thiếu: "iphone-16" -> "apple-iphone-16"
    brand_slug = slugify(brand)
    if brand_slug and not slug.startswith(brand_slug):
        slug = brand_slug + "-" + slug
    return slug


def get_product(soup):
    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(tag.string or "{}")
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict) and data.get("@type") == "Product":
            return data
    return None


def detect_os(os_text, brand):
    if re.search(r"ios", os_text, re.I) or (brand or "").lower() == "apple":
        return "iOS"
    if re.search(ANDROID_NAMES, os_text, re.I):
        return "Android"
    if os_text == "":
        return None
    return os_text


def load_urls():
    path = RAW / "phone_urls.txt"
    if path.exists():
        return path.read_text(encoding="utf-8").split()

    urls = set()
    for sitemap in SITEMAPS:
        r = requests.get(sitemap, headers=HEADERS, timeout=30)
        r.raise_for_status()
        for u in re.findall(r"<loc>\s*(.*?)\s*</loc>", r.text):
            if "/smartphones/" in u:
                urls.add(u)
        time.sleep(DELAY)

    urls = sorted(urls)
    path.write_text("\n".join(urls), encoding="utf-8")
    return urls


def download_page(url):
    """Trả về (html, lý do lỗi). Trang đã tải thì đọc lại từ raw; trang 404 được đánh dấu để bỏ qua lần sau."""
    slug = url.rstrip("/").split("/")[-1]
    html_file = RAW / (slug + ".html")
    gone_file = RAW / (slug + ".404")

    if gone_file.exists():
        return None, "404 (SP đã gỡ nhưng còn trong sitemap)"
    if html_file.exists():
        return html_file.read_text(encoding="utf-8"), None

    try:
        r = requests.get(url, headers=HEADERS, timeout=30)
        r.raise_for_status()
    except requests.RequestException as e:
        time.sleep(DELAY)
        status = getattr(e.response, "status_code", None)
        if status == 404:
            gone_file.write_text("", encoding="utf-8")
            return None, "404 (SP đã gỡ nhưng còn trong sitemap)"
        return None, "lỗi mạng: " + str(e)

    html_file.write_text(r.text, encoding="utf-8")
    time.sleep(DELAY)
    return r.text, None


def read_spec_table(soup, product):
    # bảng thông số dạng <li data-attr="RAM">6 GB</li>, bổ sung thêm từ additionalProperty của ld+json
    specs = {}
    for li in soup.select("li[data-attr]"):
        label = li["data-attr"].strip()
        value = li.get_text(" ", strip=True)
        if label not in specs:
            specs[label] = []
        specs[label].append(value)

    for p in product.get("additionalProperty") or []:
        label = (p.get("name") or "").strip()
        value = htmllib.unescape(str(p.get("value") or "")).strip()
        if label and value and label not in specs:
            specs[label] = [value]
    return specs


def extract_offer(url, html):
    soup = BeautifulSoup(html, "html.parser")
    page_text = soup.get_text(" ", strip=True)

    # không có ld+json Product = không còn giá (giá khác trên trang là của SP gợi ý)
    product = get_product(soup)
    if product is None:
        return None, "không có giá (hết hàng/ngừng bán)"

    offers = product.get("offers")
    if isinstance(offers, list):
        if len(offers) > 0:
            offers = offers[0]
        else:
            offers = None
    if offers is None:
        offers = {}

    # loại hàng hết / ngừng bán
    availability = str(offers.get("availability", ""))
    if "OutOfStock" in availability or "Discontinued" in availability:
        return None, "hết hàng (ld+json)"
    if re.search(r"ngừng kinh doanh|hết hàng", page_text, re.I):
        return None, "hết hàng / ngừng kinh doanh"
    if soup.select_one(".pdetail-status .out-of-stock"):
        return None, "không sẵn hàng (pdetail-status)"

    try:
        price = int(float(offers.get("price")))
    except (TypeError, ValueError):
        return None, "không có giá"
    if price <= 0:
        return None, "giá <= 0"

    specs = read_spec_table(soup, product)
    if len(specs) == 0:
        return None, "không có bảng thông số"

    def spec(*labels):
        # mỗi trang đặt tên nhãn hơi khác, lấy nhãn đầu tiên có
        for label in labels:
            if specs.get(label):
                return " ".join(specs[label])
        return None

    name = htmllib.unescape(product.get("name") or "")
    if re.search(r"\bcũ\b|like new|trưng bày", name, re.I):
        return None, "máy cũ / trưng bày"

    brand = product.get("brand")
    if isinstance(brand, dict):
        brand = brand.get("name")
    brand = (brand or "").strip() or None

    # bỏ máy phổ thông (RAM < 1GB)
    ram = to_gb(spec("RAM"))
    storage = to_gb(spec("Bộ nhớ", "Bộ nhớ trong"))
    if ram is not None and ram < 1:
        return None, "máy phổ thông (RAM < 1GB)"

    # family = model; variant = model + RAM + ROM
    family = model_slug(name, brand)
    parts = [family]
    if ram is not None:
        parts.append(str(ram))
    if storage is not None:
        parts.append(str(storage))
    variant = "-".join(parts)

    m = re.search(r"(\d+)\s*[x×]\s*(\d+)", spec("Độ phân giải") or "")
    if m:
        a, b = int(m.group(1)), int(m.group(2))
        res_w, res_h = min(a, b), max(a, b)
    else:
        res_w, res_h = None, None

    screen_size = find(r"(\d+(?:[.,]\d+)?)", spec("Màn hình", "Kích thước màn hình"))
    if screen_size:
        screen_size = screen_size.replace(",", ".")

    rear_text = spec("Camera sau")
    rear = max_mp(rear_text)
    front = find(r"(\d+(?:[.,]\d+)?)\s*MP", spec("Camera trước"))

    # OIS: thấy chữ OIS thì = 1, không thấy thì để trống (không đoán là 0)
    camera_all = (rear_text or "") + " " + (spec("Chụp ảnh nâng cao") or "") + " " + (spec("Quay phim") or "")
    if re.search(r"OIS|chống rung quang học", camera_all, re.I):
        has_ois = 1
    else:
        has_ois = None

    network = spec("Mạng di động", "Hỗ trợ mạng", "Kết nối mạng")
    support_5g = spec("Hỗ Trợ 5G", "Hỗ trợ 5G")
    if support_5g:
        has_5g = 0 if re.search(r"không", support_5g, re.I) else 1
    elif network:
        has_5g = 1 if "5G" in network.upper() else 0
    elif re.search(r"\b5G\b", name, re.I):
        has_5g = 1
    elif re.search(r"\b4G\b", name, re.I):
        has_5g = 0
    else:
        has_5g = None

    # sạc: bảng thông số trước, không có thì tìm trong bài mô tả
    charge = find(r"(\d{2,3})\s*W", spec("Công suất sạc", "Sạc nhanh", "Hỗ trợ sạc tối đa"))
    if charge is None:
        charge = find(r"sạc\s+(?:siêu\s+)?nhanh\s+(?:lên đến\s+|tối đa\s+)?(\d{2,3})\s*W\b", page_text)

    battery = find(r"(?<![\d.,])(\d{1,2}\.\d{3}|\d{4,5})(?![\d.,])\s*mAh", spec("Dung lượng pin"))
    if battery:
        battery = battery.replace(".", "")

    row = dict.fromkeys(COLUMNS)
    row["offer_id"] = "mediamart__" + variant
    row["model_family_id"] = family
    row["variant_id"] = variant
    row["model_name"] = name
    row["brand"] = brand
    row["chipset"] = spec("CPU", "Chip xử lý (CPU)")
    row["ram_gb"] = ram
    row["storage_gb"] = storage
    row["screen_size"] = screen_size
    row["screen_type"] = spec("Công nghệ màn hình")
    row["resolution_width"] = res_w
    row["resolution_height"] = res_h
    row["refresh_rate"] = find(r"(\d{2,3})", spec("Tần số quét"))
    row["rear_camera_mp"] = rear
    row["front_camera_mp"] = front
    row["battery_mah"] = battery
    row["charging_watt"] = charge
    row["has_5g"] = has_5g
    row["has_ois"] = has_ois
    row["is_foldable"] = 1 if re.search(r"fold|flip", name, re.I) else 0
    row["os"] = detect_os(spec("Hệ điều hành") or "", brand)
    row["release_year"] = find(r"(20\d{2})", spec("Thời điểm ra mắt", "Năm ra mắt"))
    row["retailer"] = "mediamart"
    row["collected_at"] = TODAY
    row["source_url"] = url
    row["sale_price_vnd"] = price

    # bỏ dòng có quá ít thông số
    filled = 0
    for col in FEATURES:
        if row[col] not in (None, ""):
            filled += 1
    if filled < 8:
        return None, "thiếu thông số"
    return row, None


def print_summary(rows, skipped, duplicates):
    print(f"\nhợp lệ: {len(rows)} | trùng màu đã gộp: {duplicates} | bỏ qua: {len(skipped)}")

    reasons = {}
    for url, why in skipped:
        key = why.split(":")[0]
        reasons[key] = reasons.get(key, 0) + 1
    for why in sorted(reasons, key=reasons.get, reverse=True):
        print(f"  {reasons[why]:4d}  {why}")

    if len(rows) > 0:
        print("\nmissing theo cột:")
        for col in FEATURES:
            missing = 0
            for r in rows:
                if r[col] in (None, ""):
                    missing += 1
            if missing > 0:
                print(f"  {col}: {missing / len(rows):.1%}")


def main():
    n = 25
    if len(sys.argv) > 1:
        n = int(sys.argv[1])

    RAW.mkdir(parents=True, exist_ok=True)

    # bỏ máy cũ, trưng bày, hàng demo (DM)
    urls = load_urls()
    kept = []
    for u in urls:
        if not re.search(r"-cu$|-cu-|like-new|trung-bay|-dm-?$|-dm-", u):
            kept.append(u)
    urls = kept

    # chạy thử: lấy n URL rải đều trong danh sách
    if n > 0:
        step = max(1, len(urls) // n)
        urls = urls[::step][:n]
    print("số URL sẽ cào:", len(urls))

    best = {}
    skipped = []
    duplicates = 0

    for i, url in enumerate(urls, 1):
        slug = url.rstrip("/").split("/")[-1]
        progress = f"[{i}/{len(urls)}] {slug}"

        html, error = download_page(url)
        if error:
            skipped.append((url, error))
            print(f"{progress}: BỎ - {error}")
            continue

        row, why = extract_offer(url, html)
        if row is None:
            skipped.append((url, why))
            print(f"{progress}: BỎ - {why}")
            continue

        # cùng variant khác màu -> giữ giá thấp nhất
        vid = row["variant_id"]
        if vid in best:
            duplicates += 1
            if row["sale_price_vnd"] < best[vid]["sale_price_vnd"]:
                best[vid] = row
            print(f"{progress}: trùng màu -> {vid}")
        else:
            best[vid] = row
            print(f"{progress}: OK -> {vid}")

    rows = list(best.values())
    print_summary(rows, skipped, duplicates)

    lines = []
    for url, why in skipped:
        lines.append(url + "\t" + why)
    (RAW / "skipped.txt").write_text("\n".join(lines), encoding="utf-8")

    if n == 0:
        out_name = "mediamart"
    else:
        out_name = "mediamart_sample"
    print("đã lưu:", save_interim(rows, out_name))


if __name__ == "__main__":
    main()
