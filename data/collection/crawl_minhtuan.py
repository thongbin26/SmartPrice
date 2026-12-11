"""
CÀO DỮ LIỆU ĐIỆN THOẠI TỪ MINH TUẤN MOBILE (minhtuanmobile.com)
===============================================================

Cách chạy (đứng ở thư mục gốc SmartPrice):
    uv run python data\\collection\\crawl_minhtuan.py 25    -> chạy thử 25 URL
    uv run python data\\collection\\crawl_minhtuan.py 0     -> chạy hết

Chương trình làm 4 bước giống crawl_mediamart.py:
    BƯỚC 1. Lấy danh sách URL điện thoại từ sitemap.
    BƯỚC 2. Tải từng trang HTML về máy (lưu vào data/raw để không phải tải lại).
    BƯỚC 3. Đọc trang HTML -> lấy giá + thông số -> tạo 1 dòng dữ liệu.
    BƯỚC 4. Gộp dòng trùng rồi ghi ra data/interim/minhtuan.csv.

Kiểm tra quyền thu thập (ngày 2026-12-10):
    robots.txt chỉ chặn /cart/ /checkout/ /payment/ /account/... -> trang sản phẩm được phép cào.

3 điều ĐẶC BIỆT của trang này (đã kiểm tra bằng tay, xem giải thích trong code):
    1. Trường "availability" trong JSON KHÔNG đáng tin (máy đang bán vẫn ghi OutOfStock)
       -> dùng nhãn "Sản phẩm ngừng kinh doanh" hiển thị trên trang.
    2. Giá lấy từ ô giá hiển thị trên trang.
    3. Bảng thông số dùng CHUNG cho mọi phiên bản (bản 256GB vẫn ghi 128GB)
       -> RAM/ROM lấy từ TÊN sản phẩm.
"""

import os
import pathlib
import re
import sys
import time
from datetime import date

import requests
from bs4 import BeautifulSoup

# Dùng lại các hàm phụ đã viết trong crawl_mediamart.py.
# Quan trọng: 2 nguồn phải tạo mã model/variant theo CÙNG MỘT QUY TẮC (hàm model_slug)
# thì khi hợp nhất, cùng một máy ở 2 cửa hàng mới có cùng variant_id.
from crawl_mediamart import detect_os, find, get_product, max_mp, model_slug, to_gb
from crawler_template import save_interim
from smartprice.config import COLUMNS, FEATURES


# ============================================================
# CẤU HÌNH
# ============================================================
TODAY = os.environ.get("CRAWL_DATE") or date.today().isoformat()  # CRAWL_DATE=YYYY-MM-DD: doc lai raw da luu
RAW = pathlib.Path("data/raw/minhtuan") / TODAY
HEADERS = {"User-Agent": "Mozilla/5.0 (SmartPrice student project)"}
DELAY = 2.5

# Chỉ dùng sitemap hàng mới; bỏ sitemap-hang-cu-* (hàng cũ)
SITEMAPS = [
    "https://minhtuanmobile.com/sitemap-product-apple.xml",
    "https://minhtuanmobile.com/sitemap-product-other.xml",
]

# Sitemap trộn lẫn điện thoại, phụ kiện, laptop, đồng hồ...
# URL được giữ nếu có tên hãng điện thoại (PHONE_WORDS) VÀ không có từ phụ kiện (NOT_PHONE_WORDS).
PHONE_WORDS = [
    "/iphone-", "/samsung-galaxy-", "/galaxy-", "/xiaomi-", "/redmi-", "/poco-", "/oppo-", "/vivo-",
    "/realme-", "/honor-", "/nokia-", "/tecno-", "/infinix-", "/itel-", "/dien-thoai-", "/google-pixel",
    "/pixel-", "/nubia-", "/zte-", "/motorola-", "/moto-", "/nothing-phone", "/asus-rog-phone",
    "/oneplus-", "/tcl-", "/sony-xperia", "/huawei-",
]
NOT_PHONE_WORDS = [
    "op-lung", "cuong-luc", "dan-", "cap-", "sac", "tai-nghe", "tab-", "watch", "buds", "ipad",
    "ban-phim", "but-", "hop-", "/vi-", "bao-hanh", "mieng", "bao-da", "gia-do", "qua-su-dung", "-cu/",
    "cu-", "like-new", "fit", "band", "ring", "camera-", "kinh-", "loa-", "tui-", "airtag", "pencil",
    "magsafe", "chan-de", "op-", "day-",
]


