"""TV3-01: Survey Viettel Store sitemap and robots.txt for smartphone URLs."""
from __future__ import annotations

import argparse
import csv
import html
import re
import time
from datetime import datetime
from pathlib import Path
import requests

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
}
SITEMAP_URL = "https://viettelstore.vn/sitemap.xml"
DEFAULT_DELAY = 1.5


def fetch_text(url: str, delay: float = DEFAULT_DELAY) -> str | None:
    time.sleep(delay)
    try:
        resp = requests.get(url, headers=HEADERS, timeout=30)
    except requests.RequestException as exc:
        print(f"[ERR] Network error fetching {url}: {exc}")
        return None
    print(f"[{resp.status_code}] {url}")
    return resp.text if resp.status_code == 200 else None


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
    parser.add_argument("--delay", type=float, default=DEFAULT_DELAY)
    args = parser.parse_args()

    xml = fetch_text(SITEMAP_URL, delay=args.delay)
    if xml is None:
        raise SystemExit("Cannot download Viettel Store sitemap.")

    links: list[tuple[str, str, str]] = []
    seen: set[str] = set()
    for link, lastmod in extract_urls_and_lastmod(xml):
        if "/dien-thoai/" in link and link.endswith(".html") and "/phu-kien/" not in link:
            if link not in seen:
                seen.add(link)
                links.append((link, lastmod, SITEMAP_URL))

    today = datetime.now().strftime("%Y-%m-%d")
    out_dir = Path("data/raw/viettelstore")
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"viettel_urls_{today}.csv"
    with out_path.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["url", "lastmod", "sitemap_source"])
        w.writerows(links)

    print(f"Saved {len(links)} smartphone URLs to {out_path}")


if __name__ == "__main__":
    main()
