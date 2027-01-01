"""Pricing page: describe a phone, get the model's price and how it got there.

st.session_state holds the form widgets under their field names, plus
  meta     the last /metadata reply
  pending  the payload waiting for an answer
  outcome  the last answer: {"payload", "result"} or {"payload", "failure"}
"""
from html import escape

import streamlit as st

from frontend.api import ApiFailure
from frontend.common import FAILURES as COMMON
from frontend.common import api, day, header, say, say_failure
from frontend.view import contributions, facts, memory, million, ruler, warning_lines

LABELS = {
    "brand": "Hãng", "retailer": "Nơi bán", "ram_gb": "RAM", "storage_gb": "Bộ nhớ trong",
    "screen_size": "Kích thước", "screen_type": "Loại tấm nền", "refresh_rate": "Tần số quét",
    "resolution_width": "Độ phân giải ngang", "resolution_height": "Độ phân giải dọc",
    "rear_camera_mp": "Camera sau", "front_camera_mp": "Camera trước", "has_ois": "Chống rung OIS",
    "battery_mah": "Dung lượng pin", "charging_watt": "Công suất sạc", "chipset": "Chipset", "os": "Hệ điều hành",
    "release_year": "Năm ra mắt", "has_5g": "Hỗ trợ 5G", "is_foldable": "Màn hình gập",
    "collected_at": "Ngày tham chiếu",
}
MAIN = ["brand", "retailer", "ram_gb", "storage_gb"]
SECTIONS = [
    ("Màn hình", 2, ["screen_size", "screen_type", "resolution_width", "resolution_height", "refresh_rate"]),
    ("Camera", 3, ["rear_camera_mp", "front_camera_mp", "has_ois"]),
    ("Pin và hệ thống", 2, ["battery_mah", "charging_watt", "chipset", "os"]),
    ("Khác", 3, ["release_year", "has_5g", "is_foldable"]),
]
FIELDS = MAIN + [name for _, _, names in SECTIONS for name in names]
DECIMALS = {"screen_size", "rear_camera_mp", "front_camera_mp", "charging_watt"}
YES_NO = {1: "Có", 0: "Không"}
FAILURES = COMMON | {
    "not_ready": ("Chưa có mô hình để định giá",
                  "Máy chủ đang chạy nhưng chưa có mô hình nào qua đủ các bước kiểm tra. "
                  "Trang Thị trường và Đánh giá mô hình vẫn xem được.", "Kiểm tra lại"),
    "server": ("Chưa định giá được", "Máy chủ gặp lỗi khi tính giá cho máy này.", "Thử lại"),
    "no_price": ("Không đưa ra giá cho máy này",
                 "Mô hình tính ra giá bằng 0 hoặc âm, nên kết quả bị loại. Thử bổ sung thông số còn thiếu.", None),
}


def payload_from_form(meta):
    values = {name: st.session_state.get(name) for name in FIELDS}
    return {name: value for name, value in values.items() if value not in (None, "")} \
        | {"collected_at": meta["data"]["date_to"]}


def ask():
    st.session_state.pending = payload_from_form(st.session_state.meta)


def clear():
    for name in FIELDS:
        st.session_state[name] = None
    st.session_state.outcome = None


def check_again():
    st.session_state.meta_stale, st.session_state.outcome = True, None


def plain(value):
    return f"{value:g}".replace(".", ",")


def summary(payload, meta):
    """'HONOR, 8GB RAM, 256GB, Snapdragon 7 Gen 4'"""
    brands = {o["value"]: o["label"] for o in meta["fields"]["brand"]["options"]}
    parts = [brands.get(payload["brand"], payload["brand"]),
             f"{plain(payload['ram_gb'])}GB RAM" if "ram_gb" in payload else None,
             memory(payload["storage_gb"]), payload.get("chipset")]
    return ", ".join(part for part in parts if part)


def needed(meta):
    """What the form asks for, in words, from the rules the API states."""
    required = [name for name in FIELDS if meta["fields"][name]["required"]]
    names = ", ".join(LABELS[name].lower() for name in required)
    more = meta["min_business_features"] - len(required)
    return f"Cần {names} và ít nhất {more} thông số nữa. Ô nào không biết thì để trống."


