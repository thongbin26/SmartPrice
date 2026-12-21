"""Polite, PII-minimizing public-page survey helpers for candidate retailers."""
from __future__ import annotations

import html
import json
import random
import re
import time
import unicodedata
import urllib.robotparser
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

USER_AGENT = "SmartPriceAcademicBot/1.0 (student data quality project)"
MIN_DELAY = 2.5
JITTER = 1.5
BLOCK_MARKERS = ("captcha", "cf-challenge", "cloudflare", "verify you are human")
PII_RE = re.compile(r"(?i)([\w.+-]+@[\w.-]+\.[a-z]{2,}|(?<!\d)(?:\+?84|0)(?:[ .()-]*\d){8,10}(?!\d))")


class SurveyStop(RuntimeError):
    pass


def make_session() -> requests.Session:
    session = requests.Session()
    session.headers.update({
        "User-Agent": USER_AGENT,
        "Accept-Language": "vi-VN,vi;q=0.9,en;q=0.5",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    })
    return session


def request(session: requests.Session, url: str, delay: float, *, robots: bool = False) -> requests.Response:
    time.sleep(random.uniform(max(MIN_DELAY, delay), max(MIN_DELAY, delay) + JITTER))
    try:
        response = session.get(url, timeout=(10, 20), allow_redirects=True)
    except requests.RequestException as exc:
        raise SurveyStop(f"fetch_error: {type(exc).__name__}: {exc}") from exc
    if response.status_code in (403, 429, 503):
        raise SurveyStop(f"HTTP {response.status_code}; stopped without retry")
    body = response.content[:200_000].decode("utf-8", errors="replace").lower()
    if any(marker in body for marker in BLOCK_MARKERS):
        raise SurveyStop("CAPTCHA/Cloudflare challenge marker; stopped without retry")
    if robots and response.status_code != 200:
        raise SurveyStop(f"robots.txt returned HTTP {response.status_code}; stopped")
    return response


def parse_robots(text: str) -> urllib.robotparser.RobotFileParser:
    parser = urllib.robotparser.RobotFileParser()
    parser.parse(text.splitlines())
    return parser


def crawl_delay(parser: urllib.robotparser.RobotFileParser) -> float:
    rules = [parser.crawl_delay(agent) for agent in (USER_AGENT, "*")]
    values = [float(value) for value in rules if value is not None]
    return max([MIN_DELAY, *values])


def allowed(parser: urllib.robotparser.RobotFileParser, url: str) -> bool:
    return parser.can_fetch(USER_AGENT, url) and parser.can_fetch("*", url)


def page_links(soup: BeautifulSoup, base_url: str) -> list[tuple[str, str]]:
    links = []
    for anchor in soup.select("a[href]"):
        target = urljoin(base_url, anchor.get("href", "")).split("#", 1)[0]
        if urlparse(target).scheme in {"http", "https"}:
            links.append((" ".join(anchor.get_text(" ", strip=True).split()), target))
    return links


def redact_pii(value: str) -> str:
    value = html.unescape(value)
    value = PII_RE.sub("[REDACTED]", value)
    value = unicodedata.normalize("NFC", value)
    return value


def save_sanitized_html(response: requests.Response, path: Path) -> str:
    soup = BeautifulSoup(response.content, "html.parser", from_encoding="utf-8")
    for node in soup.select("script, style, noscript, iframe, form, input, textarea, button, footer, header, nav"):
        node.decompose()
    for node in soup.select("[class*=review i], [id*=review i], [class*=comment i], [id*=comment i], [class*=author i], [itemprop=author]"):
        node.decompose()
    # Remove structured review/author data and all contact attributes before writing the sample.
    for node in soup.select('script[type="application/ld+json"]'):
        node.decompose()
    text = redact_pii(str(soup))
    path.write_text(text, encoding="utf-8")
    return BeautifulSoup(text, "html.parser").get_text(" ", strip=True)


def parse_sitemap_locations(xml_bytes: bytes) -> tuple[list[str], list[str]]:
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError:
        return [], []
    locations = [el.text.strip() for el in root.findall(".//{*}loc") if el.text and el.text.strip()]
    if root.tag.lower().endswith("sitemapindex"):
        return locations, []
    return [], locations


