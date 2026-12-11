"""
CÀO DỮ LIỆU ĐIỆN THOẠI TỪ MEDIAMART (mediamart.vn)
==================================================

Cách chạy (đứng ở thư mục gốc SmartPrice):
    uv run python data\\collection\\crawl_mediamart.py 25    -> chạy thử 25 URL
    uv run python data\\collection\\crawl_mediamart.py 0     -> chạy hết

Chương trình làm 4 bước:
    BƯỚC 1. Lấy danh sách URL điện thoại từ sitemap (file XML liệt kê mọi trang của web).
    BƯỚC 2. Tải từng trang HTML về máy (lưu vào data/raw để không phải tải lại).
    BƯỚC 3. Đọc trang HTML -> lấy giá + thông số -> tạo 1 dòng dữ liệu (dict).
    BƯỚC 4. Gộp các dòng trùng (cùng máy, khác màu) rồi ghi ra data/interim/mediamart.csv.

Kiểm tra quyền thu thập (ngày 2026-12-10):
    robots.txt chỉ chặn /register /login /admin /user -> trang /smartphones/ được phép cào.
    Mỗi lần tải nghỉ 2.5 giây để không làm phiền máy chủ.
"""

import html as htmllib      # đổi "&#x2B;" thành "+"
import json                 # đọc dữ liệu JSON
import os                   # đọc biến môi trường CRAWL_DATE
import pathlib              # làm việc với đường dẫn file
import re                   # biểu thức chính quy (regex) để tìm chữ/số trong văn bản
import sys                  # đọc tham số dòng lệnh (số 25 hoặc 0)
import time                 # time.sleep() để nghỉ giữa các lần tải
import unicodedata          # bỏ dấu tiếng Việt
from datetime import date

import requests                     # tải trang web
from bs4 import BeautifulSoup       # phân tích HTML

from crawler_template import save_interim          # hàm ghi CSV có sẵn của nhóm
from smartprice.config import COLUMNS, FEATURES    # danh sách cột chuẩn của nhóm


# ============================================================
# CẤU HÌNH
# ============================================================
# Đặt CRAWL_DATE=2026-12-10 để đọc lại raw đã lưu của ngày đó (không tải lại)
TODAY = os.environ.get("CRAWL_DATE") or date.today().isoformat()   # ví dụ "2026-12-10"
RAW = pathlib.Path("data/raw/mediamart") / TODAY       # thư mục lưu HTML gốc
HEADERS = {"User-Agent": "Mozilla/5.0 (SmartPrice student project)"}  # giới thiệu mình là ai
DELAY = 2.5                                            # số giây nghỉ giữa 2 lần tải

SITEMAPS = [
    "https://mediamart.vn/sitemap_product_ph.xml",
    "https://mediamart.vn/sitemap_product_pm.xml",
    "https://mediamart.vn/sitemap_product_pl.xml",
]

# Từ chỉ màu sắc (đã bỏ dấu). Dùng để cắt tên màu ở cuối tên máy,
# vì "iPhone 16 Đen" và "iPhone 16 Hồng" là CÙNG một cấu hình.
COLORS = {
    "den", "trang", "xanh", "tim", "vang", "hong", "bac", "xam", "do", "cam", "nau", "be", "kem",
    "duong", "la", "ngoc", "reu", "mong", "ket", "bang", "thanh", "titan", "sa", "mac", "tu", "nhien",
    "black", "white", "blue", "green", "gold", "silver", "gray", "grey", "purple", "pink", "red",
    "graphite", "phantom", "violet", "mint", "cream", "lavender", "yellow", "orange", "dm",
}

# Hệ điều hành của các hãng Android thường mang tên riêng (One UI của Samsung, HyperOS của Xiaomi...)
ANDROID_NAMES = r"android|one ui|miui|hyperos|coloros|funtouch|origin|realme ui|magicos|xos|hios"


# ============================================================
# HÀM PHỤ (dùng nhiều lần)
# ============================================================
def find(pattern, text):
    """Tìm theo regex, trả về phần nằm trong dấu ngoặc ( ) đầu tiên. Không thấy thì trả về None.

    Ví dụ: find(r"(\\d+)\\s*mAh", "Pin 5000 mAh") -> "5000"
    """
    if text is None:
        text = ""
    m = re.search(pattern, text, re.I)      # re.I = không phân biệt hoa/thường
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


