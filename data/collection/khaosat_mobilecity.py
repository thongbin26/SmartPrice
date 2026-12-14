from __future__ import annotations
import argparse
import csv
import re
import time
from datetime import datetime
from pathlib import Path
import requests
from bs4 import BeautifulSoup

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept-Language": "vi-VN,vi;q=0.9",
}
BRAND_PAGES = [
    "https://mobilecity.vn/dien-thoai",
    "https://mobilecity.vn/dien-thoai-xiaomi",
    "https://mobilecity.vn/dien-thoai-samsung",
    "https://mobilecity.vn/dien-thoai-iphone",
    "https://mobilecity.vn/dien-thoai-oppo",
    "https://mobilecity.vn/dien-thoai-vivo",
    "https://mobilecity.vn/dien-thoai-realme",
    "https://mobilecity.vn/dien-thoai-honor",
    "https://mobilecity.vn/dien-thoai-tecno",
    "https://mobilecity.vn/dien-thoai-nubia",
]
EXCLUDE_URL_RE = re.compile(
    r"(?i)(?:-cu(?:\.html|-)|like-?new|99%|da-kich-hoat|may-cu|/tin-tuc/|/dich-vu/|/phu-kien/|/sua-chua/|/tablet/|/may-tinh-bang/|/laptop/|/dong-ho/)"
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--max-pages", type=int, default=4, help="Max pagination pages per category")
    parser.add_argument("--delay", type=float, default=1.0, help="Polite delay between requests (s)")
    args = parser.parse_args()

    today = datetime.now().strftime("%Y-%m-%d")
    session = requests.Session()
    session.headers.update(HEADERS)

    links: list[tuple[str, str, str]] = []
    seen: set[str] = set()

    for base in BRAND_PAGES:
        for page in range(1, args.max_pages + 1):
            url = f"{base}?page={page}" if page > 1 else base
            time.sleep(args.delay)
            try:
                resp = session.get(url, timeout=25)
            except requests.RequestException as exc:
                print(f"[ERR] {url}: {exc}")
                break
            if resp.status_code != 200:
                break

            soup = BeautifulSoup(resp.text, "html.parser")
            added = 0
            for a in soup.select("a[href]"):
                href = a.get("href", "").split("?")[0].split("#")[0]
                if not href.startswith("https://mobilecity.vn/"):
                    continue
                if not href.endswith(".html"):
                    continue
                if "/dien-thoai/" not in href:
                    continue
                if EXCLUDE_URL_RE.search(href):
                    continue
                if href not in seen:
                    seen.add(href)
                    links.append((href, today, url))
                    added += 1

            print(f"[{url}] +{added} new URLs (total={len(links)})")
            if added == 0:
                break

    out_dir = Path("data/raw/mobilecity")
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"mobilecity_urls_{today}.csv"
    with out_path.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["url", "lastmod", "source_page"])
        w.writerows(links)

    print(f"Saved {len(links)} MobileCity NEW smartphone URLs to {out_path}")


if __name__ == "__main__":
    main()
