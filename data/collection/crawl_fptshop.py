"""Clean v3 FPT Shop collector & mapper following SmartPrice DATA_SCHEMA v0.1.

Đọc trực tiếp drawer Thông số kỹ thuật (`#shortcut` -> `#drawer-container-body [id^='spec-item-']`)
dưới dạng bộ 3 `(group, label, value)` kết hợp `initialState` (RSC) + `ld+json` (đã loại bỏ PII).
"""
from __future__ import annotations

import argparse
import csv
import html as html_lib
import json
import os
import random
import re
import sys
import tempfile
import time
import unicodedata
import xml.etree.ElementTree as ET
from datetime import date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import requests

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from smartprice.config import COLUMNS, FEATURES  # noqa: E402

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

BASE_URL = "https://fptshop.com.vn"
ROBOTS_URL = f"{BASE_URL}/robots.txt"
SITEMAP_URL = f"{BASE_URL}/sitemap.xml"
CATEGORY_URL = f"{BASE_URL}/dien-thoai"
RETAILER_NAME = "FPT Shop"
RETAILER_SLUG = "fptshop"
RAW_ROOT = ROOT / "data" / "raw" / RETAILER_SLUG
INTERIM_PATH = ROOT / "data" / "interim" / f"{RETAILER_SLUG}.csv"

USER_AGENT = "SmartPriceAcademicBot/1.0 (student data quality project)"
DEFAULT_DELAY_SEC = 2.5
DEFAULT_JITTER_SEC = 1.5
REQUEST_TIMEOUT = (10, 20)
SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
REF_RE = re.compile(r"^\$([0-9a-fA-F]+)$")
TAG_RE = re.compile(r"<[^>]+>")
LD_JSON_RE = re.compile(
    r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
    re.DOTALL | re.IGNORECASE,
)
PRODUCT_URL_RE = re.compile(r"^https://fptshop\.com\.vn/dien-thoai/([a-z0-9-]+)$")
BLOCK_MARKERS = ("captcha", "cf-challenge", "verify you are human", "attention required")

BRAND_NORMALIZE = {
    "oppo": "OPPO",
    "xiaomi": "Xiaomi",
    "samsung": "Samsung",
    "apple": "Apple",
    "vivo": "vivo",
    "realme": "realme",
    "honor": "Honor",
    "nubia": "Nubia",
    "tecno": "Tecno",
    "infinix": "Infinix",
    "itel": "Itel",
    "benco": "Benco",
    "nokia": "Nokia",
    "motorola": "Motorola",
    "sony": "Sony",
    "asus": "ASUS",
    "google": "Google",
    "nothing": "Nothing",
    "oneplus": "OnePlus",
    "huawei": "Huawei",
    "tcl": "TCL",
}

NON_PRODUCT_SLUGS = {
    "iphone", "apple", "samsung", "xiaomi", "oppo", "vivo", "realme", "honor", "nubia",
    "nokia", "tecno", "infinix", "itel", "masstel", "benco", "tcl", "motorola", "sony",
    "asus", "google", "nothing", "poco", "redmi", "gaming", "pin-trau", "chup-anh-dep",
    "5g", "4g", "gia-re", "gap", "man-hinh-gap", "ai", "moi-nhat", "cu", "may-cu",
    "phu-kien", "ho-tro-5g", "cau-hinh-cao", "pin-khung", "pho-thong", "cu-gia-re",
    "xiaomi-poco-series",
}

CHARGE_PRIORITY = (
    "hỗ trợ sạc tối đa",
    "công suất sạc tối đa",
    "công suất sạc",
    "sạc nhanh",
    "sạc có dây",
    "sạc",
)


def clean_text(val: Any) -> str:
    """Giải mã HTML entities, bỏ thẻ HTML thừa, chuẩn hóa Unicode NFC và khoảng trắng."""
    if val is None:
        return ""
    s = html_lib.unescape(str(val))
    s = TAG_RE.sub(" ", s)
    s = unicodedata.normalize("NFC", s).strip()
    return re.sub(r"\s+", " ", s)


def to_slug(text: str) -> str:
    s = clean_text(text).lower().replace("đ", "d")
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


def normalize_brand(raw: Any) -> str:
    b = clean_text(raw)
    if not b:
        return ""
    return BRAND_NORMALIZE.get(b.lower(), b)


def make_run_dir() -> Path:
    run_id = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    run_dir = RAW_ROOT / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    return run_dir




RUN_TIMESTAMP_RE = re.compile(r"(\d{8})_(\d{6})(?:_(\d+))?")

def latest_raw_run(raw_root: Path) -> Path | None:
    """Return the newest timestamped run folder; do not combine older runs."""
    runs = []
    if raw_root.exists():
        for folder in raw_root.iterdir():
            match = RUN_TIMESTAMP_RE.search(folder.name)
            if folder.is_dir() and match:
                key = (match.group(1), match.group(2), match.group(3) or "")
                runs.append((key, folder))
    return max(runs, default=(None, None), key=lambda item: item[0])[1]

def validate_raw_inputs(args: argparse.Namespace) -> None:
    latest = latest_raw_run(RAW_ROOT)
    if args.resume_from:
        if latest is None:
            raise SystemExit(f"No timestamped raw run exists in {RAW_ROOT}; cannot resume.")
        checkpoint = Path(args.resume_from).resolve()
        if latest.resolve() not in checkpoint.parents:
            raise SystemExit(f"Resume input must be inside the latest raw run only: {latest}")
        if not checkpoint.is_file():
            raise SystemExit(f"Resume file does not exist: {checkpoint}")
    for value in (getattr(args, "urls", None), getattr(args, "sitemap", None)):
        if not value:
            continue
        path = Path(value).resolve()
        if RAW_ROOT.resolve() in path.parents:
            if latest is None:
                raise SystemExit(f"No timestamped raw run exists in {RAW_ROOT}; refusing raw input.")
            if latest.resolve() not in path.parents:
                raise SystemExit(f"Raw input must come from the latest raw run only: {latest}")


def make_session() -> requests.Session:
    s = requests.Session()
    s.headers.update(
        {
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,text/plain,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "vi-VN,vi;q=0.9,en;q=0.6",
        }
    )
    return s


def decode_utf8(resp: requests.Response) -> str:
    return unicodedata.normalize("NFC", resp.content.decode("utf-8", errors="replace"))


def detect_block(status_code: int, text: str) -> str | None:
    if status_code in (403, 429, 503):
        return f"HTTP {status_code}"
    head = text[:5000].lower()
    for marker in BLOCK_MARKERS:
        if marker in head:
            return f"Block/challenge marker: {marker}"
    return None


def fetch_and_parse_robots(session: requests.Session, run_dir: Path) -> tuple[RobotFileParser, str]:
    resp = session.get(ROBOTS_URL, timeout=REQUEST_TIMEOUT)
    text = decode_utf8(resp)
    (run_dir / "robots.txt").write_text(text, encoding="utf-8")
    if resp.status_code != 200:
        raise RuntimeError(f"Không tải được robots.txt (HTTP {resp.status_code}). Dừng an toàn.")
    rp = RobotFileParser()
    rp.parse(text.splitlines())
    return rp, text


def can_crawl(rp: RobotFileParser, url: str) -> bool:
    return rp.can_fetch(USER_AGENT, url) and rp.can_fetch("*", url)


def effective_base_delay(rp: RobotFileParser, requested_delay: float) -> float:
    crawl_delay = rp.crawl_delay("*")
    if crawl_delay is not None:
        return max(requested_delay, float(crawl_delay))
    return max(requested_delay, DEFAULT_DELAY_SEC)


