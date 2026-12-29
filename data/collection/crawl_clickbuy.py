# Cào điện thoại từ Clickbuy
# Chạy: uv run python data\collection\crawl_clickbuy.py 25   (số 0 = cào hết)
# robots.txt chặn /dashboard/ /admin/ /order/ /tra-gop/ /gio-hang... và mọi URL có "?" (kiểm tra 2026-12-12)
# Lưu ý: mỗi URL là một phiên bản RAM/ROM. Hàng đang bán khi:
#   - breadcrumb mục 2 là "Điện thoại" (máy cũ nằm ở "Hàng cũ", máy ngừng bán ở "Ngừng kinh doanh")
#   - khung mua hàng (.cb-buybox) có giá .cb-pbox__now và không có khung dừng bán .cb-stopbox
#   - ld+json có trang bị gắn nhầm sản phẩm khác -> chỉ tin ld+json khi tên khớp tiêu đề h1
import json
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
    from .crawl_mediamart import detect_os, find, max_mp, model_slug, slugify, to_gb
else:
    from crawl_mediamart import detect_os, find, max_mp, model_slug, slugify, to_gb
if __package__:
    from .crawler_template import save_interim
else:
    from crawler_template import save_interim
from smartprice.config import COLUMNS, FEATURES

TODAY = os.environ.get("CRAWL_DATE") or date.today().isoformat()  # CRAWL_DATE=YYYY-MM-DD: doc lai raw da luu
RAW = pathlib.Path("data/raw/clickbuy") / TODAY
HEADERS = {"User-Agent": "Mozilla/5.0 (SmartPrice student project)"}
DELAY = 2.5
SITEMAP = "https://clickbuy.com.vn/sitemap-product.xml"

# sitemap trộn cả phụ kiện, máy cũ... -> lọc thô theo URL cho đỡ request, lọc chính xác bằng breadcrumb
PHONE_WORDS = (r"iphone|samsung-galaxy|galaxy-[asmz]\d|xiaomi|redmi|poco|oppo|vivo|realme|honor|tecno|"
               r"infinix|nubia|redmagic|pixel|nothing-phone|oneplus|motorola|xperia|rog-phone|zte|nokia")
NOT_PHONE_WORDS = (r"op-|kinh-|cuong-luc|mieng-dan|dan-|bao-da|sac|cap-|cable|tai-nghe|buds|airpods|watch|band|"
                   r"ipad|-tab-|tab-s|-pad|day-|chuot|ban-phim|loa|robot|may-|camera|router|wifi|tivi|tv-|man-hinh|"
                   r"thay-|sua-|pin-|quat|den-|xe-|vong-|but-|gay-|tripod|adapter|hub|the-nho|usb|"
                   r"-cu\b|-cu-|cu-dep|likenew|like-new|troi-bao-hanh|da-kich-hoat|hang-luot|99")
# tên sản phẩm có các chữ này thì bỏ (trôi bảo hành = máy đã kích hoạt, giống BHĐT)
SKIP_NAME = r"\bcũ\b|like new|likenew|trôi bảo hành|đã kích hoạt|hàng lướt|\b99%|đặt trước|pre-?order|trưng bày"


def is_phone_url(url):
    if "?" in url:  # robots.txt: không gọi URL có dấu ?
        return False
    if not re.search(PHONE_WORDS, url):
        return False
    if re.search(NOT_PHONE_WORDS, url):
        return False
    return True


def load_urls():
    path = RAW / "phone_urls.txt"
    if path.exists():
        return path.read_text(encoding="utf-8").split()

    # tải sitemap một lần rồi lưu lại
    sitemap_file = RAW / "sitemap-product.xml"
    if not sitemap_file.exists():
        r = requests.get(SITEMAP, headers=HEADERS, timeout=60)
        r.raise_for_status()
        sitemap_file.write_text(r.text, encoding="utf-8")
        time.sleep(DELAY)

    urls = set()
    for u in re.findall(r"<loc>\s*(.*?)\s*</loc>", sitemap_file.read_text(encoding="utf-8")):
        if is_phone_url(u):
            urls.add(u)

    urls = sorted(urls)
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


def get_product(soup):
    """ld+json Product (có trang để trong danh sách hoặc trong "@graph")."""
    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(tag.string or "{}", strict=False)
        except json.JSONDecodeError:
            continue
        if isinstance(data, list):
            items = data
        else:
            items = data.get("@graph", [data])
        for item in items:
            if isinstance(item, dict) and item.get("@type") == "Product":
                return item
    return None


