"""Robots-aware, conservative XTmobile smartphone pilot collector."""
from __future__ import annotations

import argparse
import csv
import html as html_lib
import json
import os
import random
import re
import sys
import time
import tempfile
import unicodedata
import urllib.robotparser
import xml.etree.ElementTree as ET
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urljoin, urlparse
from typing import Any

import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from smartprice.config import COLUMNS, FEATURES  # noqa: E402



# Local parser helpers keep this crawler independent from other retailer scripts.
TAG_RE = re.compile(r"<[^>]+>")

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

BASE_URL = "https://www.xtmobile.vn"
CATEGORY_URL = f"{BASE_URL}/dien-thoai"
RETAILER = "XTmobile"
SLUG = "xtmobile"
RAW_ROOT = ROOT / "data" / "raw" / SLUG
INTERIM_PATH = ROOT / "data" / "interim" / f"{SLUG}.csv"
DEFAULT_DELAY = 2.5
JITTER = 1.5
TIMEOUT = (10, 20)
BLOCK_MARKERS = ("captcha", "cf-challenge", "cloudflare", "verify you are human")
SENTINELS = {"n/a", "na", "nan", "null", "none", "-", "không", "đang cập nhật", "chưa cập nhật", "0", "-1"}
USED_MARKERS = (
    "cũ", "cu", "like new", "likenew", "99%", "98%", "97%", "95%", "đã kích hoạt",
    "kích hoạt online", "trôi bảo hành", "trả bảo hành", "đổi trả", "trưng bày", "demo",
    "máy trần", "nobox", "không hộp", "lock", "mất vân", "ép kính", "tân trang",
    "refurbished", "cpo", "hàng nhập khẩu", "xách tay", "nội địa", "bản mỹ", "bản hàn",
    "bản nhật", "ll/a", "ch/a", "sắp về", "liên hệ", "tạm hết", "ngừng kinh doanh",
)
NON_PHONE_MARKERS = ("ipad", "tablet", "macbook", "laptop", "airpods", "watch", "tai nghe", "phụ kiện", "củ sạc")
COLOR_SUFFIX_RE = re.compile(r"\s+(?:đen|trắng|bạc|xám|xanh(?:\s+(?:dương|lá|đậm|nhạt|vũ trụ))?|đỏ|cam|tím|vàng|hồng|black|white|silver|gray|grey|blue|green|orange|purple|pink|gold|cosmic orange|deep blue)+$", re.I)
BRANDS = {
    "apple": "Apple", "iphone": "Apple", "samsung": "Samsung", "xiaomi": "Xiaomi",
    "redmi": "Xiaomi", "poco": "Xiaomi", "oppo": "OPPO", "vivo": "vivo",
    "realme": "realme", "honor": "Honor", "oneplus": "OnePlus", "google": "Google",
    "motorola": "Motorola", "nubia": "Nubia", "huawei": "Huawei", "tecno": "Tecno",
}


class StopSource(RuntimeError):
    pass


USER_AGENT = "SmartPriceAcademicBot/1.0 (student data quality project)"

def make_session() -> requests.Session:
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT, "Accept-Language": "vi-VN,vi;q=0.9,en;q=0.6"})
    return session

def allowed(parser: urllib.robotparser.RobotFileParser, url: str) -> bool:
    return parser.can_fetch(USER_AGENT, url) and parser.can_fetch("*", url)

def crawl_delay(parser: urllib.robotparser.RobotFileParser) -> float:
    value = parser.crawl_delay("*")
    return max(DEFAULT_DELAY, float(value)) if value is not None else DEFAULT_DELAY

def parse_sitemap_locations(content: bytes) -> tuple[list[str], list[str]]:
    root = ET.fromstring(content)
    nested = [node.text.strip() for node in root.findall(".//{*}sitemap/{*}loc") if node.text]
    locations = [node.text.strip() for node in root.findall(".//{*}url/{*}loc") if node.text]
    return nested, locations

RUN_TIMESTAMP_RE = re.compile(r"(\d{8})_(\d{6})(?:_(\d+))?")

