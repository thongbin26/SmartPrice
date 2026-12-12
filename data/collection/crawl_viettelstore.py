# Cào điện thoại từ Viettel Store
# Chạy: uv run python data\collection\crawl_viettelstore.py 25   (số 0 = cào hết)
# robots.txt chỉ chặn /DataFiles/ /bin/ /css/ /js/ /layout/ /Log/... (kiểm tra 2026-12-12)
# Lưu ý: mỗi URL là một phiên bản RAM/ROM (...-pid<id>.html), dữ liệu lấy từ ld+json Product.
# Trang còn hàng và hết hàng có HTML giống hệt nhau (nút MUA NGAY luôn hiện), nên chỉ dựa vào
# "availability" trong ld+json để biết còn hàng hay không.
import html as htmllib
import os
import pathlib
import re
import sys
import time
from datetime import date

import requests
from bs4 import BeautifulSoup

# dùng chung model_slug với MediaMart để cùng máy ra cùng variant_id
from crawl_mediamart import detect_os, find, get_product, max_mp, model_slug, to_gb
from crawler_template import save_interim
from smartprice.config import COLUMNS, FEATURES

TODAY = os.environ.get("CRAWL_DATE") or date.today().isoformat()  # CRAWL_DATE=YYYY-MM-DD: doc lai raw da luu
RAW = pathlib.Path("data/raw/viettelstore") / TODAY
HEADERS = {"User-Agent": "Mozilla/5.0 (SmartPrice student project)"}
DELAY = 2.5
BASE = "https://viettelstore.vn"

# link sản phẩm điện thoại có dạng /dien-thoai/<tên>-pid<số>.html
PRODUCT_URL = r"https://viettelstore\.vn/dien-thoai/[a-z0-9-]+-pid\d+\.html"

# bỏ sớm theo URL cho đỡ request: máy phổ thông, đồng hồ định vị trẻ em, máy cũ, trưng bày
SKIP_URL = (r"masstel|itel-it|nokia-(?:1\d\d|2\d\d|3\d\d\d|8\d\d\d)|dinh-vi|tre-em|"
            r"-cu-|-cu-pid|like-new|trung-bay|-dm-")


def load_urls():
    """Lấy URL từ sitemap, thêm URL ở trang đầu các danh mục hãng (sitemap thiếu vài máy mới)."""
    path = RAW / "phone_urls.txt"
    if path.exists():
        return path.read_text(encoding="utf-8").split()

    # tải sitemap một lần rồi lưu lại
    sitemap_file = RAW / "sitemap.xml"
    if not sitemap_file.exists():
        r = requests.get(BASE + "/sitemap.xml", headers=HEADERS, timeout=60)
        r.raise_for_status()
        sitemap_file.write_text(r.text, encoding="utf-8")
        time.sleep(DELAY)
    locs = re.findall(r"<loc>\s*(.*?)\s*</loc>", sitemap_file.read_text(encoding="utf-8"))

    urls = set()
    categories = set()
    for u in locs:
        if re.fullmatch(PRODUCT_URL, u):
            urls.add(u)
        if re.fullmatch(BASE + r"/dtdd-[a-z0-9-]+", u):  # danh mục hãng: /dtdd-samsung, /dtdd-xiaomi...
            categories.add(u.replace(BASE, ""))
    categories = ["/dien-thoai"] + sorted(categories)

    # trang danh mục: chỉ đọc trang đầu (phần "Xem thêm" tải bằng JS nên không gọi)
    for cat in categories:
        cat_file = RAW / ("category" + cat.replace("/", "_") + ".html")
        if not cat_file.exists():
            try:
                r = requests.get(BASE + cat, headers=HEADERS, timeout=30)
                r.raise_for_status()
                cat_file.write_text(r.text, encoding="utf-8")
            except requests.RequestException as e:
                print("bỏ danh mục", cat, e)
            time.sleep(DELAY)
        if cat_file.exists():
            page = cat_file.read_text(encoding="utf-8")
            for href in re.findall(r"/dien-thoai/[a-z0-9-]+-pid\d+\.html", page):
                urls.add(BASE + href)

    kept = []
    for u in urls:
        if not re.search(SKIP_URL, u):
            kept.append(u)
    urls = sorted(kept)
    path.write_text("\n".join(urls), encoding="utf-8")
    return urls