def is_phone_url(url):
    """URL này có phải trang điện thoại không?"""
    if "?" in url:                       # robots.txt: không gọi URL có dấu ?
        return False
    has_phone_word = False
    for w in PHONE_WORDS:
        if w in url:
            has_phone_word = True
            break
    if not has_phone_word:
        return False
    for w in NOT_PHONE_WORDS:
        if w in url:
            return False
    return True


# ============================================================
# BƯỚC 1: LẤY DANH SÁCH URL TỪ SITEMAP
# ============================================================
def load_urls():
    path = RAW / "phone_urls.txt"
    if path.exists():
        return path.read_text(encoding="utf-8").split()

    urls = set()
    for sitemap in SITEMAPS:
        r = requests.get(sitemap, headers=HEADERS, timeout=30)
        r.raise_for_status()
        for u in re.findall(r"<loc>\s*(.*?)\s*</loc>", r.text):
            if is_phone_url(u):
                urls.add(u)
        time.sleep(DELAY)

    urls = sorted(urls)
    path.write_text("\n".join(urls), encoding="utf-8")
    return urls


# ============================================================
# BƯỚC 2: TẢI TRANG (có lưu lại)
# ============================================================
def download_page(url):
    """Trả về (html, lý_do_lỗi). Thành công thì lý_do_lỗi = None."""
    slug = url.rstrip("/").split("/")[-1]
    html_file = RAW / (slug + ".html")
    gone_file = RAW / (slug + ".404")

    if gone_file.exists():
        return None, "404 (SP đã gỡ)"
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
            return None, "404 (SP đã gỡ)"
        return None, "lỗi mạng: " + str(e)

    html_file.write_text(r.text, encoding="utf-8")
    time.sleep(DELAY)
    return r.text, None


# ============================================================
# BƯỚC 3: ĐỌC 1 TRANG -> 1 DÒNG DỮ LIỆU
# ============================================================
def read_spec_table(soup):
    """Đọc bảng thông số. Bảng có dạng:

        | Màn Hình                      |   <- hàng tiêu đề nhóm (1 ô, colspan=2)
        | Kích thước    | 6.7 inches    |   <- hàng nhãn | giá trị
        | Độ phân giải  | 2796 x 1290   |
        | Camera sau                    |
        | Độ phân giải  | Chính 48 MP   |   <- cùng nhãn "Độ phân giải" nhưng khác nhóm!

    Vì cùng một nhãn có thể xuất hiện ở nhiều nhóm, trả về 2 dict:
        by_section: (tên nhóm viết thường, nhãn) -> giá trị
        by_label:   nhãn -> giá trị (lần xuất hiện đầu tiên)
    """
    by_section = {}
    by_label = {}

    # tìm bảng có hàng tiêu đề nhóm (ô colspan=2)
    table = None
    for t in soup.find_all("table"):
        if t.find("td", attrs={"colspan": "2"}):
            table = t
            break
    if table is None:
        return by_section, by_label

    section = ""
    for tr in table.find_all("tr"):
        cells = tr.find_all("td")
        if len(cells) == 1:                                  # hàng tiêu đề nhóm
            section = cells[0].get_text(" ", strip=True)
        elif len(cells) >= 2:                                # hàng nhãn | giá trị
            label = cells[0].get_text(" ", strip=True)
            value = cells[1].get_text(" ", strip=True).replace("\xa0", " ")   # \xa0 = dấu cách đặc biệt
            by_section[(section.lower(), label)] = value
            if label not in by_label:
                by_label[label] = value
    return by_section, by_label


def get_shown_price(soup):
    """Lấy giá bán hiển thị trên trang. Ô giá có dạng "40,990,000đ 46,990,000đ":
    số đầu là giá bán, số sau là giá niêm yết bị gạch. Không thấy giá thì trả về None."""
    shown = ""
    for el in soup.select(".prodetail__price--buynow"):
        if el.get_text(strip=True):          # có nhiều ô, một số ô rỗng (ẩn) -> lấy ô đầu tiên có chữ
            shown = el.get_text(" ", strip=True)
            break
    m = re.search(r"(\d{1,3}(?:[.,]\d{3})+)\s*đ", shown)
    if not m:
        return None
    digits = re.sub(r"\D", "", m.group(1))   # bỏ mọi ký tự không phải số: "40,990,000" -> "40990000"
    return int(digits)


