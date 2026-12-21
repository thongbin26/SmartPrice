"""Robots-aware, conservative XTmobile smartphone pilot collector."""
from __future__ import annotations

import argparse
import csv
import html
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

import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[2]
COLLECTION_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(COLLECTION_DIR))

from smartprice.config import COLUMNS, FEATURES  # noqa: E402
from crawl_fptshop import (  # noqa: E402
    clean_text, extract_ram_storage_from_name, map_spec_items, normalize_brand,
    parse_battery_mah, parse_camera_mp, parse_charging_watt, parse_chipset, parse_physical_ram_gb,
    parse_price_vnd, parse_refresh_rate, parse_release_year, parse_resolution,
    parse_screen_size, parse_storage_gb, parse_vn_int, to_slug,
)
from survey_common import (  # noqa: E402
    USER_AGENT, allowed, crawl_delay, make_session, parse_sitemap_locations,
    redact_pii, save_sanitized_html,
)

BASE_URL = "https://www.xtmobile.vn"
CATEGORY_URL = f"{BASE_URL}/dien-thoai"
RETAILER = "XTmobile"
SLUG = "xtmobile"
RAW_ROOT = ROOT / "data" / "raw" / SLUG
INTERIM_PATH = ROOT / "data" / "interim" / f"{SLUG}.csv"
SOURCE_LOG_PATH = COLLECTION_DIR / f"source_log_{SLUG}.csv"
LOG_COLUMNS = ["retailer", "source_url", "checked_on", "permission_status", "method", "products_found", "unique_variants", "valid_rows", "missing_notes", "issues", "owner"]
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


def normalize_text(value: object) -> str:
    if value is None:
        return ""
    return unicodedata.normalize("NFC", html.unescape(str(value))).strip()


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


def discover_product_urls(session: requests.Session, parser: urllib.robotparser.RobotFileParser, robots_text: str, delay: float, run_dir: Path) -> list[str]:
    category_urls: set[str] = set()
    article_tokens = (
        "danh-gia", "co-nen-mua", "nen-mua", "vi-sao", "tinh-nang", "huong-dan", "cach-",
        "la-gi", "so-sanh", "khac-phuc", "bao-nhieu", "ra-mat", "mua-dien-thoai", "top-",
    )

    def add_listing(response: requests.Response, listing_url: str) -> None:
        soup = BeautifulSoup(response.content, "html.parser", from_encoding="utf-8")
        main = soup.find("main") or soup
        for anchor in main.find_all("a", href=True):
            href = urljoin(listing_url, anchor.get("href", "")).split("#", 1)[0]
            parsed = urlparse(href)
            slug = parsed.path.strip("/").casefold()
            text = normalize_text(anchor.get_text(" ", strip=True))
            if parsed.query or parsed.netloc not in {"www.xtmobile.vn", "xtmobile.vn"}:
                continue
            if not any(marker in slug for marker in ("iphone", "samsung", "galaxy", "xiaomi", "redmi", "poco", "oppo", "vivo", "realme", "honor", "oneplus", "google", "motorola", "nubia", "huawei", "tecno")):
                continue
            if not re.search(r"\d", slug) or any(token in slug for token in (*article_tokens, "series", "ipad", "macbook", "cu", "likenew", "like-new", "phu-kien")):
                continue
            if not re.search(r"\d[\d.,]*\s*đ", text, re.I):
                continue
            if is_used_or_imported(slug, text) or not allowed(parser, href):
                continue
            category_urls.add(href)

    polite_sleep(delay)
    category_response = checked_get(session, CATEGORY_URL)
    if category_response.status_code != 200:
        raise StopSource(f"phone category HTTP {category_response.status_code}")
    (run_dir / "category.html").write_bytes(category_response.content)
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
                if key in {"apple", "samsung", "xiaomi"} and not urlparse(href).query and allowed(parser, href):
                    if href != home_url and path not in {"dien-thoai", "dien-thoai-cu"}:
                        brand_categories.setdefault(key, href)
            for index, listing_url in enumerate([brand_categories[k] for k in ("apple", "samsung", "xiaomi") if k in brand_categories], 1):
                polite_sleep(delay)
                response = checked_get(session, listing_url)
                if response.status_code == 200:
                    (run_dir / f"brand_category_{index}.html").write_bytes(response.content)
                    add_listing(response, listing_url)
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


def check_permission_evidence(path: Path | None) -> None:
    if path is None:
        raise SystemExit("XTmobile expansion is blocked: provide documented permission with --permission-evidence; --tos-confirmed alone is insufficient.")
    try:
        evidence = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SystemExit(f"Cannot read permission evidence: {exc}") from exc
    required = {"source": BASE_URL, "automated_collection": True, "dataset_reuse": True}
    if any(evidence.get(key) != value for key, value in required.items()) or not evidence.get("grant_url"):
        raise SystemExit("Permission evidence must document XTmobile's grant for automated collection and dataset reuse, with grant_url.")