def download_page(url):
    """Trả về (html, lý do lỗi). Trang đã tải thì đọc lại từ raw; trang 404 được đánh dấu để bỏ qua lần sau."""
    slug = url.rstrip("/").split("/")[-1].removesuffix(".html")
    html_file = RAW / (slug + ".html")
    gone_file = RAW / (slug + ".404")

    if gone_file.exists():
        return None, "404"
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
            return None, "404"
        return None, "lỗi mạng: " + str(e)

    html_file.write_text(r.text, encoding="utf-8")
    time.sleep(DELAY)
    return r.text, None


def read_specs(product):
    """Thông số nằm trong additionalProperty của ld+json: [{"name": "RAM", "value": "8GB"}, ...]"""
    specs = {}
    for p in product.get("additionalProperty") or []:
        label = (p.get("name") or "").strip()
        value = htmllib.unescape(str(p.get("value") or "")).strip()
        if label and value and label not in specs:
            specs[label] = value
    return specs


def split_resolution(text):
    """Ô "Độ phân giải" gộp cả camera: '1080 x 2340 (FHD+), 50+5+2MP, 13 MP'
    -> (1080, 2340, camera sau, camera trước)."""
    res_w, res_h, rear, front = None, None, None, None
    if not text:
        return res_w, res_h, rear, front

    m = re.search(r"(\d{3,4})\s*[x×]\s*(\d{3,4})", text)
    if m:
        a, b = int(m.group(1)), int(m.group(2))
        res_w, res_h = min(a, b), max(a, b)

    # các phần có chữ MP: phần đầu là camera sau, phần cuối là camera trước
    cams = []
    for part in text.split(","):
        if re.search(r"\d\s*MP", part, re.I):
            cams.append(part)
    if len(cams) >= 1:
        rear = max_mp(cams[0])
    if len(cams) >= 2:
        front = max_mp(cams[-1])
    return res_w, res_h, rear, front