def to_gb(text):
    """Đổi dung lượng về đơn vị GB.

    Ví dụ: "6 GB" -> 6 ; "1 TB" -> 1024 ; "512 MB" -> 0.5 ; "abc" -> None
    """
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*(MB|GB|TB)", text or "", re.I)
    if not m:
        return None
    number = float(m.group(1).replace(",", "."))
    unit = m.group(2).upper()
    if unit == "MB":
        number = number / 1024
    elif unit == "TB":
        number = number * 1024
    if number == int(number):      # 6.0 -> 6 cho gọn
        return int(number)
    return round(number, 4)


def slugify(text):
    """Đổi chữ thành dạng slug: không dấu, chữ thường, nối bằng gạch ngang.

    Ví dụ: "Điện thoại OPPO A6" -> "dien-thoai-oppo-a6"
    """
    text = (text or "").replace("đ", "d").replace("Đ", "D")
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()   # bỏ dấu
    text = text.lower()
    text = re.sub(r"[^a-z0-9]+", "-", text)    # ký tự không phải chữ/số -> "-"
    return text.strip("-")


def is_model_code(word):
    """Từ này có phải mã máy (không cần trong tên) không?

    Ví dụ mã máy: "cph2847" (Oppo), "sm" và "sma515" (Samsung), "rmx2185" (Realme),
                  "v2027" (Vivo), "a185g" / "s947b" (Samsung: 1 chữ + 3 số + 1-2 chữ)
    """
    pattern = r"sm|cph\d+|sma?\d+\w*|rmx\d+|v\d{4}\w*|[a-z]\d{3}[a-z]{1,2}"
    return re.fullmatch(pattern, word) is not None


def is_ram_word(word):
    """Từ này có phải dung lượng RAM sót lại trong tên không? ("4gb", "8g")
    Chú ý: KHÔNG bỏ "3g", "4g", "5g" vì đó là mạng di động (Galaxy A18 4G khác A18 5G).
    """
    if re.fullmatch(r"\d+(gb|tb)", word):
        return True
    if re.fullmatch(r"\d+g", word) and word not in ("3g", "4g", "5g"):
        return True
    return False


def model_slug(name, brand):
    """Tạo mã model (model_family_id) từ tên sản phẩm: bỏ RAM/ROM, màu, mã máy.

    Ví dụ: "Samsung Galaxy A18 4G A185G (6+128G) Đen"           -> "samsung-galaxy-a18-4g"
           "Điện thoại di động OPPO A6 8GB+256GB CPH2817 Xanh"   -> "oppo-a6"
           "Apple iPhone 18 Pro Max 256GB Đỏ Burgundy DM"         -> "apple-iphone-18-pro-max"
    """
    # 1) bỏ chữ "Điện thoại (di động)" ở đầu
    name = re.sub(r"^\s*(điện thoại|dtdd)(\s+di động)?\s+", "", name, flags=re.I)

    # 2) cắt bỏ phần sau "(" và sau " - "       ví dụ "(6+128G) Đen", "- Màu xanh"
    name = name.split("(")[0]
    name = name.split(" - ")[0]

    # 3) cắt bỏ phần "RAM+ROM ..."              ví dụ "8GB+256GB CPH2817", "8+128"
    name = re.split(r"\s\d+\s*(?:GB?)?\s*\+", name, maxsplit=1, flags=re.I)[0]

    # 4) cắt bỏ phần "ROM màu..."               ví dụ "128GB Xanh", "1TB Bạc"
    #    chỉ cắt ở số dung lượng thật (16..512 GB, 1-2 TB) để không cắt nhầm "4G"/"5G"
    name = re.split(r"\s(?:16|32|64|128|256|512)\s*GB?\b|\s[12]\s*TB?\b", name, maxsplit=1, flags=re.I)[0]

    # 5) tách thành từng từ, bỏ mã máy và RAM sót lại
    words = []
    for w in slugify(name).split("-"):
        if w == "" or is_model_code(w) or is_ram_word(w):
            continue
        words.append(w)

    # 6) bỏ các từ chỉ màu ở cuối
    while len(words) > 0 and words[-1] in COLORS:
        words.pop()

    slug = "-".join(words)

    # 7) thêm tên hãng ở đầu nếu chưa có    ví dụ "iphone-16" -> "apple-iphone-16"
    brand_slug = slugify(brand)
    if brand_slug and not slug.startswith(brand_slug):
        slug = brand_slug + "-" + slug
    return slug