def get_ram_storage(name, spec):
    """Lấy RAM và bộ nhớ trong (GB). Ưu tiên lấy từ TÊN vì bảng thông số dùng chung cho mọi phiên bản.

    "Xiaomi Redmi Note 17 Pro 5G 6GB 256GB" -> 2 số: RAM = 6, ROM = 256
    "iPhone 17 512GB - Chính hãng VN"       -> 1 số: ROM = 512, RAM lấy từ bảng
    Tên không có số nào                     -> lấy cả 2 từ bảng
    """
    sizes = re.findall(r"(\d+)\s*(GB|TB)\b", name.split(" - ")[0], re.I)   # ví dụ [("6","GB"), ("256","GB")]
    if len(sizes) >= 2:
        ram = to_gb(sizes[0][0] + sizes[0][1])
        storage = to_gb(sizes[-1][0] + sizes[-1][1])
    elif len(sizes) == 1:
        ram = to_gb(spec.get("RAM"))
        storage = to_gb(sizes[0][0] + sizes[0][1])
    else:
        ram = to_gb(spec.get("RAM"))
        storage = to_gb(spec.get("Dung lượng lưu trữ") or spec.get("Bộ nhớ trong"))
    return ram, storage


def extract_offer(url, html):
    """Đọc 1 trang sản phẩm. Trả về (row, None) nếu hợp lệ, hoặc (None, lý_do_bỏ)."""
    soup = BeautifulSoup(html, "html.parser")

    # ---- 3.1 Khối JSON "Product" (tên, hãng)
    product = get_product(soup)
    if product is None:
        return None, "không có ld+json Product"

    # ---- 3.2 Còn bán không? Giá bao nhiêu?
    # KHÔNG dùng "availability" trong JSON (sai). Trang nào ngừng bán sẽ có khối .prodetail__price--stopsell
    if soup.select_one(".prodetail__price--stopsell"):
        return None, "ngừng kinh doanh"
    # Không có nút "Mua ngay" = chưa bán được (đặt trước / hết hàng)
    if not soup.select_one(".btn-pdetail-muangay"):
        return None, "không có nút Mua ngay (đặt trước / hết hàng)"
    price = get_shown_price(soup)
    if price is None:
        return None, "không có giá hiển thị"
    if price <= 0:
        return None, "giá <= 0"

    # ---- 3.3 Tên; loại sản phẩm không phải điện thoại / máy cũ
    name = (product.get("name") or "").strip()
    if re.search(r"ipad|watch|\btab\b|\bpad\b|buds|laptop|macbook", name, re.I):   # "\bpad\b": HONOR Pad, Redmi Pad
        return None, "không phải điện thoại"
    if re.search(r"\bcũ\b|like new|trưng bày|99%", name, re.I):
        return None, "máy cũ / trưng bày"

    # ---- 3.4 Bảng thông số
    by_section, spec = read_spec_table(soup)
    if len(spec) == 0:
        return None, "không có bảng thông số"

    def in_section(section, label):
        """Lấy giá trị của nhãn trong một nhóm. Ví dụ in_section("camera sau", "Độ phân giải")."""
        for (sec_name, lab), value in by_section.items():
            if section in sec_name and lab == label:
                return value
        return None

    brand = product.get("brand")
    if isinstance(brand, dict):
        brand = brand.get("name")
    brand = (brand or "").strip() or None

    # ---- 3.5 RAM / ROM; loại máy "cục gạch"
    ram, storage = get_ram_storage(name, spec)
    if ram is not None and ram < 1:
        return None, "máy phổ thông (RAM < 1GB)"

    # ---- 3.6 Mã định danh (cùng quy tắc với MediaMart)
    family = model_slug(name.split(" - ")[0], brand)      # bỏ đuôi "- Chính hãng VN A"
    parts = [family]
    if ram is not None:
        parts.append(str(ram))
    if storage is not None:
        parts.append(str(storage))
    variant = "-".join(parts)

    # ---- 3.7 Màn hình
    m = re.search(r"(\d{3,4})\s*[x×]\s*(\d{3,4})", in_section("màn hình", "Độ phân giải") or "")
    if m:
        a, b = int(m.group(1)), int(m.group(2))
        res_w, res_h = min(a, b), max(a, b)
    else:
        res_w, res_h = None, None

    # Bắt buộc có đơn vị inch/" (có trang ghi nhầm "Dài 166.89 mm" của thân máy vào ô này)
    screen_size = find(r"(\d+(?:[.,]\d+)?)\s*(?:inch|\"|”|'')", in_section("màn hình", "Kích thước"))
    if screen_size:
        screen_size = screen_size.replace(",", ".")

    # ---- 3.8 Camera
    rear_text = in_section("camera sau", "Độ phân giải")
    rear = max_mp(rear_text)
    front = find(r"(\d+(?:[.,]\d+)?)\s*MP", in_section("camera trước", "Độ phân giải"))

    # OIS: tìm trong mọi dòng của nhóm "Camera sau"
    camera_text = ""
    for (sec_name, lab), value in by_section.items():
        if "camera sau" in sec_name:
            camera_text += " " + value
    if re.search(r"\bOIS\b|chống rung quang học", camera_text, re.I):
        has_ois = 1
    else:
        has_ois = None

    # ---- 3.9 5G
    network = spec.get("Mạng di động")          # ví dụ "2G, 3G, 4G, 5G"
    if network:
        has_5g = 1 if "5G" in network.upper() else 0
    elif re.search(r"\b5G\b", name, re.I):
        has_5g = 1
    else:
        has_5g = None

    # ---- 3.10 Pin, chip
    # Dấu chấm chỉ hợp lệ khi tách đúng 3 chữ số ("5.000"); "3.1490" (trang ghi sai) -> bỏ trống
    battery = find(r"(?<![\d.,])(\d{1,2}\.\d{3}|\d{4,5})(?![\d.,])\s*mAh", spec.get("Dung lượng pin"))
    if battery:
        battery = battery.replace(".", "")

    chipset = spec.get("Chip xử lý (CPU)") or ""
    chipset = re.sub(r"[®™]", "", chipset).strip()          # "Snapdragon® 8" -> "Snapdragon 8"
    if chipset == "":
        chipset = None

    # ---- 3.11 Ghép thành 1 dòng
    row = dict.fromkeys(COLUMNS)
    row["offer_id"] = "minhtuan__" + variant
    row["model_family_id"] = family
    row["variant_id"] = variant
    row["model_name"] = name
    row["brand"] = brand
    row["chipset"] = chipset
    row["ram_gb"] = ram
    row["storage_gb"] = storage
    row["screen_size"] = screen_size
    row["screen_type"] = in_section("màn hình", "Công nghệ")
    row["resolution_width"] = res_w
    row["resolution_height"] = res_h
    row["refresh_rate"] = find(r"(\d{2,3})", spec.get("Tần số quét"))
    row["rear_camera_mp"] = rear
    row["front_camera_mp"] = front
    row["battery_mah"] = battery
    row["charging_watt"] = find(r"(\d{2,3})\s*W", spec.get("Hỗ trợ sạc tối đa"))   # "45W" -> "45"
    row["has_5g"] = has_5g
    row["has_ois"] = has_ois
    row["is_foldable"] = 1 if re.search(r"fold|flip", name, re.I) else 0
    row["os"] = detect_os(spec.get("Hệ điều hành") or "", brand)
    row["release_year"] = find(r"(20\d{2})", spec.get("Thời điểm ra mắt"))         # "09/2023" -> "2023"
    row["retailer"] = "minhtuan"
    row["collected_at"] = TODAY
    row["source_url"] = url
    row["sale_price_vnd"] = price

    # ---- 3.12 Cần ít nhất 8 cột feature có giá trị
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
    print(f"\nhợp lệ: {len(rows)} | trùng đã gộp: {duplicates} | bỏ qua: {len(skipped)}")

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

    # BƯỚC 1
    urls = load_urls()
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

        vid = row["variant_id"]
        if vid in best:
            duplicates += 1
            if row["sale_price_vnd"] < best[vid]["sale_price_vnd"]:
                best[vid] = row
            print(f"{progress}: trùng -> {vid}")
        else:
            best[vid] = row
            print(f"{progress}: OK -> {vid}")

    # BƯỚC 4
    rows = list(best.values())
    print_summary(rows, skipped, duplicates)

    lines = []
    for url, why in skipped:
        lines.append(url + "\t" + why)
    (RAW / "skipped.txt").write_text("\n".join(lines), encoding="utf-8")

    if n == 0:
        out_name = "minhtuan"
    else:
        out_name = "minhtuan_sample"
    print("đã lưu:", save_interim(rows, out_name))


if __name__ == "__main__":
    main()