def extract_offer(url, html):
    soup = BeautifulSoup(html, "html.parser")

    product = get_product(soup)
    if product is None:
        return None, "không có ld+json Product"

    offers = product.get("offers")
    if isinstance(offers, list):
        if len(offers) > 0:
            offers = offers[0]
        else:
            offers = None
    if offers is None:
        offers = {}

    # còn bán: availability = InStock và là máy mới (đối chiếu 12/12: mỗi trang InStock/OutOfStock khác nhau)
    availability = str(offers.get("availability", ""))
    condition = str(offers.get("itemCondition", ""))
    if "InStock" not in availability:
        return None, "không còn hàng (ld+json: " + availability.split("/")[-1] + ")"
    if condition and "NewCondition" not in condition:
        return None, "không phải máy mới (" + condition.split("/")[-1] + ")"

    try:
        price = int(float(offers.get("price")))
    except (TypeError, ValueError):
        return None, "không có giá"
    if price <= 0:
        return None, "giá <= 0"

    # bỏ máy cũ, trưng bày, đặt trước
    name = htmllib.unescape(product.get("name") or "").strip()
    if re.search(r"\bcũ\b|like new|trưng bày|đặt trước|pre-?order", name, re.I):
        return None, "máy cũ / trưng bày / đặt trước"

    brand = product.get("brand")
    if isinstance(brand, dict):
        brand = brand.get("name")
    brand = (brand or "").strip() or None

    specs = read_specs(product)
    if len(specs) == 0:
        return None, "không có thông số"

    def spec(*labels):
        # mỗi trang đặt tên nhãn hơi khác, lấy nhãn đầu tiên có
        for label in labels:
            if specs.get(label):
                return specs[label]
        return None

    # RAM/ROM: máy Android có ô RAM và Bộ nhớ trong; iPhone ghi chung "Ram / Rom: 6 GB/ 128 GB"
    ram = to_gb(spec("RAM"))
    storage = to_gb(spec("Bộ nhớ trong", "ROM"))
    ram_rom = spec("Ram / Rom", "RAM / ROM")
    if ram_rom and "/" in ram_rom:
        left, right = ram_rom.split("/", 1)
        if ram is None:
            ram = to_gb(left)
        if storage is None:
            storage = to_gb(right)
    # vẫn thiếu thì lấy từ tên: "... 8GB 128GB" hoặc "... 2TB" (bỏ phần "(NFC)" ở cuối tên)
    if ram is None:
        m = re.search(r"\b(\d{1,2})\s*GB\s*[/+ ]\s*(\d{2,4})\s*(GB|TB)\b", name, re.I)
        if m:
            ram = int(m.group(1))
    if storage is None:
        storage = to_gb(find(r"(\d{1,4}\s*(?:GB|TB))\s*$", name.split("(")[0]) or "")

    # bỏ máy phổ thông (RAM < 1GB)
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

    # camera: lấy từ ô "Độ phân giải", trang nào có ô Camera sau/trước riêng thì dùng ô đó
    res_w, res_h, rear, front = split_resolution(spec("Độ phân giải"))
    if spec("Camera sau"):
        rear = max_mp(spec("Camera sau"))
    if spec("Camera trước"):
        front = max_mp(spec("Camera trước"))

    screen_text = spec("Kích thước màn hình", "Màn hình") or ""
    screen_size = find(r"(\d+(?:[.,]\d+)?)\s*(?:\"|inch|”|'')", screen_text)
    if screen_size is None:
        screen_size = find(r"^(\d(?:[.,]\d+)?)", screen_text)
    if screen_size:
        screen_size = screen_size.replace(",", ".")

    screen_type = spec("Loại màn hình", "Công nghệ màn hình")
    if screen_type is None and spec("Màn hình") and not re.match(r"\d", spec("Màn hình")):
        screen_type = spec("Màn hình")  # iPhone: "Super Retina XDR"

    # OIS: thấy chữ OIS / chống rung quang học thì = 1, không thấy thì để trống (không đoán là 0)
    feature_text = ""
    for text in (spec("Tính năng"), spec("Camera sau"), spec("Quay phim")):
        if text:
            feature_text += " " + text
    if re.search(r"OIS|chống rung quang học", feature_text, re.I):
        has_ois = 1
    else:
        has_ois = None

    support_5g = spec("5G")
    if support_5g:
        has_5g = 0 if re.search(r"không", support_5g, re.I) else 1
    elif re.search(r"\b5G\b", name, re.I):
        has_5g = 1
    elif re.search(r"\b(4G|LTE)\b", name, re.I):
        has_5g = 0
    else:
        has_5g = None

    battery = find(r"(?<![\d.,])(\d{1,2}\.\d{3}|\d{4,5})(?![\d.,])\s*mAh", spec("Dung lượng Pin", "Dung lượng pin", "Pin"))
    if battery:
        battery = battery.replace(".", "")

    row = dict.fromkeys(COLUMNS)
    row["offer_id"] = "viettelstore__" + variant
    row["model_family_id"] = family
    row["variant_id"] = variant
    row["model_name"] = name
    row["brand"] = brand
    row["chipset"] = spec("Chipset", "CPU")
    row["ram_gb"] = ram
    row["storage_gb"] = storage
    row["screen_size"] = screen_size
    row["screen_type"] = screen_type
    row["resolution_width"] = res_w
    row["resolution_height"] = res_h
    row["refresh_rate"] = find(r"(\d{2,3})\s*Hz", spec("Tần số quét", "Tần số quét màn hình") or "")
    row["rear_camera_mp"] = rear
    row["front_camera_mp"] = front
    row["battery_mah"] = battery
    row["charging_watt"] = find(r"(\d{2,3}(?:[.,]\d)?)\s*W\b", spec("Sạc", "Công suất sạc", "Sạc nhanh") or "")
    row["has_5g"] = has_5g
    row["has_ois"] = has_ois
    row["is_foldable"] = 1 if re.search(r"fold|flip", name, re.I) else 0
    row["os"] = detect_os(spec("Hệ điều hành") or "", brand)
    row["release_year"] = find(r"(20\d{2})", spec("Thời điểm ra mắt", "Năm ra mắt") or "")
    row["retailer"] = "viettelstore"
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
    print(f"\nhợp lệ: {len(rows)} | trùng phiên bản đã gộp: {duplicates} | bỏ qua: {len(skipped)}")

    reasons = {}
    for url, why in skipped:
        key = why.split(" (")[0]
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

    urls = load_urls()
    print("URL sau khi lọc:", len(urls))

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

        # cùng variant -> giữ giá thấp nhất
        vid = row["variant_id"]
        if vid in best:
            duplicates += 1
            if row["sale_price_vnd"] < best[vid]["sale_price_vnd"]:
                best[vid] = row
            print(f"{progress}: trùng -> {vid}")
        else:
            best[vid] = row
            print(f"{progress}: OK -> {vid} {row['sale_price_vnd']}")

    rows = list(best.values())
    print_summary(rows, skipped, duplicates)

    lines = []
    for url, why in skipped:
        lines.append(url + "\t" + why)
    (RAW / "skipped.txt").write_text("\n".join(lines), encoding="utf-8")

    if n == 0:
        out_name = "viettelstore"
    else:
        out_name = "viettelstore_sample"
    print("đã lưu:", save_interim(rows, out_name))


if __name__ == "__main__":
    main()