def sleep_polite(base_delay: float, jitter: float = DEFAULT_JITTER_SEC) -> None:
    time.sleep(random.uniform(base_delay, base_delay + max(0.0, jitter)))


def resolve_deep(
    obj: Any,
    chunks: dict[str, Any],
    max_depth: int = 40,
    depth: int = 0,
    seen: frozenset[str] = frozenset(),
) -> Any:
    if depth > max_depth:
        return obj
    if isinstance(obj, str):
        m = REF_RE.match(obj)
        if m and m.group(1) in chunks and m.group(1) not in seen:
            cid = m.group(1)
            return resolve_deep(chunks[cid], chunks, max_depth, depth + 1, seen | {cid})
        return obj
    if isinstance(obj, list):
        return [resolve_deep(x, chunks, max_depth, depth + 1, seen) for x in obj]
    if isinstance(obj, dict):
        return {k: resolve_deep(v, chunks, max_depth, depth + 1, seen) for k, v in obj.items()}
    return obj


def find_initial_state(obj: Any) -> dict[str, Any] | None:
    if isinstance(obj, dict):
        if "initialState" in obj and isinstance(obj["initialState"], dict):
            return obj["initialState"]
        for v in obj.values():
            found = find_initial_state(v)
            if found is not None:
                return found
    elif isinstance(obj, list):
        for item in obj:
            found = find_initial_state(item)
            if found is not None:
                return found
    return None


