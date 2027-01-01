"""Drawing helpers: numbers in, HTML out."""
import re

import pytest

from frontend.view import (columns, contributions, decimal, folds, heat, million, ranges, ruler, scale_max, shade,
                           warning_lines)

LABELS = {k: f"Nhóm {k}" for k in "abcdefghijk"}


@pytest.mark.parametrize("vnd, text", [(17_574_900, "17,57"), (990_000, "0,99"), (102_000_000, "102,00")])
def test_million(vnd, text):
    assert million(vnd) == text


@pytest.mark.parametrize("vnd, text", [(2_000_000, "+2,00"), (-1_926_000, "−1,93"), (-3_000, "0,00"), (3_000, "0,00")])
def test_signed_million_has_no_signed_zero(vnd, text):
    assert million(vnd, sign=True) == text


@pytest.mark.parametrize("price, top", [(None, 70), (17e6, 70), (69e6, 80), (86e6, 100)])
def test_scale_grows_so_the_price_never_touches_the_end(price, top):
    assert scale_max(price) == top


def tape_width(html):
    found = re.search(r'class="sp-tape" style="width:([\d.]+)%"', html)
    return found and float(found.group(1))


def test_tape_is_as_long_as_the_price():
    assert tape_width(ruler(35_000_000)) == pytest.approx(50)
    assert tape_width(ruler(50_000_000, base=90_000_000)) == pytest.approx(50)


def test_empty_ruler_has_no_tape_and_no_price():
    html = ruler()
    assert tape_width(html) is None and "Giá ước tính" not in html


def test_old_price_is_not_drawn_in_yellow():
    assert "sp-old" in ruler(35_000_000, old=True) and "sp-old" not in ruler(35_000_000)


def explanation(*values):
    return {"base_value": 15_000_000, "contributions": [
        {"group": k, "contribution": v} for k, v in zip(LABELS, values)]}


def rows(html):
    return re.findall(r'<li.*?<span class="sp-name">(.*?)</span>.*?<span class="sp-value[^"]*"[^>]*>(.*?)</span>.*?</li>',
                      html, re.S)


def test_contributions_are_ordered_by_size():
    html = contributions(explanation(1_000_000, -3_000_000, 2_000_000), LABELS)
    assert rows(html) == [("Nhóm b", "−3,00"), ("Nhóm c", "+2,00"), ("Nhóm a", "+1,00")]


def test_small_groups_are_summed_not_dropped():
    values = [10_000_000 - i * 1_000_000 for i in range(8)] + [500_000, -200_000, 100_000]
    found = rows(contributions(explanation(*values), LABELS))
    assert len(found) == 9 and found[-1] == ("3 nhóm còn lại", "+0,40")


def test_bar_lengths_are_proportional():
    html = contributions(explanation(4_000_000, -2_000_000), LABELS)
    long, short = (float(w) for w in re.findall(r'class="sp-bar[^"]*" style="[^"]*width:([\d.]+)%', html))
    assert long == pytest.approx(2 * short, rel=0.01)


def test_labels_are_escaped():
    html = contributions(explanation(1_000_000), {"a": "<script>x</script>"})
    assert "<script>" not in html


def test_warnings_name_the_field_and_escape_the_message():
    warnings = [{"code": "out_of_range", "field": "storage_gb", "message": "<b>4096 GB</b> nằm ngoài miền đã học."},
                {"code": "explanation_unavailable", "field": None, "message": "Chưa giải thích được."}]
    assert warning_lines(warnings, {"storage_gb": "Bộ nhớ trong"}) == [
        "Bộ nhớ trong: &lt;b&gt;4096 GB&lt;/b&gt; nằm ngoài miền đã học."]


M = 1_000_000


def test_full_ruler_covers_a_scale_that_is_not_a_round_ten():
    html = ruler(top=68, full=True)
    assert "sp-full" in html and "0 đến 68 triệu" in html and ">60 triệu<" in html
    assert "Giá ước tính" not in html and "left:100.000%" in html


def bins(*offers):
    return [{"from_vnd": 4 * M * i, "to_vnd": 4 * M * (i + 1), "offers": n} for i, n in enumerate(offers)]


def test_columns_are_relative_to_the_tallest_and_sit_on_the_ruler_scale():
    html = columns(bins(50, 100), top=16)
    assert re.findall(r'<li style="left:([\d.]+)%;width:([\d.]+)%"', html) == [("0.000", "25.000"), ("25.000", "25.000")]
    assert re.findall(r'class="sp-col" style="height:([\d.]+)%"', html) == ["50.000", "100.000"]
    assert "4 đến 8 triệu: 100 tin" in html