def get_product(soup):
    """Tìm khối JSON "Product" (chuẩn schema.org) trong trang. Khối này chứa tên, hãng và giá."""
    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(tag.string or "{}")
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict) and data.get("@type") == "Product":
            return data
    return None


def detect_os(os_text, brand):
    """Chuẩn hóa hệ điều hành về "iOS" hoặc "Android". Ví dụ "One UI 9" -> "Android"."""
    if re.search(r"ios", os_text, re.I) or (brand or "").lower() == "apple":
        return "iOS"
    if re.search(ANDROID_NAMES, os_text, re.I):
        return "Android"
    if os_text == "":
        return None
    return os_text


# ============================================================
# BƯỚC 1: LẤY DANH SÁCH URL TỪ SITEMAP
# ============================================================
def load_urls():
    """Đọc sitemap, giữ URL có "/smartphones/". Lưu ra file để lần sau khỏi tải lại sitemap."""
    path = RAW / "phone_urls.txt"
    if path.exists():
        return path.read_text(encoding="utf-8").split()

    urls = set()      # set để tự loại URL trùng
    for sitemap in SITEMAPS:
        r = requests.get(sitemap, headers=HEADERS, timeout=30)
        r.raise_for_status()                        # báo lỗi nếu tải thất bại
        # mỗi URL trong sitemap nằm giữa <loc> và </loc>
        for u in re.findall(r"<loc>\s*(.*?)\s*</loc>", r.text):
            if "/smartphones/" in u:
                urls.add(u)
        time.sleep(DELAY)

    urls = sorted(urls)
    path.write_text("\n".join(urls), encoding="utf-8")
    return urls


# ============================================================
# BƯỚC 2: TẢI TRANG (có lưu lại)
# ============================================================
def download_page(url):
    """Trả về (html, lý_do_lỗi). Thành công thì lý_do_lỗi = None.

    - Trang đã tải trước đó: đọc lại từ file, không gọi web.
    - Trang lỗi 404 (đã bị gỡ): tạo file đánh dấu .404 để lần sau bỏ qua luôn.
    """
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


# ============================================================
# BƯỚC 3: ĐỌC 1 TRANG -> 1 DÒNG DỮ LIỆU
# ============================================================
def read_spec_table(soup, product):
    """Đọc bảng thông số thành dict: nhãn -> danh sách giá trị.

    Trên MediaMart mỗi thông số có dạng:  <li data-attr="RAM">6 GB</li>
    Kết quả ví dụ: {"RAM": ["6 GB"], "Bộ nhớ": ["128 GB"], "Chụp ảnh nâng cao": ["Xóa phông", "OIS", ...]}
    """
    specs = {}
    for li in soup.select("li[data-attr]"):
        label = li["data-attr"].strip()
        value = li.get_text(" ", strip=True)
        if label not in specs:
            specs[label] = []
        specs[label].append(value)

    # Trong JSON "Product" còn có danh sách additionalProperty, đôi khi chứa nhãn bảng HTML không có
    for p in product.get("additionalProperty") or []:
        label = (p.get("name") or "").strip()
        value = htmllib.unescape(str(p.get("value") or "")).strip()
        if label and value and label not in specs:
            specs[label] = [value]
    return specs