def latest_raw_run(raw_root: Path) -> Path | None:
    runs = []
    if raw_root.exists():
        for folder in raw_root.iterdir():
            match = RUN_TIMESTAMP_RE.search(folder.name)
            if folder.is_dir() and match:
                runs.append(((match.group(1), match.group(2), match.group(3) or ""), folder))
    return max(runs, default=(None, None), key=lambda item: item[0])[1]

def validate_raw_inputs(args: argparse.Namespace) -> None:
    latest = latest_raw_run(RAW_ROOT)
    if args.resume_from:
        if latest is None:
            raise SystemExit(f"No timestamped raw run exists in {RAW_ROOT}; cannot resume.")
        path = Path(args.resume_from).resolve()
        if latest.resolve() not in path.parents:
            raise SystemExit(f"Resume input must be inside the latest raw run only: {latest}")
        if not path.is_file():
            raise SystemExit(f"Resume file does not exist: {path}")
    value = getattr(args, "urls", None)
    if value:
        path = Path(value).resolve()
        if RAW_ROOT.resolve() in path.parents:
            if latest is None:
                raise SystemExit(f"No timestamped raw run exists in {RAW_ROOT}; refusing raw input.")
            if latest.resolve() not in path.parents:
                raise SystemExit(f"Raw input must come from the latest raw run only: {latest}")


COMPLETED_STATUSES = frozenset({
    "ok", "no_valid_price", "skip_used_or_imported", "skip_feature_phone",
    "skip_no_new_official_evidence", "skip_no_product_title", "skip_invalid_model_family",
    "skipped_robots",
})


def completed_urls_from_checkpoint(path: Path) -> set[str]:
    """Read only terminal URL outcomes as complete; failures stay eligible for retry.

    Plain URL-list checkpoints remain supported as explicit completed URL lists.
    """
    completed: set[str] = set()
    if not path.exists():
        return completed
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        value = line.strip()
        if not value:
            continue
        try:
            event = json.loads(value)
        except json.JSONDecodeError:
            completed.add(value)
            continue
        if isinstance(event, dict) and event.get("status") in COMPLETED_STATUSES and event.get("url"):
            completed.add(str(event["url"]))
    return completed


def select_pending_urls(candidate_urls: list[str], limit: int, checkpoint_path: Path | None = None) -> list[str]:
    completed = completed_urls_from_checkpoint(checkpoint_path) if checkpoint_path else set()
    pending = [url for url in candidate_urls if url not in completed]
    return stratified_sample(pending, limit)


def write_resumable_checkpoint(previous_path: Path | None, events_path: Path, output_path: Path) -> Path:
    """Combine prior and current event history without changing either source file."""
    lines: list[str] = []
    for path in (previous_path, events_path):
        if path and path.is_file():
            lines.extend(line for line in path.read_text(encoding="utf-8", errors="replace").splitlines() if line.strip())
    output_path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    return output_path


def normalize_text(value: object) -> str:
    if value is None:
        return ""
    return unicodedata.normalize("NFC", html_lib.unescape(str(value))).strip()


def parse_vn_number(value: str) -> str:
    """Parse Vietnamese grouping separators while retaining a clean numeric string."""
    value = normalize_text(value)
    match = re.search(r"\d[\d.,\s]*\d|\d", value)
    if not match:
        return ""
    token = match.group(0).replace(" ", "")
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+", token) or re.fullmatch(r"\d{1,3}(?:,\d{3})+", token):
        token = re.sub(r"[.,]", "", token)
    else:
        token = token.replace(",", ".")
    try:
        number = float(token)
    except ValueError:
        return ""
    return str(int(number)) if number.is_integer() and number > 0 else (str(number) if number > 0 else "")


def is_used_or_imported(*texts: str) -> bool:
    joined = normalize_text(" ".join(texts)).casefold()
    return any(marker in joined for marker in USED_MARKERS)


def has_new_official_evidence(*texts: str) -> bool:
    joined = normalize_text(" ".join(texts)).casefold()
    return bool(re.search(r"máy mới 100%|mới 100%|nguyên seal|chính hãng|\bvn/a\b|\bcty\b", joined, re.I))


