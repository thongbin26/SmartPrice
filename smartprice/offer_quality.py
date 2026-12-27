"""Conservative parsers for product specifications; no inferred missing values."""
import re
import unicodedata

def _plain(text):
    return unicodedata.normalize("NFC", str(text or "")).casefold().strip()

def battery_mah(text, *, capacity_field=False):
    s = _plain(text)
    m = re.search(r"(?<!\d)(\d{1,2}[.,]\d{3}|\d{4,5})\s*mah\b", s)
    if m:
        value = int(re.sub(r"\D", "", m.group(1)))
    elif capacity_field and re.fullmatch(r"\d{1,2}[.,]\d{3}|\d{4,5}", s):
        value = int(re.sub(r"\D", "", s))
    else:
        return ""
    return value if 1500 <= value <= 15000 else ""

def operating_system(text, brand=""):
    s = _plain(text)
    if any(k in s for k in ("android", "hyperos", "miui", "originos", "coloros", "magicos", "hios", "flyme",
                            "one ui", "funtouch", "realme ui", "nothing os", "doke os", "myos", "xos")):
        return "Android"
    if re.search(r"\bios\b", s) and _plain(brand) == "apple":
        return "iOS"
    return ""

def ois_flag(text):
    s = _plain(text)
    signal = r"(?:\bois\b|chống rung quang(?: học)?)"
    if re.search(r"(?:không(?: có| hỗ trợ)?|no|without)\s+" + signal, s) or re.search(signal + r"\s*[:\-]?\s*(?:không|no)\b", s):
        return 0
    if re.search(signal, s):
        return 1
    return ""

def network_flag(title, specs="", explicit_5g=""):
    t = _plain(title)
    if re.search(r"\b5g\b",t) and not re.search(r"\b(?:4g|lte)\b",t):
        return 1
    if re.search(r"\b(?:4g|lte)\b",t) and not re.search(r"\b5g\b",t):
        return 0
    v = _plain(explicit_5g)
    s = _plain(specs)
    if v in {"không","no","false","0","không hỗ trợ"} or re.search(r"(?:không(?: có| hỗ trợ)?|no|without)\s+5g\b", s):
        return 0
    if v in {"có","yes","true","1","hỗ trợ"} or re.search(r"\b5g\b",s) or re.search(r"\b5g\b",v):
        return 1
    if re.search(r"(?:chỉ|only)\s+(?:4g|lte)\b",s):
        return 0
    return ""
