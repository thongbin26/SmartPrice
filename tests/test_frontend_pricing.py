"""The pricing page against the real API, serving a model fitted on generated offers."""
import re

import pytest
from streamlit.testing.v1 import AppTest

from backend.release import ModelState, model_frame
from backend.schemas import PredictRequest
from smartprice.checkpoint import ROOT
from smartprice.config import FEATURES
from tests.conftest import Api, SmokeOnly, button, text, widget

MAIN = {"brand": "OTHER BRAND", "retailer": "SYNTHETIC-1", "storage_gb": 256, "ram_gb": 8, "battery_mah": 6000}


@pytest.fixture
def open_page(publish, monkeypatch):
    running = []

    def start(**release):
        api = Api(*publish(**release))
        running.append(api)
        monkeypatch.setenv("SMARTPRICE_API_URL", f"http://127.0.0.1:{api.port}")
        page = AppTest.from_file(str(ROOT / "frontend/app.py"), default_timeout=30).run()
        assert not page.exception
        page.api = api
        return page
    yield start
    for api in running:
        api.stop()


def fill(page, **values):
    for name, value in values.items():
        widget(page, name).set_value(value)
    return page.run()


def price(page):
    button(page, "Định giá").click().run()
    assert not page.exception
    return page


def test_starts_with_a_question_and_no_number(open_page):
    page = open_page()
    assert "Máy này giá bao nhiêu?" in text(page)
    assert "triệu đồng" not in text(page)
    assert "Cần hãng, nơi bán, bộ nhớ trong và ít nhất 2 thông số nữa" in text(page)


def test_form_has_every_feature_with_options_from_the_api(open_page):
    page = open_page()
    assert {w.key for kind in (page.selectbox, page.number_input) for w in kind} == set(FEATURES)
    assert widget(page, "retailer").options == ["Synthetic-1", "Synthetic-2"]
    assert widget(page, "brand").value is None and widget(page, "ram_gb").value is None


def test_page_uses_no_tag_that_streamlit_strips(open_page):
    """st.html drops <svg> in the browser without a warning; AppTest still shows it."""
    page = price(fill(open_page(), **MAIN))
    assert not [b.proto.body[:80] for b in page.get("html") if "<svg" in b.proto.body]


def test_shows_the_price_the_api_returned(open_page, fitted):
    page = price(fill(open_page(), **MAIN))
    expected = fitted.predict(model_frame(PredictRequest(**MAIN, collected_at="2026-12-03")))[0]
    shown = f"{expected / 1e6:.2f}".replace(".", ",")
    assert f"{shown} triệu đồng" in text(page)
    assert f"Vì sao ra {shown} triệu" in text(page)
    assert "Other Brand, 8GB RAM, 256GB" in text(page)


def test_says_the_model_is_a_candidate_and_has_no_interval(open_page):
    shown = text(price(fill(open_page(), **MAIN)))
    assert "Mô hình ứng viên, chưa phải bản chốt" in shown
    assert "Khoảng giá sẽ hiện sau khi mô hình được hiệu chỉnh" in shown
    assert "5 trên 19" in shown and "03/12/2026" in shown


def test_final_model_is_not_called_a_candidate(open_page):
    assert "ứng viên" not in text(price(fill(open_page(stage="final"), **MAIN)))


def test_changing_a_spec_marks_the_old_price(open_page):
    page = price(fill(open_page(), **MAIN))
    before = re.search(r"([\d,]+) triệu đồng", text(page)).group(1)
    fill(page, ram_gb=12)
    assert f"{before} triệu đồng" in text(page)
    assert "Giá này tính trước khi bạn đổi RAM" in text(page)
    assert "Vì sao ra" not in text(page)
    fill(page, ram_gb=8)
    assert "Giá này tính trước khi" not in text(page)


def test_value_outside_train_gets_a_price_and_a_warning(open_page):
    shown = text(price(fill(open_page(), **MAIN | {"storage_gb": 2048})))
    assert "triệu đồng" in shown
    assert "Bộ nhớ trong: 2048 GB nằm ngoài miền đã học, từ 128 đến 512 GB." in shown
    assert "chỉ để tham khảo" in shown


