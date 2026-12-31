"""The market page against the real API, on synthetic offers. No model is needed."""
import pytest
from streamlit.testing.v1 import AppTest

import backend.analytics
from smartprice.checkpoint import ROOT
from tests.conftest import Api, button, text, widget
from tests.test_backend_analytics import offers


def go(page, name):
    page.switch_page(f"screens/{name}.py").run()
    assert not page.exception
    return page


@pytest.fixture
def serve(monkeypatch, tmp_path):
    running = []

    def start(df=None):
        if df is not None:
            monkeypatch.setattr(backend.analytics, "frozen_train", lambda folder: (df, None))
        api = Api(tmp_path / "none.json", train_dir=tmp_path / "train")
        running.append(api)
        monkeypatch.setenv("SMARTPRICE_API_URL", f"http://127.0.0.1:{api.port}")
        page = AppTest.from_file(str(ROOT / "frontend/app.py"), default_timeout=30).run()
        page.api = api
        return page
    yield start
    for api in running:
        api.stop()


@pytest.fixture
def market(serve):
    return go(serve(offers()), "market")


def choose(page, **values):
    for name, value in values.items():
        widget(page, name).set_value(value)
    page.run()
    assert not page.exception
    return page


def html(page):
    """Everything drawn as HTML, without the style sheet."""
    return " ".join(b.proto.body for b in page.get("html") if "<style>" not in b.proto.body).replace("<wbr>", "")


def test_opens_without_a_model_and_leads_with_the_median(market):
    shown = text(market)
    assert "Một nửa số tin bán có giá từ 10,00 triệu trở xuống" in shown
    assert "9 tin bán của 7 cấu hình thuộc 3 dòng máy, lấy từ 3 cửa hàng" in shown
    assert "Nửa số tin nằm giữa có giá từ 6,00 đến 14,00 triệu" in shown


def test_says_where_the_numbers_come_from(market):
    shown = text(market)
    assert "SmartPrice v1.2" in shown and "05/12/2026 đến 20/12/2026" in shown
    assert "không phải giá hiện tại" in shown


def test_filters_offer_what_the_data_has(market):
    assert widget(market, "q_brand").options == ["A", "B"]
    assert widget(market, "q_ram_gb").options == ["8GB", "12GB"]
    assert widget(market, "q_storage_gb").options == ["128GB", "256GB", "512GB"]


def test_retailers_are_shown_by_name(serve):
    df = offers()
    df.loc[df.retailer.eq("shop-1"), "retailer"] = "minhtuan"
    page = go(serve(df), "market")
    assert "Minh Tuấn Mobile" in widget(page, "q_retailer").options
    assert "minhtuan" not in text(page)


def test_filtering_changes_every_number(market):
    choose(market, q_brand=["A"])
    assert "Một nửa số tin bán có giá từ 6,00 triệu trở xuống" in text(market)
    assert "5 tin bán của 4 cấu hình" in text(market)
    assert widget(market, "q_brand").options == ["A", "B"]


def test_scale_stays_put_while_filtering(market):
    assert "0 đến 20 triệu đồng" in html(market)
    choose(market, q_brand=["A"])
    assert "0 đến 20 triệu đồng" in html(market)


def test_brand_with_most_offers_is_coloured_first(market):
    assert widget(market, "q_mark").value == "A"
    assert "A, 5 tin" in text(market) and "Các hãng khác, 4 tin" in text(market)
    assert "0 đến 4 triệu: 1 tin, trong đó A 1" in text(market)


def test_brand_too_small_to_colour(market):
    choose(market, q_mark="B")
    assert "B chỉ có 4 tin, quá ít để tô màu" in text(market)
    assert "sp-mark" not in html(market)


def test_coloured_brand_outside_the_filter(market):
    choose(market, q_mark="B", q_brand=["A"])
    assert "Không có tin B trong phần đang lọc" in text(market)


def test_no_colour(market):
    choose(market, q_mark=None)
    assert "sp-mark" not in html(market) and "Các hãng khác" not in text(market)


def test_few_offers_get_counts_but_no_price(market):
    choose(market, q_brand=["B"])
    shown = text(market)
    assert "Chỉ có 4 tin, quá ít để nói về giá" in shown
    assert "Dưới 5 tin nên không hiện giá: B (4)." in shown
    assert "sp-hist" not in html(market)


def test_nothing_matches(market):
    choose(market, q_brand=["A"], q_storage_gb=[512])
    assert "Không có tin nào khớp bộ lọc" in text(market)
    button(market, "Bỏ hết bộ lọc").click().run()
    assert widget(market, "q_brand").value == [] and "9 tin bán" in text(market)


def test_ram_filter_says_it_drops_offers_without_ram(market):
    note = "Tin không ghi RAM không nằm trong kết quả này"
    assert note not in text(market)
    assert note in text(choose(market, q_ram_gb=[8]))


def test_missing_release_years_are_said_up_front(market):
    assert "Năm ra mắt chỉ biết ở 7 trên 9 tin" in text(market)


def test_no_legend_or_caveat_for_a_chart_that_is_not_there(market):
    assert "Chấm là giá trung vị" in text(market)
    shown = text(choose(market, q_brand=["B"], q_storage_gb=[128]))
    assert "Chấm là giá trung vị" not in shown and "tham khảo" not in shown
    assert "Không tin nào ghi năm ra mắt" in shown


def test_page_uses_no_tag_that_streamlit_strips(market):
    assert "<svg" not in html(market)


def test_names_from_the_data_are_escaped(serve):
    df = offers()
    df.loc[df.brand.eq("A"), "brand"] = "<i>A</i>"
    assert "<i>A" not in html(go(serve(df), "market"))


def test_data_package_missing(serve):
    page = go(serve(), "market")
    assert "Chưa có dữ liệu thị trường" in text(page) and not page.multiselect
    assert button(page, "Kiểm tra lại")


def test_lost_connection_keeps_the_filters_and_shows_no_old_number(market):
    market.api.stop()
    choose(market, q_brand=["A"])
    assert "Không gọi được máy chủ" in text(market) and "tin bán của" not in text(market)
    assert widget(market, "q_brand").value == ["A"] and button(market, "Thử lại")


def test_menu_links_every_page(market):
    assert [link.proto.label for link in market.get("page_link")] == ["Định giá", "Thị trường", "Đánh giá mô hình"]


def test_pricing_without_a_model_points_to_the_other_pages(serve):
    assert "Trang Thị trường và Đánh giá mô hình vẫn xem được" in text(serve(offers()))
