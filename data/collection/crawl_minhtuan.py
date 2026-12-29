# Cào điện thoại từ Minh Tuấn Mobile
# Chạy: uv run python data\collection\crawl_minhtuan.py 25   (số 0 = cào hết)
# robots.txt chỉ chặn /cart/ /checkout/ /payment/ /account/... (kiểm tra 2026-12-10)
# Lưu ý: availability trong ld+json không đáng tin; bảng thông số dùng chung mọi phiên bản nên RAM/ROM lấy từ tên
import os
import pathlib
import re
import sys
import time
from datetime import date

import requests
from bs4 import BeautifulSoup

# dùng chung model_slug với MediaMart để cùng máy ra cùng variant_id
if __package__:
    from .crawl_mediamart import detect_os, find, get_product, max_mp, model_slug, to_gb
else:
    from crawl_mediamart import detect_os, find, get_product, max_mp, model_slug, to_gb
if __package__:
    from .crawler_template import save_interim
else:
    from crawler_template import save_interim
from smartprice.config import COLUMNS, FEATURES

TODAY = os.environ.get("CRAWL_DATE") or date.today().isoformat()  # CRAWL_DATE=YYYY-MM-DD: doc lai raw da luu
RAW = pathlib.Path("data/raw/minhtuan") / TODAY
HEADERS = {"User-Agent": "Mozilla/5.0 (SmartPrice student project)"}
DELAY = 2.5

# chỉ sitemap hàng mới, bỏ sitemap-hang-cu-*
SITEMAPS = [
    "https://minhtuanmobile.com/sitemap-product-apple.xml",
    "https://minhtuanmobile.com/sitemap-product-other.xml",
]

# giữ URL có tên hãng điện thoại và không có từ phụ kiện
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
    if "?" in url:  # robots.txt: không gọi URL có dấu ?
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


def download_page(url):
    """Trả về (html, lý do lỗi). Trang đã tải thì đọc lại từ raw; trang 404 được đánh dấu để bỏ qua lần sau."""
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


def read_spec_table(soup):
    """Đọc bảng thông số chia nhóm (Màn hình, Camera sau...). Cùng nhãn có thể nằm ở nhiều nhóm
    nên trả về 2 dict: (nhóm, nhãn) -> giá trị và nhãn -> giá trị đầu tiên."""
    by_section = {}
    by_label = {}

    # bảng thông số là bảng có hàng tiêu đề nhóm (colspan=2)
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
        if len(cells) == 1:
            section = cells[0].get_text(" ", strip=True)
        elif len(cells) >= 2:
            label = cells[0].get_text(" ", strip=True)
            value = cells[1].get_text(" ", strip=True).replace("\xa0", " ")
            by_section[(section.lower(), label)] = value
            if label not in by_label:
                by_label[label] = value
    return by_section, by_label


def get_shown_price(soup):
    # ô giá "40,990,000đ 46,990,000đ": số đầu là giá bán, số sau là giá gạch
    shown = ""
    for el in soup.select(".prodetail__price--buynow"):
        if el.get_text(strip=True):
            shown = el.get_text(" ", strip=True)
            break
    m = re.search(r"(\d{1,3}(?:[.,]\d{3})+)\s*đ", shown)
    if not m:
        return None
    digits = re.sub(r"\D", "", m.group(1))
    return int(digits)


