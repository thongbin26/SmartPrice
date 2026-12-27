# Cào điện thoại từ Điện Máy Chợ Lớn (dienmaycholon.com)
# Chạy: uv run python data\collection\crawl_dienmaycholon.py 25   (số 0 = cào hết)
# robots.txt: cho phép /dien-thoai-di-dong/...; chỉ chặn /product/*, /api/*, /search/* -> không gọi các đường dẫn đó
# Dữ liệu lấy từ ld+json Product (giá, availability, bảng additionalProperty), không cần đọc giao diện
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
from smartprice.offer_quality import ois_flag, network_flag
from smartprice.config import COLUMNS, FEATURES

TODAY = os.environ.get("CRAWL_DATE") or date.today().isoformat()  # CRAWL_DATE=YYYY-MM-DD: doc lai raw da luu
RAW = pathlib.Path("data/raw/dienmaycholon") / TODAY
SITEMAP = "https://dienmaycholon.com/sitemap/sitemap_dien_thoai_di_dong.xml"
HEADERS = {"User-Agent": "Mozilla/5.0 (SmartPrice student project)"}
DELAY = 2.5

# tên màu ở cuối tên máy (cùng phiên bản, khác màu -> gộp lại)
COLORS = (
    "cam", "đen", "trắng", "xanh", "xanh dương", "xanh lá", "bạc", "vàng", "tím", "hồng", "xám", "đỏ", "titan",
    "black", "white", "blue", "silver", "gold", "orange", "purple", "pink", "green", "gray", "grey", "red",
    "deep blue", "cosmic orange", "lavender", "sage", "mist blue", "titanium",
)


def find(pattern, text):
    m = re.search(pattern, text or "", re.I)
    if m:
        return m.group(1)
    return None


def slugify(text):
    text = text.lower().replace("đ", "d")
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")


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


def max_mp(text):
    # "Chính 48 MP & Phụ 48 MP, 48 MP" -> 48 (lấy ống kính độ phân giải cao nhất)
    vals = [float(n.replace(",", ".")) for n in re.findall(r"(\d+(?:[.,]\d+)?)\s*MP", text or "", re.I)]
    vals = [v for v in vals if 0 < v <= 250]
    if not vals:
        return None
    best = max(vals)
    return str(int(best)) if best.is_integer() else str(best)


def clean_name(name):
    # "OPPO A6t (6GB+256GB)" -> "OPPO A6t 6GB 256GB"; "iPhone 17 Pro Max 256GB Cam" -> "iPhone 17 Pro Max 256GB"
    name = re.sub(r"^\s*(điện thoại|di động)\s+", "", name, flags=re.I)
    name = re.sub(r"\((\d+\s*GB)\s*[+/]\s*(\d+\s*(?:GB|TB))\)", r"\1 \2", name, flags=re.I)
    name = re.sub(r"\s+", " ", name).strip()
    changed = True
    while changed:
        changed = False
        for c in sorted(COLORS, key=len, reverse=True):
            if name.lower().endswith(" " + c):
                name = name[: -len(c) - 1].strip()
                changed = True
    if name.isupper():   # "DI ĐỘNG NOKIA LUMIA 930" -> "Nokia Lumia 930"
        name = name.title()
    return name


def get_product(soup):
    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(tag.string or "{}", strict=False)   # trang có ký tự tab trong chuỗi JSON
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict) and data.get("@type") == "Product":
            return data
    return None


