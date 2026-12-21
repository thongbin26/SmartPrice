"""Decoder tối giản cho payload Next.js App Router RSC Flight của FPT Shop."""
from __future__ import annotations

import json
import re
import unicodedata
from typing import Any

PUSH_RE = re.compile(
    r'self\.__next_f\.push\(\[\s*1\s*,\s*("(?:\\.|[^"\\])*")\s*\]\)',
    re.DOTALL,
)
ID_RE = re.compile(r"^([0-9a-fA-F]+):")
REF_RE = re.compile(r"^\$([0-9a-fA-F]+)$")
TEXT_HDR_RE = re.compile(r"^T([0-9a-fA-F]+),")


def norm_text(val: Any) -> str:
    if val is None:
        return ""
    s = unicodedata.normalize("NFC", str(val)).strip()
    return re.sub(r"\s+", " ", s)


def flatten_value(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, (str, int, float, bool)):
        return norm_text(val)
    if isinstance(val, list):
        parts = [flatten_value(x) for x in val]
        return ", ".join(p for p in parts if p)
    if isinstance(val, dict):
        for k in ("displayName", "name", "value", "title", "label"):
            if k in val and val[k] not in (None, ""):
                return flatten_value(val[k])
        return json.dumps(val, ensure_ascii=False)
    return norm_text(val)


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


def resolve_refs(
    obj: Any,
    chunks: dict[str, Any],
    depth: int = 0,
    seen: frozenset[str] = frozenset(),
) -> Any:
    if depth > 10:
        return obj
    if isinstance(obj, str):
        m = REF_RE.match(obj)
        if m:
            cid = m.group(1)
            if cid in chunks and cid not in seen:
                return resolve_refs(chunks[cid], chunks, depth + 1, seen | {cid})
        return obj
    if isinstance(obj, list):
        return [resolve_refs(x, chunks, depth + 1, seen) for x in obj]
    if isinstance(obj, dict):
        return {k: resolve_refs(v, chunks, depth + 1, seen) for k, v in obj.items()}
    return obj


def _walk_dicts(obj: Any):
    if isinstance(obj, dict):
        yield obj
        for v in obj.values():
            yield from _walk_dicts(v)
    elif isinstance(obj, list):
        for item in obj:
            yield from _walk_dicts(item)


def extract_fptshop_candidates(html: str) -> dict[str, Any]:
    """Trích ứng viên thông số (có `isCompare` & `value`) và giá (loại bỏ promo thanh toán)."""
    stream = extract_flight_stream(html)
    chunks = parse_flight_chunks(stream)

    specs: list[dict[str, str]] = []
    seen_specs: set[tuple[str, str, str]] = set()
    prices: list[dict[str, Any]] = []
    seen_prices: set[str] = set()

    for raw_val in chunks.values():
        resolved = resolve_refs(raw_val, chunks)
        for d in _walk_dicts(resolved):
            if "isCompare" in d and "value" in d:
                label = norm_text(
                    d.get("displayName")
                    or d.get("name")
                    or d.get("attributeName")
                    or d.get("title")
                    or d.get("label")
                )
                val_str = flatten_value(d.get("value"))
                unit = norm_text(d.get("unit"))
                key = (label, val_str, unit)
                if (label or val_str) and key not in seen_specs:
                    seen_specs.add(key)
                    specs.append({"label": label, "value": val_str, "unit": unit})

            if d.get("promotionType") == "UsePaymentMethod":
                continue
            if "finalPrice" in d or ("price" in d and "statusOnWeb" in d):
                compact = {
                    k: d.get(k)
                    for k in (
                        "sku",
                        "code",
                        "slug",
                        "name",
                        "displayName",
                        "shortDisplayName",
                        "price",
                        "finalPrice",
                        "statusOnWeb",
                        "endTime",
                    )
                    if k in d and not isinstance(d.get(k), (dict, list))
                }
                if compact:
                    sig = json.dumps(compact, sort_keys=True, ensure_ascii=False)
                    if sig not in seen_prices:
                        seen_prices.add(sig)
                        prices.append(compact)

    return {
        "stream_len": len(stream),
        "chunk_count": len(chunks),
        "specs": specs,
        "price_candidates": prices,
    }
