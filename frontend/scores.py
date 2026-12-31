"""Model evaluation page: the published cross-validation on TRAIN. Works without a model.

Headlines are worked out from the scores, so they cannot outlive the numbers. The API sends null for a result
that is not published; the page then says it is missing. st.session_state.v_tab holds the open tab.
"""
from html import escape

import streamlit as st

from frontend.api import ApiFailure
from frontend.common import FAILURES as COMMON
from frontend.common import fetch, header, say, say_failure
from frontend.view import FAMILIES, block, decimal, duel, family, folds, million, score_table

TABS = ["So sánh và độ ổn định", "Giải thích và giới hạn"]
FAILURES = COMMON | {
    "no_data": ("Chưa có kết quả đánh giá",
                "Máy chủ đang chạy nhưng chưa đọc được các tệp kết quả, hoặc các tệp đó không khớp nhau.", "Kiểm tra lại"),
    "server": ("Chưa xem được kết quả đánh giá", "Máy chủ gặp lỗi khi đọc kết quả.", "Thử lại"),
}


def pair(report):
    """The candidate and the most accurate model of any other family."""
    a = next(m for m in report["models"] if m["model"] == report["candidate"])
    others = [m for m in report["models"] if m["model"] != report["baseline"] and family(m) != family(a)]
    return a, min(others, key=lambda m: m["mae_vnd_mean"])


def small_gap(a, b):
    """The gap in MAE is smaller than what either model moves by from fold to fold."""
    return abs(a["mae_vnd_mean"] - b["mae_vnd_mean"]) < min(a["mae_vnd_std"], b["mae_vnd_std"])


def headline(a, b):
    first, second = sorted((a, b), key=lambda m: m["mae_vnd_mean"])
    if not small_gap(a, b):
        return f"{FAMILIES[family(first)]} sai ít hơn {FAMILIES[family(second)]}"
    text = f"{FAMILIES[family(a)]} và {FAMILIES[family(b)]} có MAE gần nhau"
    if million(a["mae_vnd_std"]) != million(b["mae_vnd_std"]):
        text += f", {FAMILIES[family(min((a, b), key=lambda m: m['mae_vnd_std']))]} đều tay hơn"
    return text


def duel_rows(a, b):
    """Label, the two values as shown, and the better side: 0, 1, or None when it is not a contest."""
    def row(label, key, show, lower=True):
        shown = [show(m[key]) for m in (a, b)]
        return label, *shown, None if shown[0] == shown[1] else int((a[key] > b[key]) == lower)

    def money(vnd):
        return f"{million(vnd)} triệu"

    def percent(value):
        return f"{decimal(value, 1)}%"

    count = len(a["fold_mae_vnd"])
    wins = [sum(x < y for x, y in zip(m["fold_mae_vnd"], n["fold_mae_vnd"])) for m, n in ((a, b), (b, a))]
    mae = row("Sai số trung bình (MAE)", "mae_vnd_mean", money)
    return [
        (*mae[:3], None) if small_gap(a, b) else mae,
        row(f"Dao động giữa {count} fold", "mae_vnd_std", money),
        ("Số fold sai ít hơn bên kia", *(f"{n} trên {count}" for n in wins),
         None if wins[0] == wins[1] else int(wins[1] > wins[0])),
        row("RMSE", "rmse_vnd_mean", money),
        row("R²", "r2_mean", decimal, lower=False),
        row("Sai số phần trăm (MAPE)", "mape_pct_mean", percent),
        (*row("MAE trên dữ liệu đã học", "train_mae_vnd_mean", money)[:3], None),
    ]


def show_duel(a, b):
    tie = ""
    if small_gap(a, b):
        gap = million(abs(a["mae_vnd_mean"] - b["mae_vnd_mean"]))
        tie = f"MAE chênh {gap} triệu, nhỏ hơn mức dao động giữa các fold, chưa đủ để kết luận hai mô hình tương đương. "
    st.html(f'<p class="sp-mute">Ô tô vàng là bên tốt hơn. {tie}Dao động là độ lệch chuẩn của MAE giữa các fold. '
            "Xếp hạng theo MAE trung bình trên các fold validation.</p>" + duel(a, b, duel_rows(a, b)))


def show_folds(models, baseline, a, b):
    calm, wild = sorted((a, b), key=lambda m: m["mae_vnd_std"])
    title = "MAE của từng fold"
    ratio = wild["mae_vnd_std"] / calm["mae_vnd_std"] if calm["mae_vnd_std"] else 0
    if ratio >= 1.1:
        title = f"{escape(wild['model'])} dao động gấp {decimal(ratio, 1)} lần {escape(calm['model'])} giữa các fold"
    near, far = sorted((a, b), key=lambda m: m["mae_vnd_mean"] - m["train_mae_vnd_mean"])
    learnt = (f"{escape(far['model'])} sai {million(far['train_mae_vnd_mean'])} triệu trên máy đã học và "
              f"{million(far['mae_vnd_mean'])} triệu trên máy chưa thấy. Chênh lệch lớn có thể do quá khớp hoặc khác biệt giữa các nhóm máy. "
              f"Của {escape(near['model'])} là {million(near['train_mae_vnd_mean'])} và {million(near['mae_vnd_mean'])}.")
    hard = [str(k + 1) for k in range(len(a["fold_mae_vnd"])) if all(m["fold_mae_vnd"][k] > m["mae_vnd_mean"] for m in models)]
    where = f"Fold {' và '.join(hard)} khó với mọi cấu hình. " if hard else ""
    where += f"Mốc so sánh, luôn đoán giá trung vị, sai {million(baseline['mae_vnd_mean'])} triệu nên không vẽ ở đây."
    keys = "".join(f'<span class="sp-swatch sp-{name}">{FAMILIES[name]}</span>'
                   for name in FAMILIES if any(family(m) == name for m in models))
    st.html(f'<h2>{title}</h2><p class="sp-legend">{keys}<span class="sp-swatch sp-hollow">MAE trên dữ liệu đã học</span>'
            '<span class="sp-swatch sp-bar-key">MAE trung bình các fold</span><span>Triệu đồng.</span></p>'
            + folds(models, [a["model"], b["model"]])
            + f'<div class="sp-pairs"><p>{learnt}</p><p>{where}</p></div>')


