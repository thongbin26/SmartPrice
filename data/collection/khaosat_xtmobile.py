"""Run a robots-first, low-rate survey of XTmobile."""
from survey_common import run_survey


if __name__ == "__main__":
    run_survey(
        slug="xtmobile",
        base_url="https://www.xtmobile.vn",
        category_hints=("điện thoại", "dien-thoai", "apple", "samsung", "xiaomi"),
        product_hints=("iphone", "samsung", "xiaomi", "oppo", "vivo", "honor", "realme"),
    )