def extract_offer(url, html):
    """Đọc 1 trang sản phẩm. Trả về (row, None) nếu hợp lệ, hoặc (None, lý_do_bỏ)."""
    soup = BeautifulSoup(html, "html.parser")
    page_text = soup.get_text(" ", strip=True)

    # ---- 3.1 Lấy khối Product. Trang không có khối này = máy không còn giá (hết hàng/ngừng bán).
    #          (Các số tiền khác trên trang là giá của sản phẩm gợi ý, KHÔNG được lấy.)
    product = get_product(soup)
    if product is None:
        return None, "không có giá (hết hàng/ngừng bán)"

    # ---- 3.2 Lấy giá và kiểm tra còn hàng
    offers = product.get("offers")
    if isinstance(offers, list):
        if len(offers) > 0:
            offers = offers[0]
        else:
            offers = None
    if offers is None:
        offers = {}

    availability = str(offers.get("availability", ""))
    if "OutOfStock" in availability or "Discontinued" in availability:
        return None, "hết hàng (ld+json)"
    if re.search(r"ngừng kinh doanh|hết hàng", page_text, re.I):
        return None, "hết hàng / ngừng kinh doanh"
    # Khối trạng thái của CHÍNH sản phẩm (không phải sản phẩm gợi ý): "Không sẵn hàng"
    if soup.select_one(".pdetail-status .out-of-stock"):
        return None, "không sẵn hàng (pdetail-status)"

    try:
        price = int(float(offers.get("price")))
    except (TypeError, ValueError):
        return None, "không có giá"
    if price <= 0:
        return None, "giá <= 0"

    # ---- 3.3 Đọc bảng thông số
    specs = read_spec_table(soup, product)
    if len(specs) == 0:
        return None, "không có bảng thông số"

    def spec(*labels):
        """Lấy giá trị theo nhãn. Có thể đưa nhiều nhãn (mỗi trang đặt tên hơi khác), lấy nhãn đầu tiên có."""
        for label in labels:
            if specs.get(label):
                return " ".join(specs[label])
        return None

    # ---- 3.4 Tên, hãng; loại máy cũ
    name = htmllib.unescape(product.get("name") or "")
    if re.search(r"\bcũ\b|like new|trưng bày", name, re.I):
        return None, "máy cũ / trưng bày"

    brand = product.get("brand")
    if isinstance(brand, dict):
        brand = brand.get("name")
    brand = (brand or "").strip() or None

    # ---- 3.5 RAM / bộ nhớ; loại máy "cục gạch" (RAM < 1GB)
    ram = to_gb(spec("RAM"))
    storage = to_gb(spec("Bộ nhớ", "Bộ nhớ trong"))
    if ram is not None and ram < 1:
        return None, "máy phổ thông (RAM < 1GB)"

    # ---- 3.6 Mã định danh: family = model ; variant = model + RAM + ROM
    family = model_slug(name, brand)
    parts = [family]
    if ram is not None:
        parts.append(str(ram))
    if storage is not None:
        parts.append(str(storage))
    variant = "-".join(parts)                  # ví dụ "samsung-galaxy-a18-4g-6-128"

    # ---- 3.7 Màn hình: độ phân giải "720 x 1600 Pixels" -> rộng 720, cao 1600 (số nhỏ là chiều rộng)
    m = re.search(r"(\d+)\s*[x×]\s*(\d+)", spec("Độ phân giải") or "")
    if m:
        a, b = int(m.group(1)), int(m.group(2))
        res_w, res_h = min(a, b), max(a, b)
    else:
        res_w, res_h = None, None

    screen_size = find(r"(\d+(?:[.,]\d+)?)", spec("Màn hình", "Kích thước màn hình"))   # '6.7"' -> "6.7"
    if screen_size:
        screen_size = screen_size.replace(",", ".")

    # ---- 3.8 Camera: "Chính 50 MP & Phụ 5MP" -> camera chính = 50
    rear_text = spec("Camera sau")
    rear = max_mp(rear_text)
    front = find(r"(\d+(?:[.,]\d+)?)\s*MP", spec("Camera trước"))

    # Chống rung quang học: có chữ "OIS" thì = 1, không thấy thì để trống (không tự đoán là 0)
    camera_all = (rear_text or "") + " " + (spec("Chụp ảnh nâng cao") or "") + " " + (spec("Quay phim") or "")
    if re.search(r"OIS|chống rung quang học", camera_all, re.I):
        has_ois = 1
    else:
        has_ois = None

    # ---- 3.9 Có 5G không? Mỗi trang ghi một kiểu, thử lần lượt
    network = spec("Mạng di động", "Hỗ trợ mạng", "Kết nối mạng")    # ví dụ "4G" hoặc "2G, 3G, 4G, 5G"
    support_5g = spec("Hỗ Trợ 5G", "Hỗ trợ 5G")                      # ví dụ "Có" / "Có hỗ trợ 5G"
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

    # ---- 3.10 Sạc: tìm trong bảng, không có thì tìm câu "sạc nhanh 25W" trong bài mô tả
    charge = find(r"(\d{2,3})\s*W", spec("Công suất sạc", "Sạc nhanh", "Hỗ trợ sạc tối đa"))
    if charge is None:
        charge = find(r"sạc\s+(?:siêu\s+)?nhanh\s+(?:lên đến\s+|tối đa\s+)?(\d{2,3})\s*W\b", page_text)

    # ---- 3.11 Pin: "5.000 mAh" -> "5000"
    battery = find(r"(?<![\d.,])(\d{1,2}\.\d{3}|\d{4,5})(?![\d.,])\s*mAh", spec("Dung lượng pin"))   # "3.1490" sai -> trống
    if battery:
        battery = battery.replace(".", "")

    # ---- 3.12 Ghép thành 1 dòng theo đúng các cột chuẩn của nhóm
    row = dict.fromkeys(COLUMNS)               # tạo dict với mọi cột = None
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
    row["refresh_rate"] = find(r"(\d{2,3})", spec("Tần số quét"))    # "90 Hz" hoặc "120" -> số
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

    # ---- 3.13 Bỏ dòng có quá ít thông số (cần ít nhất 8 cột feature có giá trị)
    filled = 0
    for col in FEATURES:
        if row[col] not in (None, ""):
            filled += 1
    if filled < 8:
        return None, "thiếu thông số"
    return row, None