def extract_ld_json_blocks(html: str) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Trích @type=Product (bỏ review/author PII) và @type=BreadcrumbList."""
    product_ld: dict[str, Any] | None = None
    breadcrumb_ld: dict[str, Any] | None = None
    for raw in LD_JSON_RE.findall(html):
        try:
            data = json.loads(raw.strip())
        except json.JSONDecodeError:
            continue
        items = data if isinstance(data, list) else [data]
        for item in items:
            if not isinstance(item, dict):
                continue
            t = item.get("@type")
            if t == "Product" and product_ld is None:
                product_ld = {
                    k: v
                    for k, v in item.items()
                    if k not in ("review", "aggregateRating", "author")
                }
            elif t == "BreadcrumbList" and breadcrumb_ld is None:
                breadcrumb_ld = item
    return product_ld, breadcrumb_ld


# ----------------- Parsers & Normalizers (DATA_SCHEMA v0.1) -----------------

def parse_vn_int(num_str: str) -> int:
    return int(re.sub(r"[.,\s]", "", num_str))


def parse_price_vnd(val: Any) -> int | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        v = int(round(val))
        return v if v > 0 else None
    s = clean_text(val).lower()
    if not s or any(k in s for k in ("liên hệ", "ngừng kinh doanh", "sắp về", "tạm hết", "trả góp")):
        return None
    m_tr = re.search(r"(\d+[.,]?\d*)\s*triệu", s)
    if m_tr:
        v = int(round(float(m_tr.group(1).replace(",", ".")) * 1_000_000))
        return v if v > 0 else None
    digits = re.sub(r"[^\d]", "", s)
    if not digits:
        return None
    v = int(digits)
    return v if v > 0 else None


def parse_physical_ram_gb(raw: Any) -> str:
    """Chỉ lấy RAM vật lý, loại bỏ phần '+ X GB mở rộng / RAM ảo'."""
    s = clean_text(raw).upper()
    if not s:
        return ""
    s = re.split(r"\+|MỞ RỘNG|RAM ẢO|ẢO", s)[0]
    m = re.search(r"\b(\d+(?:[.,]\d+)?)\s*GB\b", s)
    if not m:
        return ""
    v = float(m.group(1).replace(",", "."))
    if not (1 <= v <= 32):
        return ""
    return str(int(v)) if v.is_integer() else str(round(v, 2))


def parse_storage_gb(raw: Any) -> str:
    """Quy ước repo: 1 TB = 1024 GB."""
    s = clean_text(raw).upper()
    if not s:
        return ""
    if re.fullmatch(r"\d+(?:[.,]\d+)?", s):
        iv = int(round(float(s.replace(",", "."))))
        return str(iv) if 8 <= iv <= 4096 else ""
    m = re.search(r"\b(\d+(?:[.,]\d+)?)\s*(TB|GB)\b", s)
    if not m:
        return ""
    num = float(m.group(1).replace(",", "."))
    iv = int(round(num * 1024 if m.group(2) == "TB" else num))
    return str(iv) if 8 <= iv <= 4096 else ""


def extract_ram_storage_from_name(name: str) -> tuple[str, str]:
    s = clean_text(name).upper()
    m = re.search(r"\b(\d+)\s*GB\s*[/\- ]+\s*(\d+)\s*(GB|TB)\b", s)
    if m:
        ram = int(m.group(1))
        st_num = int(m.group(2))
        storage = st_num * 1024 if m.group(3) == "TB" else st_num
        return (str(ram) if 1 <= ram <= 32 else "", str(storage) if 8 <= storage <= 4096 else "")
    m2 = re.findall(r"\b(\d+)\s*(TB|GB)\b", s)
    for num_s, unit in reversed(m2):
        val = int(num_s) * (1024 if unit == "TB" else 1)
        if 32 <= val <= 4096:
            return "", str(val)
    return "", ""


def parse_screen_size(raw: Any) -> str:
    s = clean_text(raw)
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*inch\b", s, re.IGNORECASE)
    if not m:
        m = re.search(r"(\d+(?:[.,]\d+)?)", s)
    if not m:
        return ""
    v = float(m.group(1).replace(",", "."))
    # Keep sub-3-inch values long enough to identify and reject basic phones.
    if not (0.8 <= v <= 12.0):
        return ""
    return str(int(v)) if v.is_integer() else str(round(v, 2))


def parse_screen_type(raw: Any) -> str:
    s = clean_text(raw)
    if not s:
        return ""
    m = re.search(
        r"(Super Retina XDR OLED|Dynamic LTPO AMOLED 2X|Dynamic AMOLED 2X|LTPO AMOLED|LTPO OLED|Super AMOLED|Fluid AMOLED|AMOLED|OLED|IPS LCD|PLS LCD|TFT LCD|LTPS LCD|LCD)",
        s,
        re.IGNORECASE,
    )
    if m:
        return m.group(1)
    # Seller labels such as FHD+, 2K+ and QQVGA describe resolution, not panel technology.
    return ""


def parse_resolution(raw: Any) -> tuple[str, str]:
    s = clean_text(raw).lower().replace("×", "x")
    m = re.search(r"(\d{1,2}[.,]\d{3}|\d{3,5})\s*x\s*(\d{1,2}[.,]\d{3}|\d{3,5})", s)
    if not m:
        return "", ""
    a, b = parse_vn_int(m.group(1)), parse_vn_int(m.group(2))
    if min(a, b) < 200 or max(a, b) > 10000:
        return "", ""
    return str(min(a, b)), str(max(a, b))


def parse_refresh_rate(raw: Any) -> str:
    m = re.search(r"(\d{2,3})\s*Hz\b", clean_text(raw), re.IGNORECASE)
    if not m:
        return ""
    v = int(m.group(1))
    return str(v) if 30 <= v <= 240 else ""


def parse_camera_mp(raw: Any) -> str:
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*MP\b", clean_text(raw), re.IGNORECASE)
    if not m:
        return ""
    v = float(m.group(1).replace(",", "."))
    if not (1 <= v <= 300):
        return ""
    return str(int(v)) if v.is_integer() else str(round(v, 2))


def parse_battery_mah(raw: Any) -> str:
    m = re.search(r"(\d{1,2}[.,]\d{3}|\d{3,5})\s*mAh\b", clean_text(raw), re.IGNORECASE)
    if not m:
        return ""
    v = parse_vn_int(m.group(1))
    return str(v) if 500 <= v <= 25000 else ""


def parse_charging_watt(raw: Any) -> str:
    wired = re.split(
        r";\s*(?:magsafe|qi2?|sạc không dây|không dây|sạc ngược)",
        clean_text(raw),
        flags=re.IGNORECASE,
    )[0]
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*W\b", wired, re.IGNORECASE)
    if not m:
        return ""
    v = float(m.group(1).replace(",", "."))
    if not (1 <= v <= 300):
        return ""
    return str(int(v)) if v.is_integer() else str(round(v, 2))


def parse_chipset(raw: Any) -> str:
    s = clean_text(raw)
    if not s or s.casefold() in {"đang cập nhật", "chưa cập nhật", "n/a", "unknown", "-"}:
        return ""
    s = re.sub(r"\s*\([^)]*\)", "", s)
    s = re.split(
        r",\s*(?:tiến trình|cpu|gpu|neural|xung nhịp|tốc độ|lõi|nhân|\d+\s*(?:nm|lõi|nhân|ghz))",
        s,
        flags=re.IGNORECASE,
    )[0]
    return s.split(",")[0].strip(" ;,")


def parse_release_year(raw: Any, max_year: int) -> str:
    m = re.search(r"\b(19\d{2}|20\d{2})\b", clean_text(raw))
    if not m:
        return ""
    y = int(m.group(1))
    return str(y) if 1990 <= y <= max_year else ""


def normalize_os(raw: Any) -> str:
    s = clean_text(raw)
    if not s:
        return ""
    low = s.lower()
    # Dùng \b để tránh khớp nhầm 'ios' bên trong 'HiOS' (Tecno)
    if re.search(r"\b(?:ios|iphone)\b", low):
        return "iOS"
    if any(
        k in low
        for k in (
            "android", "hyperos", "one ui", "coloros", "originos",
            "miui", "hios", "magicos", "xos", "funtouch", "realme ui",
        )
    ):
        return "Android"
    if "harmony" in low:
        return "HarmonyOS"
    return s


def parse_has_5g(raw: Any) -> str:
    low = clean_text(raw).lower()
    if not low:
        return ""
    if re.search(r"không hỗ trợ 5g|chỉ hỗ trợ 4g", low):
        return "0"
    if re.search(r"\b5g\b", low):
        return "1"
    if re.search(r"\b(?:4g|3g|2g|lte)\b", low):
        return "0"
    return ""


def parse_has_ois(raw: Any) -> str:
    low = clean_text(raw).lower()
    if not low:
        return ""
    if re.search(r"không\s+(?:hỗ trợ|có)?\s*(?:ois|chống rung quang học)", low):
        return "0"
    if re.search(r"\bois\b|chống rung quang học", low):
        return "1"
    return ""


def parse_is_foldable(raw: Any) -> str:
    low = clean_text(raw).lower()
    if not low:
        return ""
    if re.search(r"màn hình gập|foldable|điện thoại gập|thiết kế gập|kiểu dáng gập", low):
        return "1"
    if re.search(r"\bthanh\b|nguyên khối|không gập", low):
        return "0"
    return ""


# ----------------- Extractors (Drawer 3 tầng + SSR fallback) -----------------

def _extract_highlight_map(init: dict[str, Any]) -> dict[str, str]:
    out: dict[str, str] = {}
    highlights = init.get("productAttributeHighlight") or []
    if not isinstance(highlights, list):
        return out
    for item in highlights:
        if not isinstance(item, dict):
            continue
        pname = clean_text(item.get("propertyName"))
        vals = item.get("value")
        if not pname or not isinstance(vals, list):
            continue
        for v in vals:
            if isinstance(v, dict) and v.get("isSelected") is True:
                sv = clean_text(v.get("value"))
                if sv:
                    out[pname] = sv
                    break
    return out


def _extract_ld_props(product_ld: dict[str, Any] | None) -> dict[str, str]:
    out: dict[str, str] = {}
    if not product_ld:
        return out
    for item in product_ld.get("additionalProperty") or []:
        if not isinstance(item, dict):
            continue
        k = clean_text(item.get("name"))
        v = clean_text(item.get("value"))
        if k and v:
            out[k] = v
    return out


def _brand_from_breadcrumb(breadcrumb_ld: dict[str, Any] | None) -> str:
    if not breadcrumb_ld:
        return ""
    for item in breadcrumb_ld.get("itemListElement") or []:
        if isinstance(item, dict) and item.get("position") == 3:
            name = clean_text(item.get("name"))
            name = re.sub(r"^Điện thoại\s+", "", name, flags=re.IGNORECASE).strip()
            if name and name.lower() != "điện thoại":
                return name
    return ""


def map_spec_items(spec_items: list[dict[str, str]], max_year: int) -> tuple[dict[str, str], list[str]]:
    """Ánh xạ bộ 3 `{group, label, value}` từ `#drawer-container-body` sang field chuẩn."""
    out: dict[str, str] = {}
    unmatched: list[str] = []
    charge_candidates: list[tuple[int, str]] = []

    for item in spec_items:
        g = clean_text(item.get("group")).lower()
        k = clean_text(item.get("label")).lower()
        v = clean_text(item.get("value"))
        if not k or not v:
            continue
        matched = False

        if "ra mắt" in k:
            if y := parse_release_year(v, max_year):
                out.setdefault("release_year", y)
            matched = True
        elif "thiết kế" in g and ("kiểu dáng" in k or "thiết kế" in k):
            if fd := parse_is_foldable(v):
                out.setdefault("is_foldable", fd)
                matched = True
        elif k in ("phiên bản cpu", "chipset", "vi xử lý", "chip", "chip xử lý", "bộ xử lý"):
            if chip := parse_chipset(v):
                out.setdefault("chipset", chip)
            matched = True
        elif (g == "ram" or "bộ nhớ ram" in k or k == "ram") and "loại ram" not in k:
            if r_val := parse_physical_ram_gb(v):
                out.setdefault("ram_gb", r_val)
            matched = True
        elif "dung lượng (rom)" in k or "bộ nhớ trong" in k or k == "rom":
            if s_val := parse_storage_gb(v):
                out.setdefault("storage_gb", s_val)
            matched = True
        elif "màn hình" in g or k in ("kích thước màn hình", "công nghệ màn hình", "tấm nền", "tần số quét"):
            if "kích thước màn hình" in k:
                if ss := parse_screen_size(v):
                    out.setdefault("screen_size", ss)
                matched = True
            elif "công nghệ màn hình" in k or "tấm nền" in k:
                if st := parse_screen_type(v):
                    out.setdefault("screen_type", st)
                matched = True
            elif "độ phân giải" in k:
                rw, rh = parse_resolution(v)
                if rw:
                    out.setdefault("resolution_width", rw)
                    out.setdefault("resolution_height", rh)
                matched = True
            elif "tần số quét" in k:
                if rr := parse_refresh_rate(v):
                    out.setdefault("refresh_rate", rr)
                matched = True
            elif "chuẩn màn hình" in k:
                matched = True  # ưu tiên số pixel thật thay vì nhãn chữ FHD+/2K+
        elif "camera sau" in g or k in ("camera sau", "camera chính"):
            if (
                "độ phân giải" in k
                or "resolution" in k
                or k in ("camera sau", "camera chính")
                or "camera 1" in k
                or "máy ảnh 1" in k
            ):
                if rc := parse_camera_mp(v):
                    out.setdefault("rear_camera_mp", rc)
                matched = True
            if "chống rung" in k or "ois" in k or "tính năng" in k or "quay phim" in k:
                if ois := parse_has_ois(v):
                    out["has_ois"] = "1" if ois == "1" else out.get("has_ois", ois)
                matched = True
            elif "ois" in v.lower() or "chống rung quang học" in v.lower():
                if ois := parse_has_ois(v):
                    out["has_ois"] = "1" if ois == "1" else out.get("has_ois", ois)
        elif "selfie" in g or "camera trước" in g or k in ("camera trước", "camera selfie"):
            if (
                "độ phân giải" in k
                or "resolution" in k
                or k in ("camera trước", "camera selfie")
                or "camera selfie 1" in k
            ):
                if fc := parse_camera_mp(v):
                    out.setdefault("front_camera_mp", fc)
                matched = True
        elif "hỗ trợ mạng" in k or "mạng di động" in k or ("kết nối" in g and "mạng" in k):
            if g5 := parse_has_5g(v):
                out.setdefault("has_5g", g5)
            matched = True
        elif "dung lượng pin" in k or (g.startswith("thông tin pin") and k == "pin"):
            if bm := parse_battery_mah(v):
                out.setdefault("battery_mah", bm)
            matched = True
        elif (
            "sạc" in k
            and "củ sạc kèm máy" not in k
            and "không dây" not in k
            and "ngược" not in k
            and "magsafe" not in k
        ):
            cw = parse_charging_watt(v)
            if cw:
                pri = 50
                for idx, pk in enumerate(CHARGE_PRIORITY):
                    if pk in k:
                        pri = idx
                        break
                charge_candidates.append((pri, cw))
                matched = True
        elif ("hệ điều hành" in g and k in ("os", "hệ điều hành", "phiên bản")) or k in ("hệ điều hành", "phiên bản hệ điều hành"):
            if os_v := normalize_os(v):
                out.setdefault("os", os_v)
            matched = True

        if not matched and ("chống rung" in k or "ois" in k):
            if ois := parse_has_ois(v):
                out["has_ois"] = "1" if ois == "1" else out.get("has_ois", ois)
                matched = True

        if not matched:
            unmatched.append(f"{item.get('group', '')}::{item.get('label', '')}".strip(":"))

    if charge_candidates:
        charge_candidates.sort(key=lambda x: x[0])
        out["charging_watt"] = charge_candidates[0][1]

    return out, unmatched


def _pick_family_slug(init: dict[str, Any], canonical_url: str, upc_display: str, fallback_name: str) -> str:
    upc = (init.get("productDetail") or {}).get("upc") or {}
    raw_slug = clean_text(upc.get("slug"))
    if raw_slug:
        raw_slug = raw_slug.split("?", 1)[0].strip("/")
        if raw_slug.startswith("dien-thoai/"):
            raw_slug = raw_slug[len("dien-thoai/"):]
        slug = to_slug(raw_slug)
    else:
        path = urlparse(canonical_url).path.strip("/")
        if path.startswith("dien-thoai/"):
            slug = to_slug(path[len("dien-thoai/"):])
        else:
            slug = to_slug(re.sub(r"\b\d+\s*(?:GB|TB)\b", "", fallback_name, flags=re.IGNORECASE))

    # Gộp hậu tố RAM/ROM dính trên URL (vd: honor-600-12gb -> honor-600)
    slug = re.sub(r"-(?:\d+gb|\d+tb)(?:-\d+(?:gb|tb))?$", "", slug)
    # Đồng nhất hậu tố -5g khi tên dòng máy ghi rõ 5G
    if re.search(r"\b5G\b", upc_display, re.IGNORECASE) and not slug.endswith("-5g"):
        slug = f"{slug}-5g"
    return slug


def _group_skus_by_variant(init: dict[str, Any], product_ld: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Gom nhóm SKU cùng cấu hình RAM/ROM để không nhân bản theo màu sắc."""
    variants_node = init.get("variants") or {}
    sku_slugs = variants_node.get("skuSlugs") or []
    rom_by_sku: dict[str, str] = {}
    for ss in sku_slugs:
        if not isinstance(ss, dict):
            continue
        code = clean_text(ss.get("sku"))
        for attr in ss.get("attributes") or []:
            key = (attr or {}).get("key") or {}
            if clean_text(key.get("propertyName")).lower() == "rom":
                rom_by_sku[code] = clean_text(key.get("displayValue") or key.get("value"))

    adv = init.get("productAdvanceInfo") or {}
    default_sku_code = clean_text(adv.get("sku") or variants_node.get("sku"))
    adv_final_price = parse_price_vnd(adv.get("finalPrice"))
    ld_price = parse_price_vnd(((product_ld or {}).get("offers") or {}).get("price"))

    skus = (variants_node.get("variantResult") or {}).get("skus") or []
    if not isinstance(skus, list) or not skus:
        fallback_name = clean_text(
            variants_node.get("skuDisplayName")
            or ((init.get("productDetail") or {}).get("upc") or {}).get("displayName")
            or (product_ld or {}).get("name")
        )
        price = adv_final_price or ld_price
        if not price:
            return []
        r_name, s_name = extract_ram_storage_from_name(fallback_name)
        return [{
            "sku": default_sku_code,
            "display_name": fallback_name,
            "ram_gb": r_name,
            "storage_gb": s_name,
            "price_vnd": price,
            "price_source": "productAdvanceInfo.finalPrice" if adv_final_price else "ld+json.offers.price",
            "is_default": True,
            "color_count": 1,
        }]

    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for sk in skus:
        if not isinstance(sk, dict):
            continue
        code = clean_text(sk.get("code"))
        disp = clean_text(sk.get("displayName") or sk.get("name"))
        r_name, s_name = extract_ram_storage_from_name(disp)
        storage_gb = parse_storage_gb(rom_by_sku.get(code, "")) or s_name
        is_def = bool(sk.get("isDefaultSku")) or (bool(default_sku_code) and code == default_sku_code)
        if is_def and adv_final_price:
            price = adv_final_price
            price_source = "productAdvanceInfo.finalPrice"
        else:
            price = parse_price_vnd(sk.get("price"))
            price_source = "variantResult.skus.price"
            if price is None and is_def and ld_price:
                price = ld_price
                price_source = "ld+json.offers.price"
        if price is None:
            continue
        inv = sk.get("inventory")
        in_stock = isinstance(inv, (int, float)) and inv > 0
        groups.setdefault((r_name, storage_gb), []).append({
            "sku": code,
            "display_name": disp,
            "ram_gb": r_name,
            "storage_gb": storage_gb,
            "price_vnd": price,
            "price_source": price_source,
            "is_default": is_def,
            "in_stock": in_stock,
        })

    selected: list[dict[str, Any]] = []
    for (_, _), items in groups.items():
        chosen = sorted(
            items,
            key=lambda x: (not x["is_default"], not x["in_stock"], x["price_vnd"], x["sku"]),
        )[0]
        chosen["color_count"] = len(items)
        chosen["min_price_vnd"] = min(x["price_vnd"] for x in items)
        chosen["max_price_vnd"] = max(x["price_vnd"] for x in items)
        selected.append(chosen)
    return selected