def is_smartphone(*texts: str, specs: list[dict[str, str]] | None = None) -> bool:
    joined = normalize_text(" ".join(texts)).casefold()
    if any(marker in joined for marker in NON_PHONE_MARKERS):
        return False
    if any(marker in joined for marker in ("feature phone", "phổ thông", "cục gạch")):
        return False
    labels = {normalize_text(item.get("label", "")).casefold(): normalize_text(item.get("value", "")) for item in specs or []}
    screen = labels.get("màn hình rộng", labels.get("kích thước màn hình", ""))
    if screen:
        found = re.search(r"(\d+(?:[.,]\d+)?)", screen)
        if found and float(found.group(1).replace(",", ".")) < 4.5:
            return False
    os_value = labels.get("hệ điều hành", labels.get("os", ""))
    return not os_value or os_value.casefold() not in {"không", "none", "feature phone"}


def parse_brand(name: str) -> str:
    low = normalize_text(name).casefold()
    for token, brand in sorted(BRANDS.items(), key=lambda kv: -len(kv[0])):
        if re.search(rf"\b{re.escape(token)}\b", low):
            return brand
    return ""


def clean_screen_type(value: str) -> str:
    if re.search(r"(?<![A-Z0-9])(?:HD\+|FHD\+|2K\+|QHD\+|WQHD\+|1\.5K|4K)(?![A-Z0-9])", normalize_text(value), re.I):
        return ""
    return normalize_text(value)


def make_family_variant(name: str, brand: str, ram: str, storage: str) -> tuple[str, str]:
    family_text = normalize_text(name)
    family_text = re.sub(r"\b(?:\d{1,2}\s*GB\s*[/|]\s*)?\d+\s*(?:GB|TB)\b", " ", family_text, flags=re.I)
    family_text = re.sub(r"\b(?:VN/A|CTY|CHÍNH HÃNG)\b", " ", family_text, flags=re.I)
    family_text = COLOR_SUFFIX_RE.sub("", family_text)
    family_text = re.sub(r"\s+", " ", family_text).strip()
    family = to_slug(family_text)
    if brand.casefold() == "apple" and not family.startswith("iphone-") and "iphone" in family:
        family = family[family.index("iphone"):]
    suffix = "-".join(x for x in ((f"{ram}gb" if ram else ""), (f"{storage}gb" if storage else "")) if x)
    variant = f"{family}-{suffix}" if suffix else family
    return family, variant


def parse_spec_table(soup: BeautifulSoup) -> tuple[list[dict[str, str]], list[str]]:
    heading = next((h for h in soup.find_all(["h1", "h2", "h3", "h4"]) if "thông số kỹ thuật" in h.get_text(" ", strip=True).casefold()), None)
    if heading is None:
        return [], []
    specs: list[dict[str, str]] = []
    labels_seen: set[tuple[str, str]] = set()
    for node in heading.find_all_next(["div", "h1", "h2", "h3", "h4"]):
        if node.name in {"h1", "h2", "h3", "h4"} and node is not heading:
            title = node.get_text(" ", strip=True).casefold()
            if "thông tin sản phẩm của" in title or title.startswith("nội dung chính"):
                break
        children = [c for c in node.find_all(recursive=False) if getattr(c, "name", None)]
        if len(children) != 2:
            continue
        label = normalize_text(children[0].get_text(" ", strip=True)).rstrip(" :")
        value = normalize_text(children[1].get_text(" ", strip=True))
        if not label or not value or len(label) > 100 or len(value) > 1000:
            continue
        sig = (label.casefold(), value.casefold())
        if sig in labels_seen:
            continue
        labels_seen.add(sig)
        specs.append({"group": "", "label": label, "value": value})
        if len(specs) >= 100:
            break
    return specs, sorted({item["label"] for item in specs})