def same_product(name_a, name_b):
    """Hai tên là cùng một máy nếu 3 từ đầu (bỏ chữ "điện thoại" và tên hãng) giống nhau."""
    def first_words(name):
        words = []
        for w in slugify(name).split("-"):
            if w not in ("dien", "thoai", "apple", "samsung", "xiaomi"):
                words.append(w)
        return words[:3]
    return first_words(name_a) == first_words(name_b)


def to_price(text):
    # "41.890.000₫" -> 41890000
    digits = re.sub(r"\D", "", text or "")
    if digits == "":
        return None
    return int(digits)


def read_specs(soup):
    """Khung thông số ngắn (.cb-specs__row: dt = nhãn, dd = giá trị) + bảng trong bài mô tả.
    Nhãn trong bài mô tả được viết thường và thêm "tbl:" ở đầu để phân biệt."""
    specs = {}
    for row in soup.select(".cb-specs__row"):
        if row.dt and row.dd:
            label = row.dt.get_text(" ", strip=True)
            if label not in specs:
                specs[label] = row.dd.get_text(" ", strip=True)

    # bảng trong bài mô tả (không phải trang nào cũng có): mỗi hàng 2 ô nhãn | giá trị
    for tr in soup.select("table tr"):
        cells = []
        for c in tr.find_all(["td", "th"]):
            cells.append(c.get_text(" ", strip=True))
        if len(cells) == 2 and cells[0] and cells[1] and len(cells[0]) < 40:
            label = "tbl:" + cells[0].lower()
            if label not in specs:
                specs[label] = cells[1]
    return specs


def get_ram_storage(name, spec):
    """Ưu tiên RAM/ROM từ tên phiên bản (bảng thông số có thể dùng chung các phiên bản), thiếu thì lấy từ bảng."""
    base = name.split(" - ")[0]
    base = re.sub(r"\+\d+\s*GB(?=\s*/)", "", base, flags=re.I)
    ram = None
    storage = None

    # dạng "8/256", "12GB/512GB", "(8+8GB/128GB)" -> số đầu là RAM thật (phần +8GB là RAM ảo)
    m = re.search(r"\b(\d{1,2})\s*(?:GB)?\s*[/+]\s*(\d{2,4}|1|2)\s*(GB|TB)?\b", base, re.I)
    if m:
        ram = int(m.group(1))
        unit = m.group(3)
        if unit is None:
            if m.group(2) in ("1", "2"):
                unit = "TB"
            else:
                unit = "GB"
        storage = to_gb(m.group(2) + unit)

    # dạng "8GB 256GB"
    m = re.search(r"\b(\d{1,2})\s*GB\s+(\d{2,4}\s*GB|\d\s*TB)\b", base, re.I)
    if m and ram is None:
        ram = int(m.group(1))
        storage = to_gb(m.group(2))

    # chỉ có dung lượng: "iPhone 17 Pro Max 512GB"
    if storage is None:
        storage = to_gb(find(r"\b(\d{2,4}\s*GB|\d\s*TB)\b", base) or "")
    if ram is None:
        ram = to_gb(spec("RAM") or "")
    if storage is None:
        storage = to_gb(spec("Bộ nhớ trong") or "")
    return ram, storage


