"""HTML for the parts Streamlit has no widget for. Everything that came from outside is escaped here."""
from html import escape

LEAST_SCALE = 70  # Triệu đồng.
SHOWN_GROUPS = 8
PALE, DEEP = (227, 234, 245), (31, 74, 135)  # Ends of the one-hue scale for medians.


def million(vnd, sign=False, digits=2):
    text = f"{abs(vnd) / 1e6:.{digits}f}".replace(".", ",")
    if not text.strip("0,"):
        return text
    return ("−" if vnd < 0 else "+" if sign else "") + text


def scale_max(vnd):
    """End of the ruler in triệu: a round ten, with some bare scale left after the price."""
    return max(LEAST_SCALE, -int(-((vnd or 0) / 1e6 + 5) // 10) * 10)


def ruler(price=None, base=None, old=False, top=None, full=False):
    """A tape measure pulled out from zero to the price, or all the way as the axis of a chart.

    Plain HTML, because st.html removes <svg>. Positions are percentages, so text never shrinks.
    """
    top = top or scale_max(max(price or 0, base or 0))
    last = (top - 1) // 10 * 10

    def at(vnd):
        return f"{100 * vnd / 1e6 / top:.3f}%"

    def caption(vnd, css, text):
        side = "" if vnd / 1e6 < top / 2 else " sp-left"
        return f'<span class="{css}{side}" style="left:{at(vnd)}"><b>{text} {million(vnd)}</b></span>'

    parts = []
    if price is not None:
        parts.append(f'<span class="sp-tape" style="width:{at(price)}"></span>')
    for v in range(top + 1):
        size = "sp-ten" if v % 10 == 0 else "sp-five" if v % 5 == 0 else "sp-one"
        on = " sp-on" if full or price is not None and v <= price / 1e6 else ""
        number = f"{v} triệu" if v == last else v if v % 10 == 0 and v < top else ""
        parts.append(f'<i class="{size}{on}" style="left:{at(v * 1e6)}">{number}</i>')
    label = f"Thước giá từ 0 đến {top} triệu đồng"
    if price is not None:
        parts.append(f'<span class="sp-hook" style="left:{at(price)}"></span>')
        if not old:
            label += f", giá ước tính {million(price)} triệu"
            parts.append(caption(price, "sp-price-label", "Giá ước tính"))
    if base is not None:
        parts.append(caption(base, "sp-base-label", "Mức xuất phát"))
    css = "sp-ruler" + (" sp-pulled" if price is not None else "") + (" sp-old" if old else "") + (" sp-full" if full else "")
    return f'<div class="{css}" role="img" aria-label="{label}"><div>{"".join(parts)}</div></div>'


def contributions(explanation, labels):
    """The largest groups as bars around zero; the rest is one summed row, so the rows still add up."""
    parts = sorted(((labels.get(c["group"], c["group"]), c["contribution"]) for c in explanation["contributions"]),
                   key=lambda part: -abs(part[1]))
    rows, rest = parts[:SHOWN_GROUPS], parts[SHOWN_GROUPS:]
    if rest:
        rows.append((f"{len(rest)} nhóm còn lại", sum(value for _, value in rest)))
    low, high = -min(0, *(v for _, v in rows)), max(0, *(v for _, v in rows))
    unit = 60 / ((low + high) or 1)  # Bars use 60% of the track; 20% on each side is for the numbers.
    zero = 20 + low * unit
    items = []
    for name, value in rows:
        width, up = abs(value) * unit, value > 0
        left = zero if up else zero - width
        place = f"left:calc({left + width:.3f}% + 8px)" if up else f"right:calc({100 - left:.3f}% + 8px)"
        items.append(
            f'<li><span class="sp-name">{escape(name)}</span><span class="sp-track">'
            f'<span class="sp-bar {"sp-up" if up else "sp-down"}" style="left:{left:.3f}%;width:{width:.3f}%"></span>'
            f'<span class="sp-value" style="{place}">{million(value, sign=True)}</span></span></li>')
    return (f'<div class="sp-why" style="--zero:{zero:.3f}%"><p class="sp-ends" aria-hidden="true"><span></span>'
            f'<span class="sp-track"><span class="sp-down">Kéo giá xuống</span><span class="sp-up">Đẩy giá lên</span></span></p>'
            f'<ul>{"".join(items)}</ul></div>')


def warning_lines(warnings, labels):
    return [f"{escape(labels.get(w['field'], w['field']))}: {escape(w['message'])}" for w in warnings if w["field"]]


def facts(rows):
    body = "".join(f'<tr><th scope="row">{escape(name)}</th><td>{escape(value)}</td></tr>' for name, value in rows)
    return f'<section class="sp-facts"><h3>Về lần định giá này</h3><table><tbody>{body}</tbody></table></section>'


def columns(bins, top, marked=(), name=None):
    """Offers per price band, standing on a ruler that ends at `top` triệu; `marked` is one brand's share."""
    most, share = max(b["offers"] for b in bins), {b["from_vnd"]: b["offers"] for b in marked}
    items = []
    for b in bins:
        low, high, count = b["from_vnd"] / 1e6, b["to_vnd"] / 1e6, b["offers"]
        tip, mark = f"{low:g} đến {high:g} triệu: {count} tin", ""
        if name:
            own = share.get(b["from_vnd"], 0)
            tip += f", trong đó {escape(name)} {own}"
            mark = f'<span class="sp-mark" style="height:{100 * own / count:.3f}%"></span>' if own else ""
        col = f'<span class="sp-col" style="height:{100 * count / most:.3f}%"><b>{count}</b>{mark}</span>' if count else ""
        items.append(f'<li style="left:{100 * low / top:.3f}%;width:{100 * (high - low) / top:.3f}%">{col}'
                     f'<span class="sp-tip {"sp-tip-right" if low >= top / 2 else "sp-tip-left"}">{tip}</span></li>')
    return f'<div class="sp-hist"><ul aria-label="Số tin bán theo khoảng giá">{"".join(items)}</ul></div>'


def ranges(groups, heading):
    """Median and middle half of each group on one scale. Groups without a price are listed below."""
    shown = [g for g in groups if g["median_vnd"] is not None]
    few = ", ".join(f"{escape(str(g['label']))} ({g['offers']})" for g in groups if g["median_vnd"] is None)
    note = f'<p class="sp-mute">Dưới 5 tin nên không hiện giá: {few}.</p>' if few else ""
    if not shown:
        return note
    step = 10 if max(g["q3_vnd"] for g in shown) <= 50e6 else 20
    top = -int(-max(g["q3_vnd"] for g in shown) / 1e6 // step) * step
    rows = []
    for g in shown:
        q1, median, q3 = (100 * g[k] / 1e6 / top for k in ("q1_vnd", "median_vnd", "q3_vnd"))
        rows.append(
            f'<tr><th scope="row">{escape(str(g["label"]))}</th><td class="sp-scale">'
            f'<span class="sp-half" style="left:{q1:.3f}%;width:{q3 - q1:.3f}%"></span>'
            f'<span class="sp-dot" style="left:{median:.3f}%"></span>'
            f'<span class="sp-tip">Nửa số tin nằm giữa: {million(g["q1_vnd"])} đến {million(g["q3_vnd"])} triệu</span></td>'
            f'<td><b>{million(g["median_vnd"])}</b></td><td class="sp-count">{g["offers"]} / {g["families"]}</td></tr>')
    ticks = "".join(f'<span style="left:{100 * v / top:.3f}%">{v}</span>' for v in range(0, top + 1, step))
    return (f'<table class="sp-ranges" style="--step:{100 * step / top:.3f}%"><thead><tr><th scope="col">{heading}</th>'
            f'<td></td><th scope="col">Trung vị</th><th scope="col">Tin / dòng máy</th></tr></thead><tbody>{"".join(rows)}'
            f'</tbody><tfoot aria-hidden="true"><tr><td></td><td class="sp-ticks">{ticks}</td><td></td><td></td></tr></tfoot>'
            f'</table>{note}')


def shade(part):
    """Background and text colour for a value between 0 and 1; the text always has a contrast of 4.5 or more."""
    rgb = [round(a + (b - a) * part) for a, b in zip(PALE, DEEP)]
    linear = [p / 12.92 if p <= 0.04045 else ((p + 0.055) / 1.055) ** 2.4 for p in (c / 255 for c in rgb)]
    luminance = sum(w * p for w, p in zip((0.2126, 0.7152, 0.0722), linear))
    return "#" + "".join(f"{c:02X}" for c in rgb), "#000000" if luminance > 0.179 else "#FFFFFF"


def memory(gb):
    return f"{gb / 1024:g}TB".replace(".", ",") if gb >= 1024 else f"{gb:g}GB"


def heat(groups, top_vnd):
    """Median price by RAM and storage. `top_vnd` gets the deepest shade, so a colour means the same in every filter."""
    cells = {(g["ram_gb"], g["storage_gb"]): g for g in groups}
    rams = sorted({ram for ram, _ in cells}, key=lambda ram: (ram is None, ram))
    sizes = sorted({size for _, size in cells})
    rows = []
    for ram in rams:
        row = [f'<th scope="row">{"Không rõ" if ram is None else memory(ram)}</th>']
        for size in sizes:
            g = cells.get((ram, size))
            if g is None:
                row.append('<td class="sp-none"><span class="sp-tip">Không có tin</span></td>')
            elif g["median_vnd"] is None:
                row.append(f'<td class="sp-few">{g["offers"]} tin</td>')
            else:
                back, ink = shade(min(1, g["median_vnd"] / top_vnd))
                row.append(f'<td style="background:{back};color:{ink}"><b>{million(g["median_vnd"], digits=1)}</b>'
                           f'{g["offers"]} tin</td>')
        rows.append(f'<tr>{"".join(row)}</tr>')
    heads = "".join(f'<th scope="col">{memory(size)}</th>' for size in sizes)
    return (f'<table class="sp-heat"><thead><tr><td>RAM</td>{heads}</tr></thead><tbody>{"".join(rows)}</tbody></table>')
