"""Drawing helpers: numbers in, HTML out."""
import re

import pytest

from frontend.view import contributions, million, ruler, scale_max, warning_lines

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