def get_ram_storage(name, spec):
    """Ưu tiên RAM/ROM từ tên sản phẩm; thiếu thì lấy từ bảng thông số."""
    sizes = re.findall(r"(\d+)\s*(GB|TB)\b", name.split(" - ")[0], re.I)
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
    soup = BeautifulSoup(html, "html.parser")

    product = get_product(soup)
    if product is None:
        return None, "không có ld+json Product"

    # còn bán: không có nhãn ngừng KD và có nút Mua ngay
    if soup.select_one(".prodetail__price--stopsell"):
        return None, "ngừng kinh doanh"
    if not soup.select_one(".btn-pdetail-muangay"):
        return None, "không có nút Mua ngay (đặt trước / hết hàng)"
    price = get_shown_price(soup)
    if price is None:
        return None, "không có giá hiển thị"
    if price <= 0:
        return None, "giá <= 0"

    # bỏ tablet, đồng hồ, laptop và máy cũ
    name = (product.get("name") or "").strip()
    if re.search(r"ipad|watch|\btab\b|\bpad\b|buds|laptop|macbook", name, re.I):
        return None, "không phải điện thoại"
    if re.search(r"\bcũ\b|like new|trưng bày|99%", name, re.I):
        return None, "máy cũ / trưng bày"

    by_section, spec = read_spec_table(soup)
    if len(spec) == 0:
        return None, "không có bảng thông số"

    def in_section(section, label):
        for (sec_name, lab), value in by_section.items():
            if section in sec_name and lab == label:
                return value
        return None

    brand = product.get("brand")
    if isinstance(brand, dict):
        brand = brand.get("name")
    brand = (brand or "").strip() or None

    # bỏ máy phổ thông (RAM < 1GB)
    ram, storage = get_ram_storage(name, spec)
    if ram is not None and ram < 1:
        return None, "máy phổ thông (RAM < 1GB)"

    # family = model; variant = model + RAM + ROM
    family = model_slug(name.split(" - ")[0], brand)
    parts = [family]
    if ram is not None:
        parts.append(str(ram))
    if storage is not None:
        parts.append(str(storage))
    variant = "-".join(parts)

    m = re.search(r"(\d{3,4})\s*[x×]\s*(\d{3,4})", in_section("màn hình", "Độ phân giải") or "")
    if m:
        a, b = int(m.group(1)), int(m.group(2))
        res_w, res_h = min(a, b), max(a, b)
    else:
        res_w, res_h = None, None

    # bắt buộc có đơn vị inch (có trang ghi nhầm chiều dài thân máy vào ô này)
    screen_size = find(r"(\d+(?:[.,]\d+)?)\s*(?:inch|\"|”|'')", in_section("màn hình", "Kích thước"))
    if screen_size:
        screen_size = screen_size.replace(",", ".")

    rear_text = in_section("camera sau", "Độ phân giải")
    rear = max_mp(rear_text)
    front = find(r"(\d+(?:[.,]\d+)?)\s*MP", in_section("camera trước", "Độ phân giải"))

    # OIS: thấy chữ OIS trong nhóm Camera sau thì = 1, không thấy thì để trống
    camera_text = ""
    for (sec_name, lab), value in by_section.items():
        if "camera sau" in sec_name:
            camera_text += " " + value
    if re.search(r"\bOIS\b|chống rung quang học", camera_text, re.I):
        has_ois = 1
    else:
        has_ois = None

    network = spec.get("Mạng di động")
    if network:
        has_5g = 1 if "5G" in network.upper() else 0
    elif re.search(r"\b5G\b", name, re.I):
        has_5g = 1
    else:
        has_5g = None

    battery = find(r"(?<![\d.,])(\d{1,2}\.\d{3}|\d{4,5})(?![\d.,])\s*mAh", spec.get("Dung lượng pin"))
    if battery:
        battery = battery.replace(".", "")

    chipset = spec.get("Chip xử lý (CPU)") or ""
    chipset = re.sub(r"[®™]", "", chipset).strip()
    if chipset == "":
        chipset = None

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
    row["charging_watt"] = find(r"(\d{2,3})\s*W", spec.get("Hỗ trợ sạc tối đa"))
    row["has_5g"] = has_5g
    row["has_ois"] = has_ois
    row["is_foldable"] = 1 if re.search(r"fold|flip", name, re.I) else 0
    row["os"] = detect_os(spec.get("Hệ điều hành") or "", brand)
    row["release_year"] = find(r"(20\d{2})", spec.get("Thời điểm ra mắt"))
    row["retailer"] = "minhtuan"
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

    # chạy thử: lấy n URL rải đều trong danh sách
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
            print(f"{progress}: OK -> {vid}")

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