# Small Next.js RSC reader kept here so this crawler runs by itself.

PUSH_RE = re.compile(
    r'self\.__next_f\.push\(\[\s*1\s*,\s*("(?:\\.|[^"\\])*")\s*\]\)',
    re.DOTALL,
)

ID_RE = re.compile(r"^([0-9a-fA-F]+):")

TEXT_HDR_RE = re.compile(r"^T([0-9a-fA-F]+),")

def extract_flight_stream(html: str) -> str:
    """Nối toàn bộ chuỗi bên trong self.__next_f.push([1, '...']) theo đúng thứ tự."""
    parts: list[str] = []
    for m in PUSH_RE.finditer(html):
        try:
            parts.append(json.loads(m.group(1)))
        except json.JSONDecodeError:
            continue
    return "".join(parts)

def parse_flight_chunks(stream: str) -> dict[str, Any]:
    """Tách các dòng `<hex_id>:<json>` hoặc `<hex_id>:T<hex_len>,<text>` (tính theo UTF-8 bytes)."""
    chunks: dict[str, Any] = {}
    i, n = 0, len(stream)
    while i < n:
        if stream[i] in "\r\n":
            i += 1
            continue
        m = ID_RE.match(stream[i:])
        if not m:
            nl = stream.find("\n", i)
            if nl == -1:
                break
            i = nl + 1
            continue
        cid = m.group(1)
        pos = i + m.end()

        tm = TEXT_HDR_RE.match(stream[pos:])
        if tm:
            byte_len = int(tm.group(1), 16)
            pos += tm.end()
            acc: list[str] = []
            used = 0
            while pos < n and used < byte_len:
                ch = stream[pos]
                used += len(ch.encode("utf-8"))
                acc.append(ch)
                pos += 1
            chunks[cid] = "".join(acc)
            i = pos
            continue

        nl = stream.find("\n", pos)
        if nl == -1:
            body = stream[pos:]
            i = n
        else:
            body = stream[pos:nl]
            i = nl + 1

        body = body.strip()
        if not body:
            continue
        try:
            chunks[cid] = json.loads(body)
        except json.JSONDecodeError:
            chunks[cid] = body
    return chunks

