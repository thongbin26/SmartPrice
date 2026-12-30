"""Market page: what the listed prices in TRAIN look like. Works without a model.

st.session_state holds the filter widgets under q_<filter name>, plus
  q_mark       the brand drawn in blue
  market_all   the unfiltered summary: filter choices and fixed scales. The package is frozen, so it is fetched once.
"""
from html import escape
from urllib.parse import urlencode

import streamlit as st

from frontend.api import ApiFailure
from frontend.common import FAILURES as COMMON
from frontend.common import api, day, header, say, say_failure
from frontend.view import columns, heat, memory, million, ranges, ruler

FILTERS = ["brand", "retailer", "ram_gb", "storage_gb"]
FAILURES = COMMON | {
    "no_data": ("Chưa có dữ liệu thị trường",
                "Máy chủ đang chạy nhưng chưa đọc được gói dữ liệu đã khoá. Kiểm tra thư mục dữ liệu của máy chủ.",
                "Kiểm tra lại"),
    "server": ("Chưa xem được số liệu", "Máy chủ gặp lỗi khi tổng hợp số liệu.", "Thử lại"),
}


def fetch(filters):
    query = urlencode({name: values for name, values in filters.items() if values}, doseq=True)
    try:
        return api("/analytics/market" + (f"?{query}" if query else ""))
    except ApiFailure as failure:
        raise failure if failure.kind in FAILURES else ApiFailure("server", request_id=failure.request_id) from None


def load(filters):
    """Everything, the filtered part, and the marked brand's share of that part (None when it has no offers there)."""
    state = st.session_state
    if "market_all" not in state:
        state.market_all = fetch({})
    everything = state.market_all
    if "q_mark" not in state:  # Brands come with the most offers first.
        state.q_mark = next((g["key"] for g in everything["by_brand"]), None)
    chosen = fetch(filters)
    present = any(g["key"] == state.q_mark for g in chosen["by_brand"])
    return everything, chosen, fetch(filters | {"brand": [state.q_mark]}) if present else None


def clear():
    for name in FILTERS:
        st.session_state[f"q_{name}"] = []


def show_filters(everything):
    names = {g["key"]: g["label"] for g in everything["by_retailer"]}
    brands = [g["key"] for g in everything["by_brand"]]
    sizes = {name: sorted({g[name] for g in everything["by_ram_storage"]} - {None}) for name in ("ram_gb", "storage_gb")}
    with st.container(key="filters"):
        a, b, c, d, e = st.columns(5)
        a.multiselect("Hãng", sorted(brands, key=str.casefold), key="q_brand", placeholder="Tất cả")
        b.multiselect("Nơi bán", sorted(names, key=lambda k: names[k].casefold()), key="q_retailer",
                      format_func=lambda k: names.get(k, k), placeholder="Tất cả")
        c.multiselect("RAM", sizes["ram_gb"], key="q_ram_gb", format_func=memory, placeholder="Tất cả")
        d.multiselect("Bộ nhớ trong", sizes["storage_gb"], key="q_storage_gb", format_func=memory, placeholder="Tất cả")
        e.selectbox("Tô màu hãng", brands, index=None, key="q_mark", placeholder="Không tô")


def show_headline(chosen, filters):
    counts, price = chosen["counts"], chosen["price"]
    if not counts["offers"]:
        say("Không có tin nào khớp bộ lọc", "Bỏ bớt điều kiện lọc để xem lại.")
        st.button("Bỏ hết bộ lọc", on_click=clear, type="primary")
        return
    lines = [f"{counts['offers']} tin bán của {counts['variants']} cấu hình thuộc {counts['families']} dòng máy, "
             f"lấy từ {counts['retailers']} cửa hàng. Một máy bán ở nhiều nơi được tính nhiều tin."]
    if price:
        headline = f"Một nửa số tin bán có giá từ {million(price['median_vnd'])} triệu trở xuống"
        lines.append(f"Nửa số tin nằm giữa có giá từ {million(price['q1_vnd'])} đến {million(price['q3_vnd'])} triệu.")
    else:
        headline = f"Chỉ có {counts['offers']} tin, quá ít để nói về giá"
    if filters["ram_gb"]:
        lines.append("Tin không ghi RAM không nằm trong kết quả này.")
    say(headline, *lines, css="sp-wide")


