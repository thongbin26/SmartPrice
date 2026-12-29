# Cào điện thoại từ Hoàng Hà Mobile
# Chạy: uv run python data\collection\crawl_hoangha.py 25   (số 0 = cào hết)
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
RAW = pathlib.Path("data/raw/hoangha") / TODAY
HEADERS = {"User-Agent": "Mozilla/5.0 (SmartPrice student project)"}
DELAY = 2.5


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


def get_product(soup):
    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(tag.string or "{}")
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict) and data.get("@type") == "Product":
            return data
    return None


def extract_offer(url, html):
    soup = BeautifulSoup(html, "html.parser")
    gone = "ngừng kinh doanh" in soup.get_text(" ")

    # khối "Thông số nổi bật", dùng khi trang không có bảng
    quick = {}
    for dl in soup.find_all("dl"):
        for div in dl.find_all("div", recursive=False):
            dt = div.find("dt")
            dd = div.find("dd")
            if dt and dd:
                quick[dt.get_text(strip=True)] = dd.get_text(" ", strip=True)

    prod = get_product(soup)
    if prod is None:
        if gone:
            return None, "ngừng kinh doanh"
        return None, "không có ld+json Product"

    offers = prod.get("offers")
    if isinstance(offers, list):
        offers = offers[0] if offers else None
    if offers is None:
        offers = {}
    # Hoàng Hà: "availability" trong JSON khớp với nút MUA NGAY (đã đối chiếu raw 04/12)
    availability = str(offers.get("availability", ""))
    if re.search(r"OutOfStock|Discontinued|SoldOut", availability):
        return None, "hết hàng (ld+json)"
    if re.search(r"PreOrder|BackOrder", availability):
        return None, "đặt trước (chưa bán, giá có cọc)"
    name = prod.get("name") or ""
    if re.search(r"BHĐT|\bcũ\b|trưng bày|like new|\bdemo\b", name, re.I):
        return None, "máy cũ / trưng bày / đã kích hoạt"
    price = offers.get("price")
    if not price or float(price) <= 0:
        if gone:
            return None, "ngừng kinh doanh"
        return None, "không có giá"

    # bảng thông số: nhãn -> danh sách giá trị
    specs = {}
    for tr in soup.select("tr"):
        th = tr.find("th")
        td = tr.find("td")
        if th and td:
            label = th.get_text(strip=True)
            specs.setdefault(label, []).append(td.get_text(" ", strip=True))

    def spec(label, i=0):
        values = specs.get(label, [])
        if len(values) > i:
            return values[i]
        if i == 0:
            return quick.get(label)
        return None

    slug = url.rstrip("/").split("/")[-1]
    # "-8-8gb-" = RAM "8+8GB" (RAM thật + RAM ảo) -> chỉ giữ RAM thật
    #    Cắt khi tên có "8+8GB" hoặc số đó không phải số model (tránh cắt nhầm "Tiger 12 12GB")
    family = slug
    pname = prod.get("name") or ""
    m = re.search(r"-(\d+)-\1gb-", slug)
    if m:
        head = pname.split("(")[0]
        if re.search(r"(\d+)\s*\+\s*\1\s*GB", pname, re.I) or not re.search(rf"\b{m.group(1)}\b", head):
            family = slug[:m.start()] + f"-{m.group(1)}gb-" + slug[m.end():]
    family = re.sub(r"(-\d+gb)?-\d+(gb|tb)$", "", family)

    m = re.search(r"(\d+)\s*[x×]\s*(\d+)", spec("Độ phân giải") or "")
    if m:
        res_w, res_h = sorted(map(int, m.groups()))
    else:
        res_w, res_h = None, None

    chip = spec("Vi xử lý")
    if chip:
        chip = re.sub(r"\(.*?\)", "", chip)
        chip = re.sub(r"^Chip\s+|\s+dành cho Galaxy", "", chip, flags=re.I).strip()

    cam = spec("Độ phân giải camera", 0)
    rear = max_mp(cam)
    front_text = spec("Độ phân giải camera", 1)
    front = find(r"(\d+)\s*MP", front_text)
    if front_text and cam and front_text.strip() == cam.strip():
        front = None   # trang chép nhầm camera sau vào ô camera trước
    if rear == "0":
        rear = None
    if front == "0":
        front = None

    battery = find(r"(\d{4,5})\s*mAh", spec("Dung lượng pin sản phẩm"))
    if battery is None:
        dl_text = " ".join(dl.get_text(" ") for dl in soup.find_all("dl"))
        battery = find(r"(\d{4,5})\s*mAh", dl_text)

    charge = find(r"sạc\s+(?:siêu\s+)?nhanh\s+(?:[\w-]+\s+){0,3}?(\d{2,3})\s*W\b", page_text(soup))

    screen_size = find(r"(\d+(?:[.,]\d+)?)", spec("Kích thước màn hình"))
    if screen_size:
        screen_size = screen_size.replace(",", ".")

    network = spec("Mạng di động")
    has_5g = None
    if network is not None:
        has_5g = int("5G" in network)

    has_ois = None
    if cam and "OIS" in cam:
        has_ois = 1

    os_name = re.sub(r"\s*[（(].*?[）)]", "", spec("Hệ điều hành") or "")
    if os_name == "":
        os_name = None

    brand = prod.get("brand")
    if isinstance(brand, dict):
        brand = brand.get("name")

    row = dict.fromkeys(COLUMNS)
    row["offer_id"] = "hoangha__" + slug
    row["model_family_id"] = family
    row["variant_id"] = slug
    row["model_name"] = prod.get("name")
    row["brand"] = brand
    row["chipset"] = chip
    row["ram_gb"] = to_gb(spec("RAM"))
    row["storage_gb"] = to_gb(spec("Bộ nhớ trong"))
    row["screen_size"] = screen_size
    row["screen_type"] = spec("Công nghệ màn hình")
    row["resolution_width"] = res_w
    row["resolution_height"] = res_h
    row["refresh_rate"] = find(r"(\d+)", spec("Tần số quét (Hz)"))
    row["rear_camera_mp"] = rear
    row["front_camera_mp"] = front
    row["battery_mah"] = battery
    row["charging_watt"] = charge
    row["has_5g"] = has_5g
    row["has_ois"] = has_ois
    row["is_foldable"] = int(bool(re.search(r"fold|flip", slug)))
    row["os"] = os_name
    row["retailer"] = "hoangha"
    row["collected_at"] = TODAY
    row["source_url"] = url
    row["sale_price_vnd"] = int(float(price))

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

    urls = (RAW / "phone_urls.txt").read_text(encoding="utf-8").split()
    urls = [u for u in urls if not u.endswith("-cu")]  # bỏ máy cũ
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

    name = "hoangha"
    if n > 0:
        name = "hoangha_sample"
    print("đã lưu:", save_interim(rows, name))


if __name__ == "__main__":
    main()