def test_wrong_value_is_explained_and_the_form_is_kept(open_page):
    page = price(fill(open_page(), **MAIN | {"ram_gb": 0}))
    assert "Chưa định giá được" in text(page) and "RAM: Phải lớn hơn 0." in text(page)
    assert widget(page, "battery_mah").value == 6000
    assert "Chưa định giá được" not in text(fill(page, ram_gb=8))


def test_too_few_specs(open_page):
    page = price(fill(open_page(), brand="OTHER BRAND", retailer="SYNTHETIC-1", storage_gb=256))
    assert "Cần ít nhất 5 thông số có giá trị." in text(page)


def test_missing_required_fields_are_all_named(open_page):
    shown = text(price(open_page()))
    for label in ("Hãng", "Nơi bán", "Bộ nhớ trong"):
        assert f"{label}: Bắt buộc nhập." in shown


def test_impossible_price_is_not_shown(open_page):
    shown = text(price(fill(open_page(model=SmokeOnly(-2_000_000.0)), **MAIN)))
    assert "Không đưa ra giá cho máy này" in shown and "triệu đồng" not in shown


def test_price_without_explanation(open_page):
    shown = text(price(fill(open_page(feature_means=None), **MAIN)))
    assert "triệu đồng" in shown and "Chưa giải thích được mức giá này" in shown


def test_no_release_means_no_form_and_no_price(open_page):
    page = open_page(stage="invalid")
    assert "Chưa có mô hình để định giá" in text(page)
    assert len(page.selectbox) == len(page.number_input) == 0
    assert button(page, "Kiểm tra lại")


def test_model_that_failed_its_checks_cannot_be_asked(open_page):
    page = open_page(artifact__sha256="0" * 64)
    assert "Chưa có mô hình để định giá" in text(page)
    assert button(page, "Định giá").disabled


def test_lost_connection_keeps_the_form(open_page):
    page = fill(open_page(), **MAIN)
    page.api.stop()
    price(page)
    assert "Không gọi được máy chủ" in text(page)
    assert widget(page, "ram_gb").value == 8


def test_model_withdrawn_while_the_page_is_open(open_page):
    page = price(fill(open_page(), **MAIN))
    page.api.server.config.app.state.model = ModelState("smoke_test_failed")
    price(fill(page, ram_gb=12))
    assert "Chưa có mô hình để định giá" in text(page) and "triệu đồng" not in text(page)
    assert widget(page, "ram_gb").value == 12


def test_server_down_from_the_start(monkeypatch):
    monkeypatch.setenv("SMARTPRICE_API_URL", "http://127.0.0.1:1")
    page = AppTest.from_file(str(ROOT / "frontend/app.py"), default_timeout=30).run()
    assert not page.exception
    assert "Không gọi được máy chủ" in text(page) and button(page, "Thử lại")


def test_clear_empties_the_form_and_the_result(open_page):
    page = price(fill(open_page(), **MAIN))
    button(page, "Xoá hết").click().run()
    assert widget(page, "brand").value is None and widget(page, "ram_gb").value is None
    assert "Máy này giá bao nhiêu?" in text(page)


def test_a_rerun_never_overwrites_a_field_the_user_may_be_typing_in(open_page):
    """set_value makes the browser replace what is in the box with the server's older value."""
    page = fill(open_page(), ram_gb=8)
    page = fill(page, storage_gb=256)
    assert [w.key for w in page.number_input if w.proto.set_value] == []


def test_log_ridge_explains_reference_and_displays_both_warnings(open_page):
    from backend.make_release import build_groups
    from experiments.deployment_review import models
    from tests.conftest import feature_means, train_rows

    X, y = train_rows()
    model = models()["ridge_selected_log"].fit(X, y)
    inner = model.regressor_
    page = open_page(model=model, estimator="ridge_selected_log", training__max_price_vnd=1,
                     feature_means=feature_means(inner),
                     explanation_groups=build_groups(inner[-2].get_feature_names_out()))
    shown = text(price(fill(page, **MAIN)))
    assert "Bạn mới nhập số thông số tối thiểu" in shown
    assert "Giá dự đoán vượt mức cao nhất" in shown
    assert "Giá vượt mức cao nhất đã học" in shown
    assert "trung bình của các đặc trưng đã biến đổi" in shown
