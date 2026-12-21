"""Run a robots-first, low-rate survey of Di Động Thông Minh."""
from survey_common import run_survey


if __name__ == "__main__":
    run_survey(
        slug="didongthongminh",
        base_url="https://didongthongminh.vn",
        category_hints=("điện thoại", "dien-thoai"),
        product_hints=("iphone", "samsung", "xiaomi", "oppo", "vivo", "honor", "realme"),
    )