def show_comparison(report):
    models = report["models"]
    baseline = next(m for m in models if m["model"] == report["baseline"])
    a, b = pair(report)
    say(headline(a, b), f"{len(models)} cấu hình, cùng {report['offers']} tin của {report['families']} dòng máy và cùng "
        f"{len(a['fold_mae_vnd'])} fold chia theo dòng máy. Sai số đo trên phần dữ liệu mô hình chưa thấy.", css="sp-wide sp-under-tabs")
    with st.container(key="sections"):
        show_duel(a, b)
        show_folds([m for m in models if m is not baseline], baseline, a, b)
        st.html(f"<h2>Đủ {len(models)} cấu hình</h2>"
                '<p class="sp-mute">MAE, dao động và RMSE tính bằng triệu đồng. Đuôi _fe là thêm đủ các đặc trưng dựng thêm, '
                "_selected là chỉ thêm những đặc trưng được chọn.</p>"
                + score_table(models, report["baseline"], [a["model"], b["model"]]))
        waiting = []
        if report["tuning"] is None:
            waiting.append(block("Trước và sau khi tinh chỉnh", "Chưa có kết quả tinh chỉnh. Khi có, hai bên sẽ được so trên "
                                 "đúng các fold đã khoá."))
        if report["test"] is None:
            waiting.append(block("Kết quả trên tập kiểm tra cuối", "Tập kiểm tra vẫn niêm phong. Kết quả chỉ có sau khi mô hình "
                                 "được chốt."))
        if waiting:
            st.html(f'<div class="sp-blocks sp-waiting">{"".join(waiting)}</div>')


def show_limits(report):
    say("Mô hình biết gì, và chưa biết gì", "Phần nào chưa có kết quả thì ghi rõ là chưa có.", css="sp-wide sp-under-tabs")
    done = [block("Không lộ đề", f"{report['families']} dòng máy được chia trọn vào từng fold. Một dòng máy không bao giờ vừa nằm "
                  "ở phần học vừa nằm ở phần kiểm.")]
    if report["test"] is None and report["interval_evaluation"] is None:
        done.append(block("Tập kiểm tra niêm phong", "Phần hiệu chỉnh và phần kiểm tra cuối chưa được dùng tới. Mọi con số trên "
                          "trang này đến từ tập huấn luyện."))
    done.append(block("Kiểm chứng được", "Mỗi lần chạy có mã riêng, gắn với dữ liệu và cách chia fold. Máy chủ tính lại bảng xếp "
                      "hạng từ kết quả từng fold trước khi gửi."))
    waiting = [block(title, line) for key, title, line in (
        ("error_analysis", "Sai nhiều ở loại máy nào", "Chưa công bố dự đoán của từng tin, nên chưa có sai số theo tầm giá và "
         "theo hãng."),
        ("global_importance", "Thông số nào ảnh hưởng nhất", "Chưa có bản giải thích cho toàn bộ dữ liệu. Phần này cần mô hình "
         "cuối đã chốt."),
        ("interval_evaluation", "Khoảng giá và độ phủ", "Chưa hiệu chỉnh, nên chưa có khoảng giá, độ phủ hay độ rộng để báo cáo."),
    ) if report[key] is None]
    limits = [
        block("Định giá máy cũ", "Dữ liệu là giá niêm yết ở cửa hàng, không ghi tình trạng máy hay bảo hành còn lại."),
        block("Theo dõi giá hằng ngày", "Giá chỉ được chụp trong một khoảng ngắn. Khuyến mãi sau đó không có ở đây."),
        block("Đoán giá máy quá lạ", "Máy có thông số ngoài vùng đã học vẫn ra giá, nhưng luôn kèm cảnh báo."),
    ]
    with st.container(key="sections"):
        for title, css, blocks in (("Những gì đã làm để kết quả đáng tin", "", done), ("Đang chờ kết quả", "sp-waiting", waiting),
                                   ("Đừng dùng công cụ này để", "", limits)):
            if blocks:
                st.html(f'<h2>{title}</h2><div class="sp-blocks {css}">{"".join(blocks)}</div>')


def show():
    header("Đánh giá mô hình")
    try:
        report = fetch("/analytics/models", FAILURES)
    except ApiFailure as failure:
        if action := say_failure(failure, FAILURES):
            st.button(action, type="primary", key="retry")
        return
    st.session_state.setdefault("v_tab", TABS[0])
    chosen = st.segmented_control("Phần", TABS, key="v_tab", required=True, label_visibility="collapsed")
    (show_comparison if chosen == TABS[0] else show_limits)(report)
    st.html(f'<p class="sp-source">Nguồn: kiểm tra chéo trên tập huấn luyện, mã lần chạy {escape(report["run_id"])}.</p>')
