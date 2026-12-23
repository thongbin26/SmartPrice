"""TV3-01: Survey Thế Giới Di Động (TGDD) sitemap and robots.txt for smartphone URLs."""
from __future__ import annotations

import argparse
import csv
import html
import os
import re
import time
from datetime import datetime
from pathlib import Path
import requests
from bs4 import BeautifulSoup

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
}
SITEMAP_INDEX_URL = "https://www.thegioididong.com/newsitemap/sitemap-product"
YEARS = ("2024-", "2025-", "2026-")
DEFAULT_DELAY = 5.0  # Respect robots.txt Crawl-delay: 5


def fetch_text(url: str, delay: float = DEFAULT_DELAY) -> str | None:
    time.sleep(delay)
    try:
        resp = requests.get(url, headers=HEADERS, timeout=30)
    except requests.RequestException as exc:
        print(f"[ERR] Network error fetching {url}: {exc}")
        return None
    print(f"[{resp.status_code}] {url}")
    return resp.text if resp.status_code == 200 else None


def extract_locs(xml_text: str) -> list[str]:
    return [html.unescape(u) for u in re.findall(r"<loc>(.*?)</loc>", xml_text)]


def extract_urls_and_lastmod(xml_text: str) -> list[tuple[str, str]]:
    blocks = re.findall(r"<url>(.*?)</url>", xml_text, flags=re.DOTALL)
    out = []
    for blk in blocks:
        loc = re.search(r"<loc>(.*?)</loc>", blk)
        mod = re.search(r"<lastmod>(.*?)</lastmod>", blk)
        if loc:
            out.append((html.unescape(loc.group(1)), mod.group(1) if mod else ""))
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--max-sitemaps", type=int, default=0, help="Limit sub-sitemaps (0 = all matching years)")
    parser.add_argument("--include-listing", action="store_true", help="Also collect active links from /dtdd listing page")
    parser.add_argument("--delay", type=float, default=DEFAULT_DELAY, help="Crawl delay in seconds (min 5s per robots.txt)")
    args = parser.parse_args()
    delay = max(args.delay, DEFAULT_DELAY)

    links: list[tuple[str, str, str]] = []
    seen: set[str] = set()
    today = datetime.now().strftime("%Y-%m-%d")

    if args.include_listing:
        listing_urls = [
            "https://www.thegioididong.com/dtdd",
            "https://www.thegioididong.com/dtdd-apple-iphone",
            "https://www.thegioididong.com/dtdd-samsung",
            "https://www.thegioididong.com/dtdd-xiaomi",
            "https://www.thegioididong.com/dtdd-oppo",
            "https://www.thegioididong.com/dtdd-vivo",
            "https://www.thegioididong.com/dtdd-realme",
            "https://www.thegioididong.com/dtdd-honor",
        ]
        for listing_url in listing_urls:
            html_text = fetch_text(listing_url, delay=delay)
            if not html_text:
                continue
            soup = BeautifulSoup(html_text, "html.parser")
            added = 0
            for a in soup.select('a[href^="/dtdd/"]'):
                href = a.get("href", "").split("?")[0].split("#")[0]
                if href.count("/") == 2 and not any(x in href for x in ("tra-gop", "cu-gia-re", "may-doi-tra")):
                    full = "https://www.thegioididong.com" + href
                    if full not in seen:
                        seen.add(full)
                        links.append((full, today, listing_url))
                        added += 1
            print(f"  +{added} active URLs from {listing_url} (total={len(links)})")

    index_xml = fetch_text(SITEMAP_INDEX_URL, delay=delay)
    if index_xml is not None:
        all_subs = extract_locs(index_xml)
        target_subs = [u for u in all_subs if any(f"sitemap-product-{yr}" in u for yr in YEARS)]
        target_subs.sort(reverse=True)
        if args.max_sitemaps > 0:
            target_subs = target_subs[: args.max_sitemaps]
        print(f"Total sub-sitemaps: {len(all_subs)} | Selected: {len(target_subs)}")
        for idx, sub_url in enumerate(target_subs, start=1):
            print(f"--- [{idx}/{len(target_subs)}] {sub_url}")
            xml = fetch_text(sub_url, delay=delay)
            if xml is None:
                continue
            for link, lastmod in extract_urls_and_lastmod(xml):
                if "/dtdd/" in link and link not in seen:
                    seen.add(link)
                    links.append((link, lastmod, sub_url))

    out_dir = Path("data/raw/thegioididong")
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"dtdd_urls_{today}.csv"
    with out_path.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["url", "lastmod", "sitemap_source"])
        w.writerows(links)

    print(f"Saved {len(links)} /dtdd/ URLs to {out_path}")


if __name__ == "__main__":
    main()