# ============================================================
# BƯỚC 4: CHƯƠNG TRÌNH CHÍNH
# ============================================================
def print_summary(rows, skipped, duplicates):
    """In thống kê để điền vào source_log."""
    print(f"\nhợp lệ: {len(rows)} | trùng màu đã gộp: {duplicates} | bỏ qua: {len(skipped)}")

    # đếm số URL bị bỏ theo từng lý do
    reasons = {}
    for url, why in skipped:
        key = why.split(":")[0]
        reasons[key] = reasons.get(key, 0) + 1
    for why in sorted(reasons, key=reasons.get, reverse=True):
        print(f"  {reasons[why]:4d}  {why}")

    # tỷ lệ thiếu (missing) của từng cột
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
    # số URL muốn cào: mặc định 25; gõ 0 để cào hết
    n = 25
    if len(sys.argv) > 1:
        n = int(sys.argv[1])

    RAW.mkdir(parents=True, exist_ok=True)

    # BƯỚC 1
    urls = load_urls()
    kept = []
    for u in urls:
        if not re.search(r"-cu$|-cu-|like-new|trung-bay|-dm-?$|-dm-", u):   # bỏ máy cũ, trưng bày (DM = demo)
            kept.append(u)
    urls = kept

    # chạy thử: lấy n URL rải đều trong danh sách
    if n > 0:
        step = max(1, len(urls) // n)
        urls = urls[::step][:n]
    print("số URL sẽ cào:", len(urls))

    best = {}          # variant_id -> dòng dữ liệu (mỗi cấu hình chỉ giữ 1 dòng)
    skipped = []       # danh sách (url, lý do bỏ)
    duplicates = 0

    for i, url in enumerate(urls, 1):
        slug = url.rstrip("/").split("/")[-1]
        progress = f"[{i}/{len(urls)}] {slug}"

        # BƯỚC 2
        html, error = download_page(url)
        if error:
            skipped.append((url, error))
            print(f"{progress}: BỎ - {error}")
            continue

        # BƯỚC 3
        row, why = extract_offer(url, html)
        if row is None:
            skipped.append((url, why))
            print(f"{progress}: BỎ - {why}")
            continue

        # Gộp trùng: cùng variant_id (khác màu) -> giữ giá thấp nhất
        vid = row["variant_id"]
        if vid in best:
            duplicates += 1
            if row["sale_price_vnd"] < best[vid]["sale_price_vnd"]:
                best[vid] = row
            print(f"{progress}: trùng màu -> {vid}")
        else:
            best[vid] = row
            print(f"{progress}: OK -> {vid}")

    # BƯỚC 4: thống kê + ghi file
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