def show_columns(everything, chosen, mark, share):
    top = everything["histogram"]["bins"][-1]["to_vnd"] / 1e6
    marked, legend = None, []
    if mark and share is None:
        legend.append(f"Không có tin {escape(mark)} trong phần đang lọc.")
    elif mark and share["histogram"] is None:
        legend.append(f"{escape(mark)} chỉ có {share['counts']['offers']} tin, quá ít để tô màu.")
    elif mark:
        marked, own = share["histogram"]["bins"], share["counts"]["offers"]
        legend.append(f'<span class="sp-key sp-key-mark">{escape(mark)}, {own} tin</span>')
        if rest := chosen["counts"]["offers"] - own:
            legend.append(f'<span class="sp-key">Các hãng khác, {rest} tin</span>')
    legend.append(f"Mỗi cột rộng {chosen['histogram']['bin_width_vnd'] / 1e6:g} triệu.")
    st.html(f'<p class="sp-legend">{" ".join(f"<span>{part}</span>" for part in legend)}</p>'
            + columns(chosen["histogram"]["bins"], top, marked or (), mark if marked else None)
            + ruler(top=int(top), full=True))


def show_groups(everything, chosen):
    def by_median(groups):
        return sorted(groups, key=lambda g: -(g["median_vnd"] or 0))

    brands, years = by_median(chosen["by_brand"]), chosen["by_release_year"]
    priced = [g for g in brands if g["median_vnd"] is not None]
    legend = '<p class="sp-mute">Chấm là giá trung vị, thanh nhạt là nửa số tin nằm giữa. Triệu đồng.</p>' if priced else ""
    left, right = st.columns(2, gap="large")
    with left:
        title = f"{escape(priced[0]['label'])} có giá trung vị cao nhất" if len(priced) > 1 else "Giá theo hãng"
        st.html(f"<h2>{title}</h2>{legend}{ranges(brands, 'Hãng')}")
    with right:
        deepest = max((g["median_vnd"] or 0 for g in everything["by_ram_storage"]), default=0) or 1
        st.html("<h2>Giá theo RAM và bộ nhớ trong</h2>"
                '<p class="sp-mute">Giá trung vị, triệu đồng. Ô dưới 5 tin chỉ ghi số tin, ô trống là không có tin.</p>'
                + heat(chosen["by_ram_storage"], deepest))
    left, right = st.columns(2, gap="large")
    with left:
        st.html("<h2>Giá theo nơi bán</h2>"
                '<p class="sp-mute">Mỗi nơi bày loại máy khác nhau, nên đừng đọc thành nơi nào bán đắt hơn. '
                "Số tin là phần nhóm thu thập được, không phải thị phần.</p>"
                + ranges(by_median(chosen["by_retailer"]), "Nơi bán"))
    with right:
        total, missing = chosen["counts"]["offers"], years["missing_offers"]
        title, note = "Giá theo năm ra mắt", ""
        if missing == total:
            title = "Không tin nào ghi năm ra mắt"
        elif missing:
            title = f"Năm ra mắt chỉ biết ở {total - missing} trên {total} tin"
            note = f'<p class="sp-mute">{missing} tin không ghi năm, nên phần này chỉ để tham khảo.</p>'
        st.html(f"<h2>{title}</h2>{note}"
                + ranges([g | {"label": g["release_year"]} for g in years["items"]], "Năm"))


def show():
    state = st.session_state
    filters = {name: state.get(f"q_{name}") or [] for name in FILTERS}
    try:
        everything, chosen, share = load(filters)
        failure = None
    except ApiFailure as found:
        everything, failure = state.get("market_all"), found
    source = everything and everything["source"]
    header("Thị trường", source and (source["date_from"], source["date_to"]))
    if failure:
        if action := say_failure(failure, FAILURES):
            st.button(action, type="primary", key="retry")
        if everything:
            show_filters(everything)
        return
    show_headline(chosen, filters)
    show_filters(everything)
    if chosen["histogram"]:
        show_columns(everything, chosen, state.q_mark, share)
    if chosen["counts"]["offers"]:
        with st.container(key="groups"):
            show_groups(everything, chosen)
    st.html(f'<p class="sp-source">Nguồn: tập huấn luyện của bộ dữ liệu SmartPrice {source["dataset_version"]}, chụp từ '
            f'{day(source["date_from"])} đến {day(source["date_to"])}. Đây là giá niêm yết lúc chụp, không phải giá hiện tại.</p>')
