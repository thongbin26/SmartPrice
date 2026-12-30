"""HTML for the parts Streamlit has no widget for. Everything that came from outside is escaped here."""
from html import escape

LEAST_SCALE = 70  # Triệu đồng.
SHOWN_GROUPS = 8


def million(vnd, sign=False):
    text = f"{abs(vnd) / 1e6:.2f}".replace(".", ",")
    if text == "0,00":
        return text
    return ("−" if vnd < 0 else "+" if sign else "") + text


def scale_max(vnd):
    """End of the ruler in triệu: a round ten, with some bare scale left after the price."""
    return max(LEAST_SCALE, -int(-((vnd or 0) / 1e6 + 5) // 10) * 10)


def ruler(price=None, base=None, old=False):
    """A tape measure pulled out from zero to the price.

    Plain HTML, because st.html removes <svg>. Positions are percentages, so text never shrinks.
    """
    top = scale_max(max(price or 0, base or 0))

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
        on = " sp-on" if price is not None and v <= price / 1e6 else ""
        number = f"{v} triệu" if v == top - 10 else v if v % 10 == 0 and v < top else ""
        parts.append(f'<i class="{size}{on}" style="left:{at(v * 1e6)}">{number}</i>')
    label = f"Thước giá từ 0 đến {top} triệu đồng"
    if price is not None:
        parts.append(f'<span class="sp-hook" style="left:{at(price)}"></span>')
        if not old:
            label += f", giá ước tính {million(price)} triệu"
            parts.append(caption(price, "sp-price-label", "Giá ước tính"))
    if base is not None:
        parts.append(caption(base, "sp-base-label", "Mức xuất phát"))
    css = "sp-ruler" + (" sp-pulled" if price is not None else "") + (" sp-old" if old else "")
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