def parse_current_price(soup: BeautifulSoup) -> tuple[int | None, str]:
    for node in soup.select("del, s, strike"):
        node.decompose()
    text_parts = [normalize_text(s) for s in soup.stripped_strings]
    for index, part in enumerate(text_parts):
        if part.casefold().rstrip(":") == "giá sản phẩm":
            for candidate in text_parts[index + 1:index + 12]:
                if "dung lượng" in candidate.casefold() or "màu sắc" in candidate.casefold():
                    break
                if not re.search(r"\d", candidate):
                    continue
                price = parse_price_vnd(candidate)
                if price and price > 0 and "tháng" not in candidate.casefold():
                    return price, "visible_price_after_label:Giá sản phẩm"
    # JSON-LD is accepted only as a structured Product offer; authors/reviews are ignored.
    for script in soup.select('script[type="application/ld+json"]'):
        try:
            payload = json.loads(script.string or script.get_text())
        except (json.JSONDecodeError, TypeError):
            continue
        stack = payload if isinstance(payload, list) else [payload]
        for obj in stack:
            if not isinstance(obj, dict):
                continue
            if obj.get("@type") == "Product":
                offer = obj.get("offers", {})
                offers = offer if isinstance(offer, list) else [offer]
                for item in offers:
                    if isinstance(item, dict):
                        price = parse_price_vnd(item.get("price"))
                        if price:
                            return price, "jsonld_Product.offers.price"
    return None, ""


def parse_product(url: str, response: requests.Response, collected_at: str) -> tuple[dict[str, str] | None, dict[str, object], list[str], str]:
    soup = BeautifulSoup(response.content, "html.parser", from_encoding="utf-8")
    title_node = soup.find("h1")
    name = normalize_text(title_node.get_text(" ", strip=True) if title_node else "")
    canonical = soup.find("link", rel="canonical")
    canonical_url = normalize_text(canonical.get("href")) if canonical else url
    page_text = normalize_text(soup.get_text(" ", strip=True))
    if not name:
        return None, {"url": url, "title": ""}, [], "skip_no_product_title"
    product_summary = soup.select_one("#product-summary")
    status_text = product_summary.get_text(" ", strip=True) if product_summary else ""
    status_text = re.sub(r"(?i)thu cũ đổi mới|thu cũ lên đời", "", status_text)
    if is_used_or_imported(url, name, status_text):
        return None, {"url": url, "title": name}, [], "skip_used_or_imported"
    if not has_new_official_evidence(name, status_text):
        return None, {"url": url, "title": name}, [], "skip_no_new_official_evidence"
    brand = parse_brand(name)
    if not brand or not is_smartphone(name, url):
        return None, {"url": url, "title": name}, [], "skip_feature_phone"

    specs, labels = parse_spec_table(soup)
    features, unmatched = map_spec_items(specs, int(collected_at[:4]))
    features["screen_type"] = clean_screen_type(features.get("screen_type", ""))
    resolution_rows = [item for item in specs if item["label"].casefold() == "độ phân giải"]
    manually_mapped_labels: set[str] = set()
    screen_resolution = next((item["value"] for item in resolution_rows if re.search(r"\d\s*[x×]\s*\d", item["value"], re.I)), "")
    if screen_resolution:
        width, height = parse_resolution(screen_resolution)
        features["resolution_width"], features["resolution_height"] = width, height
        manually_mapped_labels.add("độ phân giải")
    camera_rows = [item for item in resolution_rows if re.search(r"\bMP\b", item["value"], re.I)]
    if camera_rows:
        features["rear_camera_mp"] = parse_camera_mp(camera_rows[0]["value"])
        manually_mapped_labels.add("độ phân giải")
    if len(camera_rows) > 1:
        features["front_camera_mp"] = parse_camera_mp(camera_rows[-1]["value"])
    for item in specs:
        label = item["label"].casefold()
        if label == "màn hình rộng":
            features["screen_size"] = parse_screen_size(item["value"])
            features["refresh_rate"] = parse_refresh_rate(item["value"])
            manually_mapped_labels.add(label)
        elif label == "công nghệ pin":
            features["charging_watt"] = parse_charging_watt(item["value"])
            manually_mapped_labels.add(label)
        elif label == "dung lượng pin":
            features["battery_mah"] = parse_battery_mah(item["value"])
            manually_mapped_labels.add(label)
        elif label == "chipset (hãng sx cpu)":
            features["chipset"] = parse_chipset(item["value"])
            manually_mapped_labels.add(label)
        elif "ois" in item["value"].casefold() or "chống rung quang học" in item["value"].casefold():
            features["has_ois"] = "1"
            manually_mapped_labels.add(label)
    unmatched = [label for label in unmatched if label.casefold() not in manually_mapped_labels]
    ram, storage = extract_ram_storage_from_name(name)
    ram = ram or features.get("ram_gb", "")
    storage = storage or features.get("storage_gb", "")
    if storage:
        features["storage_gb"] = storage
    if ram:
        features["ram_gb"] = ram
    for item in specs:
        if item["label"].casefold() in {"ram", "bộ nhớ ram"}:
            features["ram_gb"] = parse_physical_ram_gb(item["value"])
        elif item["label"].casefold() in {"bộ nhớ trong", "dung lượng (rom)", "rom"}:
            features["storage_gb"] = parse_storage_gb(item["value"])
    if brand != "Apple" and features.get("os", "").casefold() == "ios":
        features["os"] = ""

    price, price_source = parse_current_price(soup)
    if not price:
        raw = {"url": url, "canonical_url": canonical_url, "title": name, "spec_labels": labels, "price_source": "", "status": "no_valid_price"}
        return None, raw, unmatched, "no_valid_price"
    if price <= 0:
        return None, {"url": url, "title": name}, unmatched, "no_valid_price"
    if not any(item["label"].casefold() in {"hệ điều hành", "os"} and "không" not in item["value"].casefold() for item in specs) and features.get("os") == "":
        # Stay conservative: OS may remain blank when it is not in the official table.
        pass

    family, variant = make_family_variant(name, brand, features.get("ram_gb", ""), features.get("storage_gb", ""))
    if not family or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", family):
        return None, {"url": url, "title": name}, unmatched, "skip_invalid_model_family"
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", variant):
        return None, {"url": url, "title": name}, unmatched, "skip_invalid_variant"

    row = {column: "" for column in COLUMNS}
    row.update({
        "offer_id": f"xtmobile__{variant}", "model_family_id": family, "variant_id": variant,
        "model_name": name, "brand": brand, "retailer": RETAILER, "collected_at": collected_at,
        "source_url": canonical_url, "sale_price_vnd": str(price),
    })
    for feature in FEATURES:
        if feature in {"brand", "retailer"}:
            continue
        row[feature] = normalize_text(features.get(feature, ""))
        if row[feature].casefold() in SENTINELS:
            row[feature] = ""
    if row["release_year"]:
        year = parse_release_year(row["release_year"], int(collected_at[:4]))
        row["release_year"] = year
    if row["os"].casefold() == "ios" and brand != "Apple":
        row["os"] = ""
    if sum(bool(row[feature]) for feature in FEATURES) < 5:
        return None, {"url": canonical_url, "title": name, "status": "skip_low_features"}, unmatched, "skip_low_features"
    raw = {
        "url": canonical_url,
        "title": name,
        "brand": brand,
        "price_vnd": price,
        "price_source": price_source,
        "variant_hint": {"ram_gb": row["ram_gb"], "storage_gb": row["storage_gb"]},
        "official_specs": specs,
        "unmatched_labels": unmatched,
    }
    return row, raw, unmatched, "ok"


