"""The model evaluation page against the real API and the published TRAIN scores."""
import copy
import re

import pytest

import backend.main
from backend.analytics import load_scores
from smartprice.checkpoint import ROOT
from tests.conftest import button, text
from tests.test_frontend_market import go, html, serve  # noqa: F401  (serve is a fixture)

PUBLISHED = load_scores(ROOT / "results/metrics")


@pytest.fixture
def scores(serve, monkeypatch):  # noqa: F811
    """Opens the page. `edit` changes a copy of the published scores before the server starts."""
    def start(edit=None):
        if edit:
            body = copy.deepcopy(PUBLISHED)
            edit(body, {m["model"]: m for m in body["models"]})
            monkeypatch.setattr(backend.main, "load_scores", lambda folder: body)
        return go(serve(), "scores")
    return start


def tab(page, label):
    return page.segmented_control(key="v_tab").set_value(label).run()


def won(page):
    return [re.sub(r"<[^>]+>", "", cell) for cell in re.findall(r'<td class="sp-win">(.*?)</td>', html(page))]


def test_leads_with_what_the_comparison_shows(scores):
    shown = text(scores())
    assert "Ridge và XGBoost có MAE gần nhau, Ridge đều tay hơn" in shown
    assert "9 cấu hình, cùng 650 tin của 139 dòng máy và cùng 5 fold" in shown


def test_marks_the_better_side_but_not_a_tie_or_the_training_error(scores):
    page = scores()
    assert won(page) == ["0,78 triệu", "3 trên 5", "5,20 triệu", "0,84", "26,0%"]
    assert "MAE chênh 0,01 triệu, nhỏ hơn mức dao động giữa các fold, chưa đủ để kết luận hai mô hình tương đương" in text(page)


def test_a_clear_winner_is_called_one(scores):
    def edit(body, models):
        body["models"] = [models["ridge_selected"], models["xgboost_fe"], models["dummy_median"]]
        models["xgboost_fe"]["mae_vnd_mean"] = 6_000_000
    page = scores(edit)
    assert "Ridge sai ít hơn XGBoost" in text(page) and "ngang nhau" not in text(page)
    assert won(page)[0] == "3,97 triệu" and "coi như hoà" not in text(page)


def test_rival_comes_from_another_family(scores):
    def edit(body, models):
        body["models"] = [models[k] for k in ("ridge_selected", "ridge", "random_forest", "dummy_median")]
    shown = text(scores(edit))
    assert "Ridge và Random Forest có MAE gần nhau" in shown and "4 cấu hình" in shown


def test_fold_chart_says_what_it_shows(scores):
    shown = text(scores())
    assert "xgboost_fe dao động gấp 2,2 lần ridge_selected giữa các fold" in shown
    assert "Fold 1 và 2 khó với mọi cấu hình" in shown
    assert "luôn đoán giá trung vị, sai 11,03 triệu" in shown
    assert "xgboost_fe sai 0,85 triệu trên máy đã học và 3,98 triệu trên máy chưa thấy" in shown


def test_no_claim_when_folds_do_not_support_it(scores):
    def edit(body, models):
        models["xgboost_fe"]["mae_vnd_std"] = 800_000
        models["ridge"]["fold_mae_vnd"].reverse()
    shown = text(scores(edit))
    assert "MAE của từng fold" in shown and "dao động gấp" not in shown
    assert "khó với mọi cấu hình" not in shown


def test_table_has_every_model_and_names_the_baseline(scores):
    page = scores()
    table = html(page).split("Đủ 9 cấu hình")[1]
    assert all(m["model"] in table for m in PUBLISHED["models"])
    assert "dummy_median 11,03 3,77 15,50 −0,25 74,7% mốc so sánh" in text(page)
    assert "random_forest 4,26 2,03 6,49 0,78 25,7% 61,4%" in text(page)


def test_results_that_do_not_exist_yet_are_said_to_be_missing(scores):
    page = scores()
    assert "Chưa có kết quả tinh chỉnh" in text(page) and "Tập kiểm tra vẫn niêm phong" in text(page)
    shown = text(tab(page, "Giải thích và giới hạn"))
    for name in ("Sai nhiều ở loại máy nào", "Thông số nào ảnh hưởng nhất", "Khoảng giá và độ phủ"):
        assert name in shown
    assert "chưa được dùng tới" in shown and "Định giá máy cũ" in shown


def test_no_result_is_called_missing_once_it_is_published(scores):
    def edit(body, models):
        body |= dict.fromkeys(("tuning", "error_analysis", "global_importance", "interval_evaluation", "test"), {})
    page = scores(edit)
    assert "Chưa có kết quả tinh chỉnh" not in text(page) and "niêm phong" not in text(page)
    shown = text(tab(page, "Giải thích và giới hạn"))
    assert "Đang chờ kết quả" not in shown and "chưa được dùng tới" not in shown


def test_says_which_run_the_numbers_come_from(scores):
    assert "v1.2-cv-84ff2c65eac21fa6" in text(scores())


def test_names_are_escaped_and_no_tag_is_stripped(scores):
    def edit(body, models):
        models["xgboost_fe"]["model"] = "xgboost_<b>x</b>"
    shown = html(scores(edit))
    assert "<b>x</b>" not in shown and "&lt;b&gt;x" in shown and "<svg" not in shown


def test_score_files_missing(scores, monkeypatch):
    monkeypatch.setattr(backend.main, "load_scores", lambda folder: None)
    page = scores()
    assert "Chưa có kết quả đánh giá" in text(page) and not page.segmented_control
    assert button(page, "Kiểm tra lại")


def test_lost_connection_shows_no_old_number(scores):
    page = scores()
    page.api.stop()
    page.run()
    assert "Không gọi được máy chủ" in text(page) and "3,97" not in text(page)
    assert button(page, "Thử lại")


def test_zero_spread_does_not_divide_by_zero(scores):
    page = scores(lambda body, rows: rows[body["candidate"]].update(mae_vnd_std=0))
    assert not page.exception
    assert "MAE của từng fold" in text(page)