def extract_offer(url, html):
    soup = BeautifulSoup(html, "html.parser")
    prod = get_product(soup)
    if prod is None:
        return None, "không có ld+json Product"

    offers = prod.get("offers") or {}
    if isinstance(offers, list):
        offers = offers[0] if offers else {}
    if not isinstance(offers, dict) or offers.get("priceCurrency", "VND") != "VND":
        return None, "invalid offer or currency"
    # Còn hàng phải đủ 3 dấu hiệu (đã đối chiếu trang 24/12):
    #   - ld+json availability = InStock
    #   - có nút "Mua ngay" (máy ngừng bán như Lumia 930 vẫn ghi "CÒN HÀNG" nhưng không có nút)
    #   - isprice="1" (trang "Hàng sắp về" có isprice="0" và giá giả 100.000.000)
    if "InStock" not in str(offers.get("availability", "")):
        return None, "hết hàng (ld+json)"
    status = soup.select_one(".status-product")
    if status and "sắp về" in status.get_text().lower():
        return None, "hàng sắp về"
    if 'isprice="1"' not in html:
        return None, "chưa có giá bán"
    if "<span>Mua ngay</span>" not in html:
        return None, "không có nút Mua ngay"
    if "NewCondition" not in str(offers.get("itemCondition", "NewCondition")):
        return None, "không phải máy mới"

    raw_name = prod.get("name") or ""
    if re.search(r"BHĐT|\bcũ\b|trưng bày|like new|\bdemo\b", raw_name, re.I):
        return None, "máy cũ / trưng bày / đã kích hoạt"
    price = offers.get("price")
    if not re.fullmatch(r"[0-9]+(?:\.0+)?", str(price)) or int(str(price).split(".")[0]) <= 0:
        return None, "không có giá"

    # bảng thông số: tên -> danh sách giá trị (một tên có thể lặp, vd "Độ phân giải" màn hình/cam sau/cam trước)
    specs = {}
    for p in prod.get("additionalProperty") or []:
        value = re.sub(r"<br\s*/?>", " ", str(p.get("value") or ""))
        value = re.sub(r"\s+", " ", value).strip()
        specs.setdefault(str(p.get("name", "")).strip(), []).append(value)

    def spec(label, i=0):
        values = specs.get(label, [])
        if len(values) > i:
            return values[i]
        return None

    # "Độ phân giải": giá trị có "x ... Pixels" là màn hình, các giá trị có "MP" là camera (sau trước, trước sau)
    res_w, res_h = None, None
    cams = []
    for v in specs.get("Độ phân giải", []):
        m = re.search(r"(\d{3,4})\s*[x×]\s*(\d{3,4})", v)
        if m and res_w is None:
            res_w, res_h = sorted(map(int, m.groups()))
        elif "MP" in v.upper():
            cams.append(v)
    rear = max_mp(cams[0]) if len(cams) > 0 else None
    front = max_mp(cams[1]) if len(cams) > 1 else None

    # "Tính năng" đầu tiên là của camera sau. Chỉ ghi 1 khi thấy OIS; không thấy thì để trống
    # (trang thường liệt kê thiếu, vd Z Fold8 Ultra có OIS nhưng không ghi)
    cam_features = spec("Tính năng", 0) or ""
    has_ois = ois_flag(cam_features)

    chip = spec("Chip xử lý (CPU)")
    if chip:
        chip = re.sub(r"\s*\d+\s*nhân\s*$", "", chip).strip()

    network = spec("Mạng di động")
    has_5g = network_flag(raw_name, network)

    release_year = find(r"((?:19|20)\d{2})", spec("Thời điểm ra mắt"))
    if release_year and int(release_year) > int(TODAY[:4]):
        release_year = None

    os_name = spec("Hệ điều hành")
    if os_name:
        os_name = re.sub(r"\s*[（(].*?[）)]", "", os_name).strip() or None

    brand = prod.get("brand")
    if isinstance(brand, dict):
        brand = brand.get("name")
    if isinstance(brand, list):
        brand = brand[0] if brand else None

    name = clean_name(raw_name)
    ram = to_gb(spec("RAM"))
    storage = to_gb(spec("Dung lượng lưu trữ"))
    family = slugify(re.sub(r"\b\d+(?:[.,]\d+)?\s*(GB|TB)\b", "", name, flags=re.I))
    family = re.sub(r"-5g(?=-|$)", "", family)   # "Galaxy S26 5G FE" == "Galaxy S26 FE" của nguồn khác
    variant = family + "".join(f"-{x}gb" for x in (ram, storage) if x)
    slug = url.rstrip("/").split("/")[-1]

    row = dict.fromkeys(COLUMNS)
    row["offer_id"] = "dienmaycholon__" + variant
    row["model_family_id"] = family
    row["variant_id"] = variant
    row["model_name"] = name
    row["brand"] = brand
    row["chipset"] = chip
    row["ram_gb"] = ram
    row["storage_gb"] = storage
    row["screen_size"] = find(r"(\d+(?:[.,]\d+)?)\s*(?:inch|\")", spec("Kích thước màn hình"))
    row["screen_type"] = spec("Công nghệ màn hình")
    row["resolution_width"] = res_w
    row["resolution_height"] = res_h
    row["refresh_rate"] = find(r"(\d+)\s*Hz", spec("Tần số quét"))
    row["rear_camera_mp"] = rear
    row["front_camera_mp"] = front
    row["battery_mah"] = find(r"(\d{4,5})\s*mAh", spec("Dung lượng pin"))   # iPhone ghi "37 giờ" -> để trống
    row["charging_watt"] = find(r"(\d{1,3}(?:[.,]\d+)?)\s*W\b", spec("Hỗ trợ sạc"))
    row["has_5g"] = has_5g
    row["has_ois"] = has_ois
    row["is_foldable"] = 1 if re.search(r"fold|flip", slug) else None
    row["os"] = os_name
    row["release_year"] = release_year
    row["retailer"] = "dienmaycholon"
    row["collected_at"] = TODAY
    row["source_url"] = url
    row["sale_price_vnd"] = int(str(price).split(".")[0])

    # bỏ dòng có quá ít thông số
    so_cot_co_du_lieu = 0
    for col in FEATURES:
        if row[col] not in (None, ""):
            so_cot_co_du_lieu += 1
    if so_cot_co_du_lieu < 8:
        return None, "thiếu thông số"
    return row, None