def run_survey(*, slug: str, base_url: str, category_hints: tuple[str, ...], product_hints: tuple[str, ...], max_pages: int = 5) -> None:
    if not 3 <= max_pages <= 5:
        raise SystemExit("--max-pages must be 3..5")
    run_dir = Path(__file__).resolve().parents[1] / "raw" / slug / f"survey_{datetime.now():%Y%m%d_%H%M%S}"
    run_dir.mkdir(parents=True, exist_ok=False)
    session = make_session()
    events: list[dict[str, str]] = []
    robots_url = urljoin(base_url, "/robots.txt")
    try:
        robots_response = request(session, robots_url, MIN_DELAY, robots=True)
        robots_text = robots_response.content.decode("utf-8", errors="replace")
        (run_dir / "robots.txt").write_text(redact_pii(robots_text), encoding="utf-8")
        parser = parse_robots(robots_text)
        delay = crawl_delay(parser)
        home = base_url.rstrip("/") + "/"
        if not allowed(parser, home):
            raise SurveyStop(f"robots denies homepage: {home}")

        sitemap_urls = [line.split(":", 1)[1].strip() for line in robots_text.splitlines() if line.lower().startswith("sitemap:")]
        for sitemap_url in sitemap_urls:
            if not allowed(parser, sitemap_url):
                events.append({"url": sitemap_url, "status": "skipped_robots"})
                continue
            response = request(session, sitemap_url, delay)
            if response.status_code == 200:
                (run_dir / "robots_declared_sitemap.xml").write_bytes(response.content)
                break

        response = request(session, home, delay)
        if response.status_code != 200:
            raise SurveyStop(f"homepage HTTP {response.status_code}")
        home_soup = BeautifulSoup(response.content, "html.parser", from_encoding="utf-8")
        links = page_links(home_soup, home)
        legal_links = [(label, url) for label, url in links if re.search(r"quy chế|điều khoản|điều kiện|terms of service|terms and conditions", label, re.I)]
        disqualifiers = ("-cu", "/cu", "likenew", "like-new", "tablet", "ipad", "phu-kien", "phu kien")
        category_links = [
            (label, url) for label, url in links
            if any(h in (label + " " + url).lower() for h in category_hints)
            and not any(token in (label + " " + url).lower() for token in disqualifiers)
            and not urlparse(url).query
        ]
        category_links.sort(key=lambda pair: (0 if urlparse(pair[1]).path.rstrip("/").lower() == "/dien-thoai" else 1, len(pair[1])))
        legal = next((url for _, url in legal_links if allowed(parser, url)), None)
        if legal:
            response = request(session, legal, delay)
            (run_dir / "terms_review.txt").write_text(redact_pii(BeautifulSoup(response.content, "html.parser").get_text(" ", strip=True)), encoding="utf-8")
        else:
            events.append({"url": home, "status": "terms_link_not_found"})

        category = next((url for _, url in category_links if allowed(parser, url)), None)
        if category is None:
            raise SurveyStop("No robots-allowed phone category link discovered from homepage")
        response = request(session, category, delay)
        if response.status_code != 200:
            raise SurveyStop(f"category HTTP {response.status_code}")
        category_text = save_sanitized_html(response, run_dir / "category_sample.html")
        category_soup = BeautifulSoup(response.content, "html.parser", from_encoding="utf-8")
        product_links = []
        for label, url in page_links(category_soup, category):
            candidate = (label + " " + url).lower()
            if any(hint in candidate for hint in product_hints) and re.search(r"\d", urlparse(url).path) and url not in {category, home} and allowed(parser, url):
                if any(token in candidate for token in disqualifiers) or "series" in candidate or urlparse(url).query:
                    continue
                if urlparse(url).netloc == urlparse(base_url).netloc and url not in product_links:
                    product_links.append(url)
        # Home, legal policy and category pages consume three page requests.
        max_product_pages = max(0, max_pages - 3)
        page_notes = []
        for i, url in enumerate(product_links[:max_product_pages], 1):
            response = request(session, url, delay)
            if response.status_code != 200:
                events.append({"url": url, "status": f"http_{response.status_code}"})
                continue
            clean_text = save_sanitized_html(response, run_dir / f"product_sample_{i}.html")
            page_notes.append({"url": url, "text_excerpt": clean_text[:1400]})
            events.append({"url": url, "status": "sample_saved"})

        sitemap_candidate_count = 0
        map_path = run_dir / "robots_declared_sitemap.xml"
        if map_path.exists():
            nested, locations = parse_sitemap_locations(map_path.read_bytes())
            sitemap_candidate_count = len(locations) + len(nested)
        result = {
            "source": base_url,
            "robots_url": robots_url,
            "crawl_delay_sec": delay,
            "robots_home_allowed": allowed(parser, home),
            "robots_category_allowed": allowed(parser, category),
            "category_url_discovered": category,
            "legal_url_discovered": legal or "",
            "robots_sitemap_urls": sitemap_urls,
            "sitemap_top_level_url_count": sitemap_candidate_count,
            "product_candidate_links_found": len(product_links),
            "product_samples": page_notes,
            "category_excerpt": category_text[:2500],
            "events": events,
        }
        (run_dir / "survey.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({k: v for k, v in result.items() if k not in {"category_excerpt", "product_samples"}}, ensure_ascii=False, indent=2))
        print(f"Samples saved to {run_dir}")
    except SurveyStop as exc:
        (run_dir / "survey_stop.txt").write_text(str(exc), encoding="utf-8")
        (run_dir / "events.jsonl").write_text(json.dumps({"status": "stopped", "reason": str(exc)}, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"STOPPED: {exc}\nRun directory: {run_dir}")