def extract_page_records(
    url: str,
    html: str,
    collected_day: str,
    spec_items: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    """Trả về bản ghi raw sạch PII + các dòng canonical 26 cột đạt >= 5 feature nghiệp vụ."""
    product_ld, breadcrumb_ld = extract_ld_json_blocks(html)
    stream = extract_flight_stream(html)
    chunks = parse_flight_chunks(stream)
    init = None
    if "f" in chunks:
        init = find_initial_state(resolve_deep(chunks["f"], chunks, max_depth=35))
    if init is None:
        for raw in chunks.values():
            if isinstance(raw, (dict, list)) and "initialState" in json.dumps(raw, ensure_ascii=False):
                init = find_initial_state(resolve_deep(raw, chunks, max_depth=35))
                if init is not None:
                    break

    if init is None:
        return {"status": "no_initial_state", "url": url, "rows": [], "unmatched_labels": []}

    adv = init.get("productAdvanceInfo") or {}
    industry = clean_text((adv.get("industry") or {}).get("name"))
    if industry and industry.lower() != "điện thoại":
        return {"status": f"skip_industry:{industry}", "url": url, "rows": [], "unmatched_labels": []}

    product_type_raw = clean_text((adv.get("productType") or {}).get("name"))
    if "phổ thông" in product_type_raw.lower():
        return {"status": f"skip_feature_phone:{product_type_raw}", "url": url, "rows": [], "unmatched_labels": []}

    brand = normalize_brand(
        clean_text((adv.get("brand") or {}).get("name"))
        or clean_text(((product_ld or {}).get("brand") or {}).get("name"))
        or _brand_from_breadcrumb(breadcrumb_ld)
    )
    hl = _extract_highlight_map(init)
    ld_props = _extract_ld_props(product_ld)
    max_year = int(collected_day[:4])
    mapped, unmatched = map_spec_items(spec_items or [], max_year)

    # A few FPT basic phones are categorized under Android and pass productType
    # filtering. Their explicitly published sub-3-inch screen is sufficient to
    # keep them out of this smartphone dataset.
    screen_size = mapped.get("screen_size") or parse_screen_size(
        hl.get("ScreenSize") or ld_props.get("Kích thước màn hình") or ""
    )
    if screen_size:
        try:
            if float(screen_size) < 3.0:
                return {"status": f"skip_non_smartphone_screen:{screen_size}", "url": url, "rows": [], "unmatched_labels": unmatched}
        except ValueError:
            pass

    os_val = mapped.get("os") or normalize_os(product_type_raw)
    if brand.lower() != "apple" and os_val == "iOS":
        os_val = ""
    if "phổ thông" in os_val.lower():
        return {"status": f"skip_feature_phone_os:{os_val}", "url": url, "rows": [], "unmatched_labels": unmatched}

    canonical_url = url.split("?", 1)[0]
    upc_display = clean_text(((init.get("productDetail") or {}).get("upc") or {}).get("displayName"))
    family_slug = _pick_family_slug(init, canonical_url, upc_display, upc_display or brand)

    variant_groups = _group_skus_by_variant(init, product_ld)
    if not variant_groups:
        return {"status": "no_valid_price", "url": url, "rows": [], "unmatched_labels": unmatched}

    rear_cam = mapped.get("rear_camera_mp") or parse_camera_mp(hl.get("Camera1Resolution") or ld_props.get("Camera") or "")
    has_5g = mapped.get("has_5g") or ("1" if re.search(r"\b5G\b", upc_display, re.IGNORECASE) else "")
    default_ram_fb = mapped.get("ram_gb") or parse_physical_ram_gb(hl.get("ram") or ld_props.get("RAM") or "")
    default_storage_fb = mapped.get("storage_gb", "")

    rows: list[dict[str, str]] = []
    dropped_low_feat = 0
    for vg in variant_groups:
        ram_gb = vg["ram_gb"] or (default_ram_fb if vg["is_default"] else "")
        storage_gb = vg["storage_gb"] or (default_storage_fb if vg["is_default"] else "")
        if not brand or not vg["display_name"]:
            continue
        if ram_gb and storage_gb:
            variant_id = f"{family_slug}-{ram_gb}-{storage_gb}"
        elif storage_gb:
            variant_id = f"{family_slug}-{storage_gb}"
        elif vg["sku"]:
            variant_id = f"{family_slug}-{to_slug(vg['sku'])}"
        else:
            variant_id = family_slug

        if not (SLUG_RE.match(family_slug) and SLUG_RE.match(variant_id)):
            continue

        row_url = canonical_url if vg["is_default"] else f"{canonical_url}?sku={vg['sku']}"
        row = {col: "" for col in COLUMNS}
        row.update(
            {
                "offer_id": f"{RETAILER_SLUG}__{variant_id}",
                "model_family_id": family_slug,
                "variant_id": variant_id,
                "model_name": vg["display_name"],
                "brand": brand,
                "chipset": mapped.get("chipset", ""),
                "ram_gb": ram_gb,
                "storage_gb": storage_gb,
                "screen_size": screen_size,
                "screen_type": mapped.get("screen_type", ""),
                "resolution_width": mapped.get("resolution_width", ""),
                "resolution_height": mapped.get("resolution_height", ""),
                "refresh_rate": mapped.get("refresh_rate", ""),
                "rear_camera_mp": rear_cam,
                "front_camera_mp": mapped.get("front_camera_mp", ""),
                "battery_mah": mapped.get("battery_mah", ""),
                "charging_watt": mapped.get("charging_watt", ""),
                "has_5g": has_5g,
                "has_ois": mapped.get("has_ois", ""),
                "is_foldable": mapped.get("is_foldable", ""),
                "os": os_val,
                "release_year": mapped.get("release_year", ""),
                "retailer": RETAILER_NAME,
                "collected_at": collected_day,
                "source_url": row_url,
                "sale_price_vnd": str(vg["price_vnd"]),
            }
        )
        if sum(1 for feat in FEATURES if row[feat] != "") < 5:
            dropped_low_feat += 1
            continue
        rows.append(row)

    if not rows:
        return {"status": f"skip_low_features:{dropped_low_feat}", "url": url, "rows": [], "unmatched_labels": unmatched}

    sanitized_raw = {
        "url": canonical_url,
        "collected_at": collected_day,
        "industry": industry,
        "brand": brand,
        "product_type": product_type_raw,
        "upc_code": clean_text(((init.get("productDetail") or {}).get("upc") or {}).get("code")),
        "upc_display": upc_display,
        "default_sku": clean_text(adv.get("sku")),
        "default_price_strikethrough": parse_price_vnd(adv.get("price")),
        "default_final_price": parse_price_vnd(adv.get("finalPrice")),
        "discontinued": bool((init.get("productDetail") or {}).get("discontinued")),
        "highlight_specs": hl,
        "ld_additional_property": ld_props,
        "spec_items": spec_items or [],
        "unmatched_labels": unmatched,
        "variant_groups": variant_groups,
    }
    return {"status": "ok", "url": url, "raw": sanitized_raw, "rows": rows, "unmatched_labels": unmatched}


# ----------------- Sitemap Discovery & Stratified Sampling -----------------

def is_candidate_product_url(url: str) -> bool:
    m = PRODUCT_URL_RE.match(url.strip())
    if not m:
        return False
    slug = m.group(1)
    if slug in NON_PRODUCT_SLUGS or slug.endswith("-series"):
        return False
    if slug.startswith(("dien-thoai-", "duoi-", "tu-", "tren-")):
        return False
    return True


def _parse_sitemap_locs(xml_text: str) -> tuple[list[str], list[str]]:
    root = ET.fromstring(xml_text)
    if root.tag.lower().endswith("sitemapindex"):
        return [el.text.strip() for el in root.findall(".//{*}loc") if el.text], []
    return [], [el.text.strip() for el in root.findall(".//{*}loc") if el.text]


def load_urls_from_sitemap(
    session: requests.Session | None,
    rp: RobotFileParser | None,
    sitemap_source: str,
    run_dir: Path,
    base_delay: float,
) -> list[str]:
    p = Path(sitemap_source)
    if p.exists():
        text = p.read_text(encoding="utf-8", errors="replace")
        _, urls = _parse_sitemap_locs(text)
        return sorted({u for u in urls if is_candidate_product_url(u)})

    if session is None or rp is None or not can_crawl(rp, sitemap_source):
        raise RuntimeError(f"robots.txt không cho phép hoặc thiếu session để đọc sitemap: {sitemap_source}")

    sleep_polite(base_delay, 0.5)
    resp = session.get(sitemap_source, timeout=REQUEST_TIMEOUT)
    text = decode_utf8(resp)
    block = detect_block(resp.status_code, text)
    if block:
        raise RuntimeError(f"Stopped safely: {block}")
    if resp.status_code != 200:
        raise RuntimeError(f"Không tải được sitemap ({resp.status_code}): {sitemap_source}")
    (run_dir / "sitemap_root.xml").write_text(text, encoding="utf-8")
    nested, urls = _parse_sitemap_locs(text)
    collected = [u for u in urls if is_candidate_product_url(u)]

    for idx, child_url in enumerate(nested, 1):
        # The root index contains hundreds of unrelated product maps. Read only
        # the declared phone map; other categories cannot add valid phone URLs.
        if "sitemap-dien-thoai" not in child_url.lower():
            continue
        if not can_crawl(rp, child_url):
            continue
        sleep_polite(base_delay, 0.5)
        r = session.get(child_url, timeout=REQUEST_TIMEOUT)
        child_text = decode_utf8(r)
        block = detect_block(r.status_code, child_text)
        if block:
            raise RuntimeError(f"Stopped safely: {block}")
        if r.status_code != 200:
            continue
        c_text = child_text
        (run_dir / f"sitemap_{idx:02d}.xml").write_text(c_text, encoding="utf-8")
        _, c_urls = _parse_sitemap_locs(c_text)
        collected.extend(u for u in c_urls if is_candidate_product_url(u))
    return sorted(set(collected))


def stratified_sample_urls(urls: list[str], limit: int) -> list[str]:
    """Lấy mẫu xoay vòng theo tiền tố hãng để đa dạng model ngay từ đợt pilot."""
    clean = sorted({u.strip() for u in urls if is_candidate_product_url(u)})
    buckets: dict[str, list[str]] = {}
    for u in clean:
        prefix = u.rsplit("/", 1)[-1].split("-", 1)[0]
        key = "apple" if prefix in ("iphone", "apple") else prefix
        buckets.setdefault(key, []).append(u)
    ordered = sorted(buckets.keys(), key=lambda b: (-len(buckets[b]), b))
    ptrs = {b: 0 for b in ordered}
    out: list[str] = []
    while len(out) < limit:
        added = False
        for b in ordered:
            i = ptrs[b]
            if i < len(buckets[b]):
                out.append(buckets[b][i])
                ptrs[b] = i + 1
                added = True
                if len(out) >= limit:
                    break
        if not added:
            break
    return out


# ----------------- Playwright Drawer Specs Reader (Selector v3) -----------------

def fetch_drawer_specs_playwright(page, url: str) -> tuple[str, int, list[dict[str, str]]]:
    """Mở trang tiếng Việt gốc, bấm `#shortcut` -> 'Thông số', đọc `#drawer-container-body`."""
    resp = page.goto(url, wait_until="domcontentloaded", timeout=20_000)
    status = resp.status if resp else 200
    page.wait_for_timeout(1800)
    html = page.content()

    clicked = False
    locators = [
        page.locator("#shortcut span.cursor-pointer", has_text="Thông số").first,
        page.locator("#shortcut span", has_text="Thông số").first,
        page.locator("#thong-so span, #thong-so button, #thong-so a").filter(
            has_text=re.compile(r"thông số|xem tất cả", re.I)
        ).first,
        page.locator("span, button, a").filter(has_text=re.compile(r"^Thông số$")).first,
    ]
    for loc in locators:
        try:
            if loc.count() > 0:
                loc.scroll_into_view_if_needed(timeout=2500)
                loc.click(timeout=3500)
                page.wait_for_selector("#drawer-container-body [id^='spec-item-']", timeout=5000)
                clicked = True
                break
        except Exception:
            continue

    spec_items: list[dict[str, str]] = []
    if clicked:
        page.wait_for_timeout(400)
        raw_items = page.evaluate(
            """() => {
                const body = document.querySelector('#drawer-container-body');
                if (!body) return [];
                const items = [];
                const sections = body.querySelectorAll('[id^="spec-item-"]');
                sections.forEach(sec => {
                    const titleEl = sec.querySelector(':scope > div');
                    const group = titleEl ? (titleEl.innerText || '').trim().split('\\n')[0].trim() : '';
                    let rows = sec.querySelectorAll('div.border-dashed');
                    if (rows.length === 0) {
                        rows = sec.querySelectorAll(':scope > div.flex');
                    }
                    rows.forEach(row => {
                        if (row.children.length < 2) return;
                        const labelEl = row.querySelector('div[class*="w-2/5"]') || row.children[0];
                        const valEl = row.querySelector('span[class*="flex-1"], div[class*="flex-1"]') || row.children[1];
                        const label = (labelEl.innerText || '').trim();
                        const value = (valEl.innerText || '').trim();
                        if (label && value && label !== value && label.length < 90) {
                            items.push({ group, label, value });
                        }
                    });
                });
                return items;
            }"""
        )
        seen: set[tuple[str, str, str]] = set()
        for it in raw_items or []:
            g = clean_text(it.get("group"))
            lbl = clean_text(it.get("label"))
            val = clean_text(it.get("value"))
            sig = (g, lbl, val)
            if lbl and val and sig not in seen:
                seen.add(sig)
                spec_items.append({"group": g, "label": lbl, "value": val})

    return html, status, spec_items


# ----------------- Output & Log Writers -----------------

def deduplicate_rows(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    """Keep latest offer metadata and fill missing features from the same exact variant."""
    by_sku: dict[tuple[str, str, str, str], list[dict[str, str]]] = {}
    for row in rows:
        key = (row["retailer"], row["model_family_id"], row["source_url"], row["storage_gb"])
        by_sku.setdefault(key, []).append(row)

    sku_collapsed: list[dict[str, str]] = []
    for group in by_sku.values():
        ram_values = {row["ram_gb"] for row in group if row["ram_gb"]}
        if len(group) > 1 and len(ram_values) <= 1:
            group = sorted(
                group,
                key=lambda row: (row["collected_at"], sum(bool(row[f]) for f in FEATURES)),
            )
            merged = dict(group[-1])
            for older in reversed(group[:-1]):
                for feature in FEATURES:
                    if not merged[feature] and older[feature]:
                        merged[feature] = older[feature]
            if merged["ram_gb"].isdigit() and merged["storage_gb"].isdigit():
                merged["variant_id"] = f"{merged['model_family_id']}-{merged['ram_gb']}-{merged['storage_gb']}"
                merged["offer_id"] = f"{RETAILER_SLUG}__{merged['variant_id']}"
            sku_collapsed.append(merged)
        else:
            sku_collapsed.extend(group)

    by_key: dict[tuple[str, str], dict[str, str]] = {}
    for r in sku_collapsed:
        key = (r["retailer"], r["variant_id"])
        prev = by_key.get(key)
        if prev is None:
            by_key[key] = r
            continue
        cur_score = (r["collected_at"], sum(1 for f in FEATURES if r[f] != ""))
        prev_score = (prev["collected_at"], sum(1 for f in FEATURES if prev[f] != ""))
        newest, older = (r, prev) if cur_score >= prev_score else (prev, r)
        merged = dict(newest)
        for feature in FEATURES:
            if not merged[feature] and older[feature]:
                merged[feature] = older[feature]
        by_key[key] = merged
    return sorted(by_key.values(), key=lambda x: x["offer_id"])


def _clean_interim_row(row: dict[str, Any]) -> dict[str, str] | None:
    """Normalize and reject invalid/out-of-scope rows before any interim write."""
    cleaned = {column: clean_text(row.get(column, "")) for column in COLUMNS}
    for column in FEATURES + ["sale_price_vnd"]:
        if cleaned[column].casefold() in {"n/a", "na", "nan", "null", "none", "-", "unknown", "đang cập nhật", "chưa cập nhật", "-1"}:
            cleaned[column] = ""
    if not all(cleaned[column] for column in ("offer_id", "model_family_id", "variant_id", "model_name", "brand", "retailer", "collected_at", "source_url", "sale_price_vnd")):
        return None
    if cleaned["retailer"] != RETAILER_NAME:
        return None
    if cleaned["ram_gb"].isdigit() and cleaned["storage_gb"].isdigit():
        cleaned["variant_id"] = f"{cleaned['model_family_id']}-{cleaned['ram_gb']}-{cleaned['storage_gb']}"
    cleaned["offer_id"] = f"{RETAILER_SLUG}__{cleaned['variant_id']}"
    try:
        if int(cleaned["sale_price_vnd"]) <= 0:
            return None
    except ValueError:
        return None
    title = cleaned["model_name"].casefold()
    source_identity = f"{title} {cleaned['source_url'].casefold()}"
    if any(marker in source_identity for marker in ("điện thoại phổ thông", "feature phone", "điện thoại cơ bản", "basic phone", "sumo-t2", "nokia-105")):
        return None
    try:
        if cleaned["screen_size"] and float(cleaned["screen_size"]) < 3.0:
            return None
    except ValueError:
        cleaned["screen_size"] = ""
    if cleaned["screen_type"].casefold() in {"fhd+", "hd+", "qhd+", "2k+", "wqhd+", "qqvga", "4k"}:
        cleaned["screen_type"] = ""
    if sum(bool(cleaned[feature]) for feature in FEATURES) < 5:
        return None
    return cleaned


def _atomic_write_csv(path: Path, rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.stem}_", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=COLUMNS)
            writer.writeheader()
            writer.writerows(rows)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def load_completed_urls(path: Path) -> set[str]:
    completed: set[str] = set()
    if not path.exists():
        return completed
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            completed.add(line.strip())
            continue
        # An interrupted or failed URL remains eligible for a later attempt.
        if isinstance(item, dict) and item.get("status") in {"fetch_error", "stopped_block", "stopped_max_rows"}:
            continue
        if isinstance(item, dict) and item.get("url"):
            completed.add(item["url"].split("?", 1)[0])
    return completed


def save_interim(rows: list[dict[str, str]]) -> Path:
    if not rows:
        raise ValueError("Không có dòng hợp lệ nào để ghi data/interim/fptshop.csv.")
    prior_rows: list[dict[str, str]] = []
    if INTERIM_PATH.exists():
        with INTERIM_PATH.open("r", encoding="utf-8-sig", newline="") as stream:
            prior_rows = list(csv.DictReader(stream))
    cleaned = [candidate for row in prior_rows + rows if (candidate := _clean_interim_row(row))]
    ordered = deduplicate_rows(cleaned)
    if not ordered:
        raise ValueError("Không còn dòng hợp lệ trong interim sau merge; tệp cũ được giữ nguyên.")
    _atomic_write_csv(INTERIM_PATH, ordered)
    return INTERIM_PATH




# ----------------- CLI Commands -----------------

def cmd_check_robots(args: argparse.Namespace) -> None:
    run_dir = make_run_dir()
    session = make_session()
    rp, _ = fetch_and_parse_robots(session, run_dir)
    print(f"Đã lưu robots.txt tại: {run_dir / 'robots.txt'}")
    print(f"Crawl-delay (*): {rp.crawl_delay('*')}")
    for u in [CATEGORY_URL] + ([args.url] if args.url else []):
        print(f"can_fetch({u}) = {can_crawl(rp, u)}")


def cmd_crawl(args: argparse.Namespace) -> None:
    if not args.tos_confirmed:
        raise SystemExit("Hãy tự rà soát robots.txt & ToS trước rồi truyền thêm cờ --tos-confirmed.")

    validate_raw_inputs(args)
    run_dir = make_run_dir()
    session = make_session()
    rp, _ = fetch_and_parse_robots(session, run_dir)
    base_delay = effective_base_delay(rp, args.delay)
    collected_day = date.today().isoformat()

    if args.urls:
        raw_urls = [
            ln.strip()
            for ln in Path(args.urls).read_text(encoding="utf-8").splitlines()
            if ln.strip() and not ln.strip().startswith("#")
        ]
        candidate_urls = list(
            dict.fromkeys(urljoin(BASE_URL, u) for u in raw_urls if is_candidate_product_url(urljoin(BASE_URL, u)))
        )
    else:
        candidate_urls = load_urls_from_sitemap(session, rp, args.sitemap or SITEMAP_URL, run_dir, base_delay)

    if args.resume_from:
        completed_urls = load_completed_urls(Path(args.resume_from))
        candidate_urls = [url for url in candidate_urls if url.split("?", 1)[0] not in completed_urls]

    if not candidate_urls:
        raise SystemExit("Không tìm được URL /dien-thoai/<slug> hợp lệ nào sau checkpoint.")
    urls = candidate_urls[: args.limit] if args.urls else stratified_sample_urls(candidate_urls, args.limit)

    (run_dir / "selected_urls.txt").write_text("\n".join(urls) + "\n", encoding="utf-8")
    print(f"Đã chọn {len(urls)} URL sạch (từ {len(candidate_urls)} ứng viên). Run dir: {run_dir}")
    if args.dry_run:
        (run_dir / "dry_run.json").write_text(
            json.dumps(
                {"candidate_urls": len(candidate_urls), "selected_urls": len(urls), "urls_file": str(run_dir / "selected_urls.txt")},
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        print("Dry run: no product pages fetched.")
        return

    pw_ctx = pw_browser = pw_page = None
    if args.use_playwright:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise SystemExit(
                "Chưa cài Playwright. Chạy `uv pip install playwright` rồi `uv run playwright install chromium`."
            ) from exc
        pw_ctx = sync_playwright().start()
        pw_browser = pw_ctx.chromium.launch(headless=True)
        pw_page = pw_browser.new_context(locale="vi-VN", user_agent=USER_AGENT).new_page()

    all_rows: list[dict[str, str]] = []
    events_path = run_dir / "events.jsonl"
    raw_jsonl_path = run_dir / "raw_records.jsonl"
    ok_pages = 0
    blocked_reason = ""
    unmatched_all: set[str] = set()

    try:
        with events_path.open("w", encoding="utf-8") as fe, raw_jsonl_path.open("w", encoding="utf-8") as fr:
            for idx, url in enumerate(urls, start=1):
                if not can_crawl(rp, url):
                    fe.write(json.dumps({"url": url, "status": "skipped_robots"}, ensure_ascii=False) + "\n")
                    fe.flush()
                    continue
                sleep_polite(base_delay, args.jitter)

                spec_items: list[dict[str, str]] = []
                try:
                    if args.use_playwright and pw_page is not None:
                        html, status_code, spec_items = fetch_drawer_specs_playwright(pw_page, url)
                    else:
                        resp = session.get(url, timeout=REQUEST_TIMEOUT)
                        status_code = resp.status_code
                        html = decode_utf8(resp)
                except Exception as exc:
                    fe.write(json.dumps({"url": url, "status": "fetch_error", "error": str(exc)}, ensure_ascii=False) + "\n")
                    fe.flush()
                    continue

                block = detect_block(status_code, html)
                if block:
                    blocked_reason = f"{block} tại {url}"
                    fe.write(json.dumps({"url": url, "status": "stopped_block", "reason": block}, ensure_ascii=False) + "\n")
                    fe.flush()
                    print(f"DỪNG AN TOÀN: {blocked_reason}")
                    break

                if status_code != 200:
                    fe.write(json.dumps({"url": url, "status": f"http_{status_code}"}, ensure_ascii=False) + "\n")
                    fe.flush()
                    continue

                res = extract_page_records(url, html, collected_day, spec_items=spec_items)
                if res["status"] != "ok":
                    fe.write(json.dumps({"url": url, "status": res["status"]}, ensure_ascii=False) + "\n")
                    fe.flush()
                    continue

                if args.max_rows and len(all_rows) + len(res["rows"]) > args.max_rows:
                    fe.write(json.dumps({"url": url, "status": "stopped_max_rows", "max_rows": args.max_rows}, ensure_ascii=False) + "\n")
                    fe.flush()
                    break

                ok_pages += 1
                all_rows.extend(res["rows"])
                unmatched_all.update(res.get("unmatched_labels") or [])
                fr.write(json.dumps(res["raw"], ensure_ascii=False) + "\n")
                fr.flush()
                fe.write(
                    json.dumps(
                        {
                            "url": url,
                            "status": "ok",
                            "variants_emitted": len(res["rows"]),
                            "drawer_specs_count": len(spec_items),
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )
                fe.flush()
                print(f"[{idx}/{len(urls)}] OK ({len(res['rows'])} biến thể, {len(spec_items)} drawer specs): {url}")
                if args.max_rows and len(all_rows) >= args.max_rows:
                    break
    finally:
        if pw_browser is not None:
            pw_browser.close()
        if pw_ctx is not None:
            pw_ctx.stop()

    method = "playwright_vi_drawer_plus_rsc" if args.use_playwright else "requests_ssr_rsc_ldjson"
    if not all_rows:
        raise SystemExit(f"Không có dòng hợp lệ nào. Xem log tại {events_path}")

    deduped = deduplicate_rows(all_rows)
    out_csv = save_interim(deduped)
    miss_rates = [
        f"{feat}:{round(sum(1 for r in deduped if r[feat] == '') * 100 / len(deduped), 1)}%"
        for feat in FEATURES
        if any(r[feat] == "" for r in deduped)
    ]

    issues_list = []
    if blocked_reason:
        issues_list.append(f"Stopped early: {blocked_reason}")
    if unmatched_all:
        issues_list.append(f"Unmatched drawer labels ({len(unmatched_all)}): {', '.join(sorted(unmatched_all)[:12])}")
    if not args.use_playwright:
        issues_list.append("SSR mode: productAttribute=null nên nhiều specs phụ phải để trống")


    print(f"\nXONG: {ok_pages} trang OK -> {len(deduped)} dòng sạch tại {out_csv}")
    print(f"Raw JSONL (đã loại PII): {raw_jsonl_path}")
    if unmatched_all:
        print("Nhãn drawer chưa khớp:", sorted(unmatched_all)[:25])


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)

    p_rob = sub.add_parser("check-robots", help="Tải và kiểm tra robots.txt")
    p_rob.add_argument("--url")
    p_rob.set_defaults(func=cmd_check_robots)

    p_cr = sub.add_parser("crawl", help="Crawl permitted product URLs in bounded batches -> data/interim/fptshop.csv")
    src = p_cr.add_mutually_exclusive_group()
    src.add_argument("--urls", help="File .txt mỗi dòng 1 URL /dien-thoai/<slug>")
    src.add_argument("--sitemap", help="Đường dẫn sitemap XML local hoặc URL (mặc định: sitemap.xml)")
    p_cr.add_argument("--limit", type=int, default=25)
    p_cr.add_argument("--delay", type=float, default=DEFAULT_DELAY_SEC)
    p_cr.add_argument("--jitter", type=float, default=DEFAULT_JITTER_SEC)
    p_cr.add_argument("--use-playwright", action="store_true", help="Mở drawer Thông số kỹ thuật bằng Chromium vi-VN")
    p_cr.add_argument("--owner", default="TV4")
    p_cr.add_argument("--tos-confirmed", action="store_true")
    p_cr.add_argument("--resume-from", help="JSONL events or raw_records checkpoint; processed URLs are skipped")
    p_cr.add_argument("--dry-run", action="store_true", help="Discover and save the URL sample without fetching product pages")
    p_cr.add_argument("--max-rows", type=int, help="Stop after this many complete product-page variants")
    p_cr.set_defaults(func=cmd_crawl)

    args = p.parse_args()
    if getattr(args, "max_rows", None) is not None and args.max_rows <= 0:
        raise SystemExit("--max-rows must be positive")
    args.func(args)


if __name__ == "__main__":
    main()
