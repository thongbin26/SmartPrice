"""Shared parsers for FPT Shop and Di Động Việt."""
import re
from urllib.parse import urlsplit


def url_key(url):
    """Ignore fragments, tracking parameters and scheme; retain product query IDs."""
    from urllib.parse import parse_qsl, urlencode
    p = urlsplit(str(url))
    query = sorted((k, v) for k, v in parse_qsl(p.query)
                   if not k.lower().startswith(("utm_", "fbclid", "gclid")))
    return (p.hostname or "").removeprefix("www."), p.path.rstrip("/"), urlencode(query)


def parse_price(json_ld, page_text):
    offers = json_ld.get("offers")
    for offer in offers if isinstance(offers, list) else [offers]:
        if not isinstance(offer, dict) or str(offer.get("priceCurrency", "VND")).upper() != "VND":
            continue
        value = str(offer.get("price") or offer.get("lowPrice") or "").strip()
        value = re.sub(r"\s*(?:VND|₫|đ)$", "", value, flags=re.I)
        value = re.sub(r"[.,]0{1,2}$", "", value)
        if re.fullmatch(r"\d{1,3}([., ])\d{3}(?:\1\d{3})*", value):
            value = re.sub(r"\D", "", value)
        if value.isdecimal() and int(value) > 100_000:
            return str(int(value))
    if offers:
        return ""  # Do not substitute an unrelated price from another product.
    prices = set(re.findall(r"(?<![\d.])(\d{1,3}(?:\.\d{3}){2})\s*[₫đ]", page_text))
    return prices.pop().replace(".", "") if len(prices) == 1 else ""


def parse_ram_storage(title):
    """Do not pick up accessory sizes or alternate configurations from page text."""
    ram = re.search(r"\bRAM[: ]*(\d{1,2})\s*GB\b", title, re.I)
    if not ram:
        ram = re.search(r"\b([1-9]|1\d|2[0-4])\s*GB\b", title, re.I)
    storage = re.search(r"\b(?:(32|64|128|256|512|1024|2048)\s*GB|([12])\s*TB)\b", title, re.I)
    size = (storage[1] or str(int(storage[2]) * 1024)) if storage else ""
    return (ram[1] if ram and int(ram[1]) <= 24 else ""), size
