"""What only a real browser shows: page changes, style rules and layout. Skipped where Chrome is missing."""
import os
import socket
import subprocess
import sys
import time

import pytest
import requests
from playwright.sync_api import Error, expect, sync_playwright

import backend.analytics
import backend.main
from smartprice.checkpoint import ROOT
from tests.conftest import Api
from tests.test_backend_analytics import offers


@pytest.fixture(scope="module")
def chrome():
    with sync_playwright() as driver:
        try:
            browser = driver.chromium.launch(channel="chrome")
        except Error:
            pytest.skip("Chrome is not installed")
        yield browser
        browser.close()


@pytest.fixture
def site(chrome, publish, monkeypatch, tmp_path):
    monkeypatch.setattr(backend.analytics, "frozen_train", lambda folder: (offers(), None))
    api = Api(*publish(), train_dir=tmp_path)
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    app = subprocess.Popen(
        [sys.executable, "-m", "streamlit", "run", "frontend/app.py", "--server.port", str(port),
         "--server.address", "127.0.0.1", "--server.headless", "true"],
        cwd=ROOT, env=os.environ | {"SMARTPRICE_API_URL": f"http://127.0.0.1:{api.port}"},
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(120):
            try:
                requests.get(url + "/_stcore/health", timeout=1)
                break
            except requests.RequestException:
                time.sleep(0.5)
        yield url
    finally:
        app.kill()
        app.wait()
        api.stop()


@pytest.fixture
def page(chrome, site):
    tab = chrome.new_page(viewport={"width": 1440, "height": 1000})
    tab.goto(site)
    tab.locator(".st-key-ram_gb input").wait_for(timeout=60_000)
    yield tab
    tab.close()


def number(page, name, value):
    page.locator(f".st-key-{name} input").fill(str(value))
    page.locator(f".st-key-{name} input").press("Tab")


def pick(page, name, value):
    page.locator(f".st-key-{name} input").fill(value)
    page.get_by_role("option", name=value).first.click()


def ask(page):
    page.get_by_role("button", name="Định giá", exact=True).click()


def go(page, label):
    page.get_by_role("link", name=label).click()


def test_changing_page_keeps_the_form_the_price_and_the_filters(page):
    fill_enough(page)
    ask(page)
    price = page.locator(".sp-price").inner_text()
    go(page, "Thị trường")
    pick(page, "q_brand", "A")
    page.keyboard.press("Escape")  # The list stays open for a second choice.
    page.get_by_text("5 tin bán của 4 cấu hình").wait_for()
    go(page, "Định giá")
    expect(page.locator(".st-key-ram_gb input")).to_have_value("8")
    expect(page.locator(".st-key-brand input")).to_have_value("Other Brand")
    expect(page.locator(".sp-price")).to_have_text(price)
    expect(page.locator(".sp-old")).to_have_count(0)
    go(page, "Thị trường")
    page.get_by_text("5 tin bán của 4 cấu hình").wait_for()


def fill_enough(page):
    pick(page, "brand", "Other Brand")
    pick(page, "retailer", "Synthetic-1")
    for name, value in {"ram_gb": 8, "storage_gb": 256, "battery_mah": 6000}.items():
        number(page, name, value)


def test_leaving_while_the_price_is_computed_does_not_lose_the_question(page, monkeypatch):
    answer = backend.main.estimate
    monkeypatch.setattr(backend.main, "estimate", lambda *args: time.sleep(2) or answer(*args))
    fill_enough(page)
    ask(page)
    page.get_by_text("Đang tính giá").wait_for()
    go(page, "Thị trường")
    page.locator(".sp-heat").wait_for()
    go(page, "Định giá")
    expect(page.locator(".sp-price")).to_be_visible(timeout=15_000)


def test_market_address_opens_directly_on_a_fresh_server(chrome, site):
    tab = chrome.new_page(viewport={"width": 1440, "height": 1000})
    tab.goto(site + "/thi-truong")
    tab.locator(".sp-heat").wait_for(timeout=60_000)
    tab.wait_for_timeout(1000)
    assert tab.get_by_role("dialog").count() == 0
    header = tab.locator(".st-key-header").bounding_box()
    assert (header["x"], header["width"]) == (0, 1440) and header["height"] < 80
    dates = tab.locator(".sp-dates").bounding_box()
    assert dates["x"] + dates["width"] == pytest.approx(1400, abs=1)
    tab.close()


def test_only_the_wrong_fields_turn_red(page):
    pick(page, "brand", "Other Brand")
    number(page, "ram_gb", 0)
    number(page, "storage_gb", 256)
    ask(page)
    page.locator(".sp-bad").first.wait_for()
    page.wait_for_timeout(500)
    red = page.evaluate("""() => ["brand", "retailer", "ram_gb", "storage_gb", "screen_size", "battery_mah"].filter(name =>
        [...document.querySelectorAll(`.st-key-${name} *`)].some(e => getComputedStyle(e).borderTopWidth != "0px"
            && getComputedStyle(e).borderTopColor == "rgb(215, 38, 30)"))""")
    assert red == ["retailer", "ram_gb"]


def test_every_page_fits_a_phone(page):
    page.set_viewport_size({"width": 390, "height": 900})
    for label, landmark in (("Định giá", ".sp-ruler"), ("Thị trường", ".sp-heat"), ("Đánh giá mô hình", ".sp-scores")):
        go(page, label)
        page.locator(landmark).first.wait_for()
        page.wait_for_timeout(500)
        wide = page.evaluate("""() => [...document.querySelectorAll("[data-testid=stMain] *")].filter(e =>
            e.getBoundingClientRect().right > innerWidth + 1 && !e.closest(".sp-tip, .sp-scroll table")).map(e => e.className).slice(0, 5)""")
        assert wide == [], label


def test_hover_labels_stay_on_a_phone_screen(page):
    page.set_viewport_size({"width": 390, "height": 900})
    go(page, "Thị trường")
    page.locator(".sp-heat").wait_for()
    check_hover_labels(page, ".sp-hist li", ".sp-scale")
    go(page, "Đánh giá mô hình")
    page.locator(".sp-folds").wait_for()
    check_hover_labels(page, ".sp-folds .sp-scale")


def check_hover_labels(page, *targets):
    for target in [t for css in targets for t in page.locator(css).all()]:
        target.hover()
        box = target.locator(".sp-tip").bounding_box()
        assert box["width"] > 50 and box["x"] >= 0 and box["x"] + box["width"] <= 390


def test_changing_page_keeps_the_open_tab(page):
    go(page, "Đánh giá mô hình")
    page.get_by_role("radio", name="Giải thích và giới hạn").click()
    page.get_by_text("Mô hình biết gì, và chưa biết gì").wait_for()
    go(page, "Định giá")
    page.locator(".st-key-ram_gb input").wait_for()
    go(page, "Đánh giá mô hình")
    page.get_by_text("Mô hình biết gì, và chưa biết gì").wait_for()


def test_open_tab_stands_out_and_tabs_share_one_row_on_a_phone(page):
    page.set_viewport_size({"width": 390, "height": 900})
    go(page, "Đánh giá mô hình")
    first, second = (page.get_by_role("radio", name=name) for name in ("So sánh và độ ổn định", "Giải thích và giới hạn"))
    expect(first).to_have_css("background-color", "rgb(28, 28, 28)")
    expect(second).to_have_css("background-color", "rgb(241, 242, 243)")
    assert first.bounding_box()["y"] == second.bounding_box()["y"]


def test_fold_chart_draws_every_mark_on_its_own_scale(page):
    go(page, "Đánh giá mô hình")
    page.locator(".sp-folds").wait_for()
    marks = page.evaluate("""() => [...document.querySelectorAll(".sp-folds tbody tr")].map(row => {
        const scale = row.querySelector(".sp-scale").getBoundingClientRect();
        return [...row.querySelectorAll(".sp-fold, .sp-mean, .sp-train")].map(mark => {
            const box = mark.getBoundingClientRect(), middle = box.left + box.width / 2 - scale.left;
            return {off: Math.abs(100 * middle / scale.width - parseFloat(mark.style.left)), size: box.width * box.height,
                    inside: box.top >= scale.top && box.bottom <= scale.bottom};
        });
    })""")
    assert len(marks) == 8 and all(len(row) == 7 for row in marks)
    assert all(m["off"] < 0.3 and m["size"] > 0 and m["inside"] for row in marks for m in row)