def write_source_log(run_dir: Path, *, checked_on: str, status: str, products: int, variants: int, rows: int, missing: str, issues: str, owner: str) -> None:
    record = {
        "retailer": RETAILER, "source_url": CATEGORY_URL, "checked_on": checked_on,
        "permission_status": status, "method": "requests_beautifulsoup_ssr_specs_table",
        "products_found": str(products), "unique_variants": str(variants), "valid_rows": str(rows),
        "missing_notes": missing, "issues": issues, "owner": owner,
    }
    for path in (run_dir / f"source_log_{SLUG}.csv", SOURCE_LOG_PATH):
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=LOG_COLUMNS)
            writer.writeheader()
            writer.writerow(record)


def run(args: argparse.Namespace) -> None:
    check_permission_evidence(args.permission_evidence)
    run_dir = RAW_ROOT / datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    run_dir.mkdir(parents=True, exist_ok=False)
    session = make_session()
    checked_on = date.today().isoformat()
    rows: list[dict[str, str]] = []
    unmatched: set[str] = set()
    status = "robots_ok_permission_documented"
    issues: list[str] = []
    events_path = run_dir / "events.jsonl"
    raw_path = run_dir / "raw_records.jsonl"
    selected_urls: list[str] = []
    events: list[dict[str, object]] = []
    try:
        robots_response = checked_get(session, f"{BASE_URL}/robots.txt")
        if robots_response.status_code != 200:
            raise StopSource(f"robots.txt HTTP {robots_response.status_code}")
        robots_text = robots_response.content.decode("utf-8", errors="replace")
        (run_dir / "robots.txt").write_text(redact_pii(robots_text), encoding="utf-8")
        parser = urllib.robotparser.RobotFileParser()
        parser.parse(robots_text.splitlines())
        delay = crawl_delay(parser)
        if not allowed(parser, CATEGORY_URL):
            raise StopSource(f"robots.txt denies phone category: {CATEGORY_URL}")
        candidate_urls = discover_product_urls(session, parser, robots_text, delay, run_dir)
        if args.urls:
            given = [line.strip() for line in Path(args.urls).read_text(encoding="utf-8").splitlines() if line.strip() and not line.strip().startswith("#")]
            candidate_urls = [url for url in given if url in set(candidate_urls)]
        selected_urls = stratified_sample(candidate_urls, args.limit)
        if args.resume_from:
            completed = set()
            checkpoint_path = Path(args.resume_from)
            if checkpoint_path.exists():
                for line in checkpoint_path.read_text(encoding="utf-8", errors="replace").splitlines():
                    try:
                        completed.add(json.loads(line).get("url", ""))
                    except json.JSONDecodeError:
                        completed.add(line.strip())
            selected_urls = [url for url in selected_urls if url not in completed]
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
                    save_sanitized_html(response, run_dir / f"sample_{index:03d}.html")
                    event = {"url": url, "status": "ok", "offer_id": row["offer_id"], "price_vnd": row["sale_price_vnd"]}
                else:
                    event = {"url": url, "status": result}
                event_file.write(json.dumps(event, ensure_ascii=False) + "\n")
                events.append(event)
                print(f"[{index}/{len(selected_urls)}] {event['status']}: {url}")
    except StopSource as exc:
        status = "blocked_or_stopped"
        issues.append(str(exc))
        with events_path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps({"status": "stopped", "reason": str(exc)}, ensure_ascii=False) + "\n")

    deduped = deduplicate_rows(rows)
    if deduped:
        write_csv(merge_existing_rows(deduped, INTERIM_PATH), INTERIM_PATH)
    missing = "; ".join(f"{feature}:{sum(row[feature] == '' for row in deduped) * 100 / len(deduped):.1f}%" for feature in FEATURES if deduped and any(row[feature] == "" for row in deduped)) or "none"
    if unmatched:
        issues.append(f"unmatched_labels={'; '.join(sorted(unmatched))}")
    (run_dir / "unmatched_labels.json").write_text(json.dumps(sorted(unmatched), ensure_ascii=False, indent=2), encoding="utf-8")
    write_source_log(run_dir, checked_on=checked_on, status=status, products=len(candidate_urls) if "candidate_urls" in locals() else 0, variants=len({r['variant_id'] for r in deduped}), rows=len(deduped), missing=missing, issues="; ".join(issues) or "none", owner=args.owner)
    if not deduped:
        print(f"No valid rows; inspect {events_path}. Source log records the outcome.")
    else:
        print(f"Saved {len(deduped)} rows to {INTERIM_PATH}")
    print(f"Raw run: {run_dir}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=25)
    parser.add_argument("--delay", type=float, default=DEFAULT_DELAY)
    parser.add_argument("--owner", default="TV4")
    parser.add_argument("--permission-evidence", type=Path, help="JSON record of source grant for automated collection and dataset reuse")
    parser.add_argument("--urls", help="Optional URL list; entries must also occur in robots-allowed sitemap URLs")
    parser.add_argument("--resume-from", help="JSONL events or completed URL list")
    args = parser.parse_args()
    if args.limit <= 0:
        raise SystemExit("--limit must be positive")
    run(args)


if __name__ == "__main__":
    main()