def load_urls():
    # lần đầu: tải sitemap điện thoại và lưu lại để lần sau đọc từ file
    path = RAW / "phone_urls.txt"
    if path.exists():
        return path.read_text(encoding="utf-8").split()
    r = requests.get(SITEMAP, headers=HEADERS, timeout=30)
    r.raise_for_status()
    urls = re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", r.text)
    urls = [u for u in urls if "/dien-thoai-di-dong/" in u]
    path.write_text("\n".join(urls), encoding="utf-8")
    time.sleep(DELAY)
    return urls


def main():
    n = 25
    if len(sys.argv) > 1:
        n = int(sys.argv[1])

    RAW.mkdir(parents=True, exist_ok=True)
    urls = load_urls()
    if n > 0:
        step = max(1, len(urls) // n)
        urls = urls[::step][:n]
    print("số URL sẽ cào:", len(urls))

    rows = []
    skipped = []
    for i, url in enumerate(urls, 1):
        slug = url.rstrip("/").split("/")[-1]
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
            r.encoding = "utf-8"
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

    # cùng phiên bản, khác màu (vd ...-256gb-cam và ...-256gb) -> giữ giá thấp nhất
    best = {}
    for row in rows:
        old = best.get(row["variant_id"])
        if old is None or row["sale_price_vnd"] < old["sale_price_vnd"]:
            best[row["variant_id"]] = row
    print(f"\nhợp lệ: {len(rows)} | sau khi gộp màu: {len(best)} | bỏ qua: {len(skipped)}")
    for url, why in skipped:
        print("  -", url, "|", why)

    name = "dienmaycholon"
    if n > 0:
        name = "dienmaycholon_sample"
    print("đã lưu:", save_interim(list(best.values()), name))


if __name__ == "__main__":
    main()