def is_product_url_candidate(url: str, article_tokens: tuple[str, ...]) -> bool:
    parsed = urlparse(url)
    slug = parsed.path.strip("/").casefold()
    brand_tokens = ("iphone", "samsung", "galaxy", "xiaomi", "redmi", "poco", "oppo", "vivo", "realme", "honor", "oneplus", "google", "motorola", "nubia", "huawei", "tecno")
    excluded = (*article_tokens, "series", "ipad", "macbook", "cu", "likenew", "like-new", "phu-kien", "phu-kien")
    return (
        parsed.scheme == "https"
        and parsed.netloc in {"www.xtmobile.vn", "xtmobile.vn"}
        and not parsed.query
        and bool(re.search(r"\d", slug))
        and any(marker in slug for marker in brand_tokens)
        and not any(token in slug for token in excluded)
    )


def discover_product_urls(session: requests.Session, parser: urllib.robotparser.RobotFileParser, robots_text: str, delay: float, run_dir: Path) -> list[str]:
    category_urls: set[str] = set()
    article_tokens = (
        "danh-gia", "co-nen-mua", "nen-mua", "vi-sao", "tinh-nang", "huong-dan", "cach-",
        "la-gi", "so-sanh", "khac-phuc", "bao-nhieu", "ra-mat", "mua-dien-thoai", "top-",
        "ly-do", "cau-hinh", "chon-mua", "khong-mua", "diem-khien", "antutu", "can-canh",
        "vs-", "-vs-", "va-vivo", "bo-anh", "tren-tay", "cai-dat", "chung-nhan", "ro-ri",
        "lo-ro", "tin-don", "bat-mi", "thuc-te", "pin-khung", "trai-nghiem", "review-",
    )

    def add_listing(response: requests.Response, listing_url: str) -> None:
        soup = BeautifulSoup(response.content, "html.parser", from_encoding="utf-8")
        main = soup.find("main") or soup
        for anchor in main.find_all("a", href=True):
            href = urljoin(listing_url, anchor.get("href", "")).split("#", 1)[0]
            parsed = urlparse(href)
            slug = parsed.path.strip("/").casefold()
            text = normalize_text(anchor.get_text(" ", strip=True))
            if not is_product_url_candidate(href, article_tokens):
                continue
            if not re.search(r"\d[\d.,]*\s*đ", text, re.I):
                continue
            if is_used_or_imported(slug, text) or not allowed(parser, href):
                continue
            category_urls.add(href)

    sitemap_urls = [
        line.split(":", 1)[1].strip()
        for line in robots_text.splitlines()
        if line.lower().startswith("sitemap:") and line.split(":", 1)[1].strip()
    ]
    visited_sitemaps: set[str] = set()

    def visit_sitemap(sitemap_url: str, depth: int = 0) -> None:
        if sitemap_url in visited_sitemaps or depth > 2 or not allowed(parser, sitemap_url):
            return
        visited_sitemaps.add(sitemap_url)
        polite_sleep(delay)
        response = checked_get(session, sitemap_url)
        if response.status_code != 200:
            return
        nested, locations = parse_sitemap_locations(response.content)
        for url in locations:
            if allowed(parser, url) and is_product_url_candidate(url, article_tokens):
                category_urls.add(url)
        for nested_url in nested:
            visit_sitemap(nested_url, depth + 1)

    for sitemap_url in sitemap_urls:
        visit_sitemap(sitemap_url)

    polite_sleep(delay)
    category_response = checked_get(session, CATEGORY_URL)
    if category_response.status_code != 200:
        raise StopSource(f"phone category HTTP {category_response.status_code}")
    add_listing(category_response, CATEGORY_URL)

    # Discover brand category URLs from rendered home links (no guessed category paths).
    home_url = f"{BASE_URL}/"
    if allowed(parser, home_url):
        polite_sleep(delay)
        home_response = checked_get(session, home_url)
        if home_response.status_code == 200:
            home_soup = BeautifulSoup(home_response.content, "html.parser", from_encoding="utf-8")
            brand_categories: dict[str, str] = {}
            for anchor in home_soup.find_all("a", href=True):
                label = normalize_text(anchor.get_text(" ", strip=True)).casefold()
                href = urljoin(home_url, anchor.get("href", "")).split("#", 1)[0]
                path = urlparse(href).path.strip("/").casefold()
                key = "apple" if label in {"apple", "iphone", "điện thoại iphone"} or path in {"apple", "iphone"} else label
                recognized_brands = {value.casefold() for value in BRANDS.values()} | {"iphone"}
                if key in recognized_brands and not urlparse(href).query and allowed(parser, href):
                    if href != home_url and path not in {"dien-thoai", "dien-thoai-cu"}:
                        brand_categories.setdefault(key, href)
            for listing_url in sorted(set(brand_categories.values())):
                polite_sleep(delay)
                response = checked_get(session, listing_url)
                if response.status_code == 200:
                    add_listing(response, listing_url)
    inventory_path = run_dir / "candidate_urls.txt"
    inventory_path.write_text("\n".join(sorted(category_urls)) + ("\n" if category_urls else ""), encoding="utf-8")
    return sorted(category_urls)