def show_failure(failure):
    if failure.kind == "invalid":
        lines = [escape(f"{LABELS[f['field']]}: {f['message']}" if f["field"] in LABELS else f["message"])
                 for f in failure.fields]
        say("Chưa định giá được", *lines, "Các ô khác vẫn giữ nguyên.")
    else:
        action = say_failure(failure, FAILURES)
        if action:
            retry = ask if action == "Thử lại" and st.session_state.get("meta") else check_again
            st.button(action, type="primary", on_click=retry, key="retry")
    st.html(ruler())


def show_price(outcome, current, meta):
    result, asked = outcome["result"], outcome["payload"]
    price, changed = result["prediction_vnd"], [n for n in FIELDS if asked.get(n) != current.get(n)]
    notes = []
    if changed:
        names = ", ".join(LABELS[name] for name in changed)
        notes.append(f"<strong>Giá này tính trước khi bạn đổi {names}.</strong> Bấm Định giá để tính lại.")
    else:
        if result["stage"] != "final":
            notes.append("<strong>Mô hình ứng viên, chưa phải bản chốt</strong>")
        warnings = warning_lines(result["warnings"], LABELS)
        warnings.extend(escape(w["message"]) for w in result["warnings"]
                        if w.get("code") in {"minimal_input", "above_train_max"})
        if warnings:
            notes += [f'<span class="sp-warn">{line}</span>' for line in warnings]
            notes.append("Vì vậy giá này chỉ để tham khảo.")
        if result["prediction_interval"] is None:
            notes.append("Khoảng giá sẽ hiện sau khi mô hình được hiệu chỉnh.")
    st.html(f'<div class="sp-result{" sp-old" if changed else ""}" role="status"><div><h1>{escape(summary(asked, meta))}</h1>'
            f'<p class="sp-price">{million(price)} <span>triệu đồng</span></p></div>'
            f'<div class="sp-notes">{"".join(f"<p>{note}</p>" for note in notes)}</div></div>')
    explained = result["explanation"] and not changed
    st.html(ruler(price, result["explanation"]["base_value"] if explained else None, old=bool(changed)))
    return not changed


def show_reasons(outcome, meta):
    result, asked = outcome["result"], outcome["payload"]
    st.html(f"<h2>Vì sao ra {million(result['prediction_vnd'])} triệu</h2>")
    if result["explanation"]:
        base = million(result["explanation"]["base_value"])
        reference = ("giá tại giá trị trung bình của các đặc trưng đã biến đổi"
                     if result["explanation"].get("method") == "log_ridge_group_shap"
                     else "mức tham chiếu của mô hình")
        st.html(f"<p>Mô hình bắt đầu từ {base} triệu, {reference}, "
                "rồi cộng trừ theo từng nhóm thông số. Đơn vị: triệu đồng.</p>"
                + contributions(result["explanation"], {g["key"]: g["label"] for g in meta["explanation_groups"]})
                + '<p class="sp-mute">Các con số cho biết mô hình tính thế nào, không có nghĩa là nâng một thông số '
                  "thì máy tự đắt thêm từng ấy. Thông số bỏ trống cũng ảnh hưởng tới giá.</p>")
    else:
        st.html("<p>Chưa giải thích được mức giá này.</p>")
    outside = [LABELS[w["field"]] for w in result["warnings"] if w["field"] in LABELS]
    if any(w.get("code") == "above_train_max" for w in result["warnings"]):
        outside.append("Giá vượt mức cao nhất đã học")
    stage = "Bản chốt" if result["stage"] == "final" else "Ứng viên, chưa chốt"
    st.html(facts([
        ("Mô hình", f"{meta['model']['estimator']}, bản {result['model_version']}"), ("Tình trạng", stage),
        ("Thông số đã nhập", f"{len(asked) - 1} trên {len(FIELDS)}"),
        ("Khác với dữ liệu đã học", ", ".join(outside) or "Không có"),
        ("Dữ liệu tới ngày", day(result["data_as_of"]))]))