def test_columns_colour_the_share_of_one_brand():
    html = columns(bins(50, 100), top=8, marked=bins(10), name="A<b>")
    assert re.findall(r'class="sp-mark" style="height:([\d.]+)%"', html) == ["20.000"]
    assert "0 đến 4 triệu: 50 tin, trong đó A&lt;b&gt; 10" in html
    assert "4 đến 8 triệu: 100 tin, trong đó A&lt;b&gt; 0" in html


def test_empty_column_has_no_number_above_it():
    assert "<b>0</b>" not in columns(bins(5, 0, 5), top=12)


def group(name, offers, *prices):
    q1, median, q3 = [p * M for p in prices] or [None] * 3
    return {"label": name, "offers": offers, "families": 2, "q1_vnd": q1, "median_vnd": median, "q3_vnd": q3}


def test_ranges_share_one_scale_and_name_the_groups_without_a_price():
    html = ranges([group("A", 9, 10, 20, 40), group("B<", 5, 5, 10, 20), group("C", 4)], "Hãng")
    assert re.findall(r'class="sp-half" style="left:([\d.]+)%;width:([\d.]+)%"', html) == [
        ("25.000", "75.000"), ("12.500", "37.500")]
    assert re.findall(r'class="sp-dot" style="left:([\d.]+)%"', html) == ["50.000", "25.000"]
    assert "20,00" in html and "9 / 2" in html and "B&lt;" in html
    assert "Dưới 5 tin nên không hiện giá: C (4)." in html


def test_ranges_without_any_price_only_list_the_groups():
    html = ranges([group("C", 4)], "Hãng")
    assert "<table" not in html and "C (4)" in html


def cell(ram, storage, offers, median=None):
    return {"ram_gb": ram, "storage_gb": storage, "offers": offers, "median_vnd": median and median * M}


def test_heat_keeps_offers_without_ram_and_hides_prices_of_few():
    html = heat([cell(8, 128, 7, 8), cell(12, 1024, 2), cell(None, 128, 5, 24.49)], 50 * M)
    assert re.findall(r'<th scope="row">([^<]+)<', html) == ["8GB", "12GB", "Không rõ"]
    assert re.findall(r'<th scope="col">([^<]+)<', html) == ["128GB", "1TB"]
    assert "24,5" in html and "2 tin" in html and html.count("Không có tin") == 3


def test_every_shade_leaves_its_text_readable():
    def light(colour):
        parts = [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        r, g, b = [p / 12.92 if p <= 0.04045 else ((p + 0.055) / 1.055) ** 2.4 for p in parts]
        return 0.2126 * r + 0.7152 * g + 0.0722 * b + 0.05
    for i in range(101):
        back, ink = (light(c) for c in shade(i / 100))
        assert max(back, ink) / min(back, ink) >= 4.5


@pytest.mark.parametrize("value, digits, shown", [(0.841, 2, "0,84"), (-0.246, 2, "−0,25"), (38.71, 1, "38,7"), (-0.001, 2, "0,00")])
def test_decimal(value, digits, shown):
    assert decimal(value, digits) == shown


def model(name, *scores, train=1_000_000):
    return {"model": name, "fold_mae_vnd": list(scores), "mae_vnd_mean": round(sum(scores) / len(scores)),
            "mae_vnd_std": 500_000, "train_mae_vnd_mean": train}


def test_folds_share_one_scale_that_holds_every_dot():
    html = folds([model("ridge", 2_000_000, 4_000_000), model("xgboost", 1_000_000, 7_200_000)], ["ridge"])
    assert re.findall(r'class="sp-fold" style="left:([\d.]+)%"', html) == ["25.000", "50.000", "12.500", "90.000"]
    assert re.findall(r'class="sp-mean" style="left:([\d.]+)%"', html) == ["37.500", "51.250"]
    assert re.findall(r'class="sp-train" style="left:([\d.]+)%"', html) == ["12.500", "12.500"]


def test_folds_can_be_read_without_the_dots():
    html = folds([model("ridge", 2_000_000, 4_000_000)], [])
    assert "Fold 1: 2,00. Fold 2: 4,00." in html


def test_folds_colour_by_family():
    html = folds([model(n, 1_000_000) for n in ("ridge_fe", "xgboost", "random_forest_fe", "new_model")], [])
    assert re.findall(r'<tr class="([^"]*)"', html) == ["sp-ridge", "sp-xgboost", "sp-random_forest", "sp-other"]


@pytest.mark.parametrize("price", [566_985_890_000, 10**16])
def test_extreme_price_keeps_ruler_bounded_and_accurate(price):
    html = ruler(price)
    assert html.count("<i ") <= 121
    assert tape_width(html) == pytest.approx(100 * price / 1e6 / scale_max(price), abs=0.001)
    assert million(price) in html