def polite_sleep(delay: float) -> None:
    time.sleep(random.uniform(max(DEFAULT_DELAY, delay), max(DEFAULT_DELAY, delay) + JITTER))


def checked_get(session: requests.Session, url: str) -> requests.Response:
    try:
        response = session.get(url, timeout=TIMEOUT)
    except requests.RequestException as exc:
        raise StopSource(f"fetch_error: {type(exc).__name__}: {exc}") from exc
    body = response.content[:200_000].decode("utf-8", errors="replace").casefold()
    if response.status_code in (403, 429, 503):
        raise StopSource(f"HTTP {response.status_code}; stopped without retry")
    if any(marker in body for marker in BLOCK_MARKERS):
        raise StopSource("CAPTCHA/Cloudflare challenge marker; stopped without retry")
    return response


def stratified_sample(urls: list[str], limit: int) -> list[str]:
    buckets: dict[str, list[str]] = {}
    for url in urls:
        brand = parse_brand(urlparse(url).path.replace("-", " ")) or "other"
        buckets.setdefault(brand, []).append(url)
    keys = sorted(buckets, key=lambda k: (-len(buckets[k]), k))
    selected: list[str] = []
    while len(selected) < limit:
        added = False
        for key in keys:
            if buckets[key]:
                selected.append(buckets[key].pop(0))
                added = True
                if len(selected) >= limit:
                    break
        if not added:
            break
    return selected