def field(name, meta, disabled, message=None):
    spec = meta["fields"][name]
    hints = [spec.get("unit"), "bắt buộc" if spec["required"] else None]
    hint = ", ".join(h for h in hints if h)
    label = f"{LABELS[name]} ({hint})" if hint else LABELS[name]
    if spec["type"] == "category":
        names = {o["value"]: o["label"] for o in spec["options"]}
        free = name == "chipset"  # TRAIN spells chipsets in too many ways to list them all.
        st.selectbox(label, list(names), index=None, key=name, format_func=lambda v: names.get(v, v), disabled=disabled,
                     accept_new_options=free, placeholder="Chọn hoặc gõ tên chip" if free else "Chọn")
    elif spec["type"] == "binary":
        st.selectbox(label, list(YES_NO), index=None, key=name, format_func=YES_NO.get, disabled=disabled,
                     placeholder="Không rõ")
    else:
        step = {"screen_size": 0.1}.get(name, 1.0) if name in DECIMALS else 1
        st.number_input(label, value=None, step=step, format="%g" if name in DECIMALS else "%d", key=name,
                        disabled=disabled, placeholder=f"{plain(spec['train_min'])} đến {plain(spec['train_max'])}")
    if message:
        st.html(f'<p class="sp-bad">{escape(message)}</p>')


def form(meta, busy, failure):
    wrong = {f["field"]: f["message"] for f in failure.fields} if failure else {}
    with st.container(horizontal=True, vertical_alignment="center", key="actions"):
        st.html("<h2>Thông số máy</h2>")
        st.button("Xoá hết", on_click=clear, disabled=busy)
        st.button("Định giá", on_click=ask, type="primary", disabled=busy or not meta["model"]["ready"])
    for title, width, names in [("Cấu hình chính", 2, MAIN), *SECTIONS]:
        st.html(f"<h3>{title}</h3>")
        for start in range(0, len(names), width):
            for column, name in zip(st.columns(width), names[start:start + width]):
                with column:
                    field(name, meta, busy, wrong.get(name))
        if names is MAIN:
            st.html(f'<p class="sp-mute">{needed(meta)}</p>')


def load_meta():
    """Keep the last good form description, so a lost server does not wipe what was typed."""
    state = st.session_state
    meta = state.get("meta")
    if meta and meta["model"]["ready"] and not state.pop("meta_stale", False):
        return meta, None
    try:
        state.meta = api("/metadata")
    except ApiFailure as failure:
        return meta, failure
    return state.meta, None if state.meta["model"]["ready"] else ApiFailure("not_ready")


def show():
    state = st.session_state
    meta, blocked = load_meta()
    header("Định giá", meta and (meta["data"]["date_from"], meta["data"]["date_to"]))
    pending = state.get("pending")  # Kept until answered: Streamlit may stop this run halfway and start another.
    outcome = state.get("outcome")
    current = payload_from_form(meta) if meta else None
    if outcome and "failure" in outcome and outcome["payload"] != current:
        outcome = state.outcome = None
    failure = outcome.get("failure") if outcome else None
    explain = False
    with st.container(key="answer"):
        if pending:
            say("Đang tính giá", "Đã gửi thông số tới máy chủ. Các ô nhập tạm khoá cho tới khi có kết quả.", css="sp-quiet")
            st.html(ruler())
        elif failure or blocked:
            show_failure(failure or blocked)
        elif outcome:
            explain = show_price(outcome, current, meta)
        else:
            say("Máy này giá bao nhiêu?", "Nhập thông số bên dưới rồi bấm Định giá.")
            st.html(ruler())
    if not meta:
        return
    left, right = st.columns(2, gap="large")
    with left, st.container(key="specs"):
        form(meta, bool(pending), failure)
    if explain:
        with right, st.container(key="reasons"):
            show_reasons(outcome, meta)
    if pending:
        try:
            answer = {"result": api("/predict", pending)}
        except ApiFailure as found:
            answer = {"failure": found}
        state.outcome = {"payload": pending} | answer
        state.pending = None
        st.rerun()
