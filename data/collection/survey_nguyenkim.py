"""TV3: Survey Nguyễn Kim public smartphone category pages (/dien-thoai.c?page=N)."""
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
BASE_URL = "https://www.nguyenkim.com"
LISTING_URL = f"{BASE_URL}/dien-thoai.c"
FEATURE_PHONE_RE = re.compile(r"(?i)(?:nokia-(?:105|110|220|3210)|hmd-105|masstel|itel-it)")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--max-pages", type=int, default=20, help="Max listing pages to scan")
    parser.add_argument("--delay", type=float, default=1.0, help="Polite delay between requests (s)")
    args = parser.parse_args()

    today = datetime.now().strftime("%Y-%m-%d")
    links: list[tuple[str, str, str]] = []
    seen: set[str] = set()

    session = requests.Session()
    session.headers.update(HEADERS)

    for page in range(1, args.max_pages + 1):
        url = f"{LISTING_URL}?page={page}" if page > 1 else LISTING_URL
        resp = None
        for attempt in range(1, 4):
            time.sleep(args.delay * attempt)
            try:
                resp = session.get(url, timeout=25)
                if resp.status_code == 200:
                    break
            except requests.RequestException as exc:
                print(f"[RETRY {attempt}/3] Page {page}: {exc}")
        if resp is None or resp.status_code != 200:
            print(f"[STOP] Page {page} failed")
            break

        soup = BeautifulSoup(resp.text, "html.parser")
        added = 0
        for a in soup.select("a[href]"):
            href = a.get("href", "").split("?")[0].split("#")[0]
            if href.startswith(BASE_URL):
                href = href[len(BASE_URL):]
            if not href.startswith("/dien-thoai-") or href.count("/") != 1:
                continue
            if FEATURE_PHONE_RE.search(href):
                continue
            full = BASE_URL + href
            if full not in seen:
                seen.add(full)
                links.append((full, today, url))
                added += 1

        print(f"[Page {page}] +{added} URLs (total={len(links)})")
        if added == 0:
            break

    out_dir = Path("data/raw/nguyenkim")
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"nguyenkim_urls_{today}.csv"
    with out_path.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["url", "lastmod", "source_page"])
        w.writerows(links)

    print(f"Saved {len(links)} Nguyen Kim URLs to {out_path}")


if __name__ == "__main__":
    main()