def deduplicate_rows(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    by_variant: dict[tuple[str, str], dict[str, str]] = {}
    for row in rows:
        key = (row["retailer"], row["variant_id"])
        prior = by_variant.get(key)
        score = (row["collected_at"], sum(row[feature] != "" for feature in FEATURES))
        prior_score = (prior["collected_at"], sum(prior[feature] != "" for feature in FEATURES)) if prior else None
        if prior is None or score > prior_score:
            by_variant[key] = row
    return sorted(by_variant.values(), key=lambda row: row["offer_id"])


def write_csv(rows: list[dict[str, str]], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8-sig", newline="", dir=path.parent, prefix=f".{path.name}.", suffix=".tmp", delete=False) as stream:
        temp_path = Path(stream.name)
        writer = csv.DictWriter(stream, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    try:
        os.replace(temp_path, path)
    finally:
        temp_path.unlink(missing_ok=True)


def merge_existing_rows(rows: list[dict[str, str]], path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return deduplicate_rows(rows)
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if reader.fieldnames != COLUMNS:
            raise ValueError(f"Existing CSV schema differs from canonical columns: {path}")
        existing = list(reader)
    if any(row["retailer"] != RETAILER for row in existing):
        raise ValueError(f"Existing CSV includes another retailer: {path}")
    return deduplicate_rows(existing + rows)


def access_status_for_error(error: str) -> str:
    lowered = error.casefold()
    markers = ("http 403", "http 429", "http 503", "captcha", "cloudflare", "remotedisconnected", "remote end closed connection")
    return "ACCESS_DENIED" if any(marker in lowered for marker in markers) else "NEEDS_REVIEW"


def check_policy_review_accepted(accepted: bool) -> None:
    if not accepted:
        raise SystemExit("XTmobile terms do not expressly address facts-only automated collection; review and pass --policy-review-accepted to proceed.")




def run(args: argparse.Namespace) -> None:
    check_policy_review_accepted(args.policy_review_accepted)
    validate_raw_inputs(args)
    run_dir = RAW_ROOT / datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    run_dir.mkdir(parents=True, exist_ok=False)
    session = make_session()
    checked_on = date.today().isoformat()
    rows: list[dict[str, str]] = []
    unmatched: set[str] = set()
    events_path = run_dir / "events.jsonl"
    raw_path = run_dir / "raw_records.jsonl"
    selected_urls: list[str] = []
    events: list[dict[str, object]] = []
    try:
        robots_response = checked_get(session, f"{BASE_URL}/robots.txt")
        if robots_response.status_code != 200:
            raise StopSource(f"robots.txt HTTP {robots_response.status_code}")
        robots_text = robots_response.content.decode("utf-8", errors="replace")
        (run_dir / "robots.txt").write_text(robots_text, encoding="utf-8")
        parser = urllib.robotparser.RobotFileParser()
        parser.parse(robots_text.splitlines())
        delay = crawl_delay(parser)
        if not allowed(parser, CATEGORY_URL):
            raise StopSource(f"robots.txt denies phone category: {CATEGORY_URL}")
        candidate_urls = discover_product_urls(session, parser, robots_text, delay, run_dir)
        if args.urls:
            given = [line.strip() for line in Path(args.urls).read_text(encoding="utf-8").splitlines() if line.strip() and not line.strip().startswith("#")]
            candidate_urls = [url for url in given if url in set(candidate_urls)]
        checkpoint_path = Path(args.resume_from) if args.resume_from else None
        selected_urls = select_pending_urls(candidate_urls, args.limit, checkpoint_path)
        (run_dir / "selected_urls.txt").write_text("\n".join(selected_urls) + ("\n" if selected_urls else ""), encoding="utf-8")

        with events_path.open("w", encoding="utf-8") as event_file, raw_path.open("w", encoding="utf-8") as raw_file:
            for index, url in enumerate(selected_urls, 1):
                if not allowed(parser, url):
                    event = {"url": url, "status": "skipped_robots"}
                    event_file.write(json.dumps(event, ensure_ascii=False) + "\n")
                    events.append(event)
                    continue
                polite_sleep(delay)
                response = checked_get(session, url)
                if response.status_code != 200:
                    event = {"url": url, "status": f"http_{response.status_code}"}
                    event_file.write(json.dumps(event, ensure_ascii=False) + "\n")
                    events.append(event)
                    continue
                page_text = response.content[:200_000].decode("utf-8", errors="replace").casefold()
                if any(marker in page_text for marker in BLOCK_MARKERS):
                    raise StopSource("CAPTCHA/Cloudflare challenge marker; stopped without retry")
                row, raw, unmatched_page, result = parse_product(url, response, checked_on)
                unmatched.update(unmatched_page)
                if row:
                    rows.append(row)
                    raw_file.write(json.dumps(raw, ensure_ascii=False) + "\n")
                    event = {"url": url, "status": "ok", "offer_id": row["offer_id"], "price_vnd": row["sale_price_vnd"]}
                else:
                    event = {"url": url, "status": result}
                event_file.write(json.dumps(event, ensure_ascii=False) + "\n")
                events.append(event)
                print(f"[{index}/{len(selected_urls)}] {event['status']}: {url}")
    except StopSource as exc:
        print(f"Stopped safely: {exc}")
        with events_path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps({"status": "stopped", "reason": str(exc)}, ensure_ascii=False) + "\n")

    deduped = deduplicate_rows(rows)
    if deduped:
        write_csv(merge_existing_rows(deduped, INTERIM_PATH), INTERIM_PATH)
    (run_dir / "unmatched_labels.json").write_text(json.dumps(sorted(unmatched), ensure_ascii=False, indent=2), encoding="utf-8")
    checkpoint_out = write_resumable_checkpoint(checkpoint_path if "checkpoint_path" in locals() else None, events_path, run_dir / "checkpoint.jsonl")
    if not deduped:
        print("No valid rows were collected.")
    else:
        print(f"Saved {len(deduped)} rows to {INTERIM_PATH}")
        for feature in FEATURES:
            missing_count = sum(row[feature] == "" for row in deduped)
            if missing_count:
                print(f"{feature}: {missing_count}/{len(deduped)} missing")
    print(f"Raw run: {run_dir}")
    print(f"Candidate inventory: {run_dir / 'candidate_urls.txt'}")
    print(f"Resume checkpoint: {checkpoint_out}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=25)
    parser.add_argument("--delay", type=float, default=DEFAULT_DELAY)
    parser.add_argument("--policy-review-accepted", action="store_true", help="User-directed facts-only collection after reviewing the unresolved scope of XTmobile section VII; not a claim of source permission")
    parser.add_argument("--urls", help="Optional URL list; entries must also occur in robots-allowed sitemap URLs")
    parser.add_argument("--resume-from", help="JSONL events or completed URL list")
    args = parser.parse_args()
    if args.limit <= 0:
        raise SystemExit("--limit must be positive")
    run(args)


if __name__ == "__main__":
    main()