def extract_offer(url, html):
    soup = BeautifulSoup(html, "html.parser")

    # breadcrumb: Trang chủ > Điện thoại > Samsung > ...
    crumbs = []
    for li in soup.select(".cb-crumbs__list li"):
        crumbs.append(li.get_text(" ", strip=True))
    if len(crumbs) < 2:
        return None, "không thuộc mục Điện thoại (không có breadcrumb)"
    if crumbs[1] != "Điện thoại":
        return None, "không thuộc mục Điện thoại (" + crumbs[1] + ")"

    # còn bán: khung mua hàng có giá và không có khung "Ngừng kinh doanh"
    box = soup.select_one(".cb-buybox")
    if box is None:
        return None, "không có khung mua hàng"
    stop = box.select_one(".cb-stopbox")
    if stop is not None:
        title = stop.select_one(".cb-stopbox__title")
        if title:
            return None, "khung dừng bán (" + title.get_text(" ", strip=True) + ")"
        return None, "khung dừng bán (?)"

    price = None
    now = box.select_one(".cb-pbox__now")
    if now:
        price = to_price(now.get_text())
    if not price or price <= 0:
        return None, "không có giá bán"  # trang ghi "Liên hệ"

    name = ""
    h1 = box.select_one(".cb-buybox__title")
    if h1:
        name = h1.get_text(" ", strip=True)
    if not name:
        return None, "không có tên"
    if re.search(SKIP_NAME, name, re.I):
        return None, "máy cũ / kích hoạt / đặt trước"

    # ld+json: chỉ dùng khi đúng là sản phẩm của trang
    brand = None
    product = get_product(soup)
    if product is not None and same_product(product.get("name") or "", name):
        offers = product.get("offers")
        if isinstance(offers, list):
            if len(offers) > 0:
                offers = offers[0]
            else:
                offers = None
        if offers is None:
            offers = {}
        availability = str(offers.get("availability", ""))
        condition = str(offers.get("itemCondition", ""))
        if availability and "InStock" not in availability:
            return None, "không còn hàng (ld+json: " + availability.split("/")[-1] + ")"
        if condition and "NewCondition" not in condition:
            return None, "không phải máy mới (ld+json: " + condition.split("/")[-1] + ")"
        brand = product.get("brand")
        if isinstance(brand, dict):
            brand = brand.get("name")

    specs = read_specs(soup)

    def spec(*labels):
        # nhãn ở khung thông số: lấy nhãn đầu tiên có
        for label in labels:
            if specs.get(label):
                return specs[label]
        return None

    def tbl(*words):
        # nhãn ở bảng mô tả mỗi trang đặt khác nhau -> tìm nhãn có chứa từ khóa
        # (bỏ qua nhãn "camera màn hình ngoài"... khi đang tìm thông tin màn hình)
        for w in words:
            for label, value in specs.items():
                if not label.startswith("tbl:") or w not in label:
                    continue
                if "camera" in label and "camera" not in w:
                    continue
                return value
        return None

    state = spec("Tình trạng sản phẩm")
    if state and not re.search(r"new|mới", state, re.I):
        return None, "không phải máy mới (" + state + ")"

    # hãng: ld+json -> ô "Hãng sản xuất" -> breadcrumb; "Hãng khác" thì lấy chữ đầu của tên
    if not brand:
        brand = spec("Hãng sản xuất")
    if not brand and len(crumbs) > 2:
        brand = crumbs[2]
    if not brand or brand.strip().lower() in ("hãng khác", "khác", "other"):
        brand = name.split()[0]  # "Honor 600 (5G) ..." -> Honor
    if brand.lower() == "iphone":
        brand = "Apple"

    # bỏ máy phổ thông (RAM < 1GB)
    ram, storage = get_ram_storage(name, spec)
    if ram is not None and ram < 1:
        return None, "máy phổ thông (RAM < 1GB)"

    # family = model; variant = model + RAM + ROM
    family = model_slug(name, brand)
    if family == slugify(brand):
        # model_slug coi "C100x" là mã máy (như a185g) nên bỏ mất tên model -> tự cắt tên
        core = re.split(r"\s\d+\s*GB|\s\(|\s-\s", name, maxsplit=1)[0]
        family = slugify(core)
    parts = [family]
    if ram is not None:
        parts.append(str(ram))
    if storage is not None:
        parts.append(str(storage))
    variant = "-".join(parts)

    # màn hình: ô "Kích thước màn hình" hay gộp "AMOLED, 6.7 inches, 120Hz"
    screen = spec("Kích thước màn hình") or ""
    # máy gập ghi "Màn ngoài: 5,5 inch - Màn trong: 7,6 inch" -> lấy màn lớn nhất (màn chính)
    sizes = []
    for x in re.findall(r"(\d{1,2}(?:[.,]\d{1,2})?)\s*(?:inch|\"|”|'')", screen):
        sizes.append(float(x.replace(",", ".")))
    screen_size = None
    if len(sizes) > 0:
        screen_size = str(max(sizes))
    if not screen_size:
        screen_size = find(r"(\d{1,2}(?:[.,]\d{1,2})?)\s*(?:inch|\"|”|'')", tbl("màn hình", "kích thước") or "")
        if screen_size:
            screen_size = screen_size.replace(",", ".")

    # loại màn hình: chỉ nhận khi có tên tấm nền (OLED, LCD...)
    panel = r"oled|lcd|ips|retina|tft|pls"
    if re.search(panel, screen, re.I):
        screen_type = screen
    else:
        screen_type = tbl("loại màn hình", "công nghệ màn hình", "công nghệ", "màn hình chính", "màn hình")
    if screen_type and not re.search(panel, screen_type, re.I):
        screen_type = None

    refresh = find(r"(\d{2,3})\s*Hz", screen)
    if refresh is None:
        refresh = find(r"(\d{2,3})\s*Hz", tbl("tần số quét", "màn hình") or "")

    res_text = ""
    for text in (spec("Độ phân giải màn hình"), tbl("độ phân giải", "màn hình")):
        if text:
            res_text += " " + text
    m = re.search(r"(\d{3,4})\s*[x×*]\s*(\d{3,4})", res_text)  # "1080 x 2340" hoặc "1600*720"
    if m:
        a, b = int(m.group(1)), int(m.group(2))
        res_w, res_h = min(a, b), max(a, b)
    else:
        res_w, res_h = None, None

    rear = max_mp(spec("Camera chính", "Camera sau") or "")
    if not rear:
        rear = max_mp(tbl("camera sau", "camera chính") or "")
    # "Camera phụ" ở khung thông số thường là camera trước; ưu tiên nhãn "camera trước" rõ ràng
    front_text = spec("Camera trước") or tbl("camera trước", "camera selfie") or spec("Camera phụ") or ""
    front = max_mp(front_text)

    battery = find(r"(?<![\d.,])(\d{1,2}\.\d{3}|\d{4,5})(?![\d.,])\s*mAh",
                   spec("Dung lượng pin") or tbl("dung lượng pin", "pin") or "")
    if battery:
        battery = battery.replace(".", "")
    charge_text = spec("Sạc", "Công suất sạc") or tbl("sạc nhanh", "công nghệ sạc", "công suất sạc", "sạc") or ""
    charge = find(r"(\d{2,3})\s*W\b", charge_text)

    # OIS: thấy chữ OIS / chống rung quang học thì = 1, không thấy thì để trống (không đoán là 0)
    all_specs_text = " ".join(specs.values())
    if re.search(r"\bOIS\b|chống rung quang học", all_specs_text, re.I):
        has_ois = 1
    else:
        has_ois = None

    network = ""
    for text in (spec("Khả năng kết nối"), tbl("mạng", "kết nối")):
        if text:
            network += " " + text
    if re.search(r"\b5G\b", name, re.I) or re.search(r"\b5G\b", network):
        has_5g = 1
    elif re.search(r"\b(4G|LTE)\b", name + " " + network, re.I):
        has_5g = 0
    else:
        has_5g = None

    row = dict.fromkeys(COLUMNS)
    row["offer_id"] = "clickbuy__" + variant
    row["model_family_id"] = family
    row["variant_id"] = variant
    row["model_name"] = name
    row["brand"] = brand
    row["chipset"] = spec("CPU", "Chipset") or tbl("chip", "vi xử lý")
    row["ram_gb"] = ram
    row["storage_gb"] = storage
    row["screen_size"] = screen_size
    row["screen_type"] = screen_type
    row["resolution_width"] = res_w
    row["resolution_height"] = res_h
    row["refresh_rate"] = refresh
    row["rear_camera_mp"] = rear
    row["front_camera_mp"] = front
    row["battery_mah"] = battery
    row["charging_watt"] = charge
    row["has_5g"] = has_5g
    row["has_ois"] = has_ois
    row["is_foldable"] = 1 if re.search(r"fold|flip|\bduo\b", name, re.I) else 0
    row["os"] = detect_os(spec("Hệ điều hành") or "", brand)
    row["release_year"] = find(r"\b(20[12]\d)\b", spec("Thời điểm ra mắt", "Năm ra mắt") or tbl("ra mắt") or "")
    row["retailer"] = "clickbuy"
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
        reasons[why] = reasons.get(why, 0) + 1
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

        # cùng variant (vd bản thường và bản khuyến mãi) -> giữ giá thấp nhất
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
        out_name = "clickbuy"
    else:
        out_name = "clickbuy_sample"
    print("đã lưu:", save_interim(rows, out_name))


if __name__ == "__main__":
    main()
