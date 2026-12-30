"""SmartPrice web app. Run from the project root: uv run streamlit run frontend/app.py"""
import sys
from pathlib import Path

import streamlit as st

HERE = Path(__file__).resolve().parent
if str(HERE.parent) not in sys.path:  # Streamlit puts only this folder on the path.
    sys.path.insert(0, str(HERE.parent))

from frontend import market, pricing  # noqa: E402

st.set_page_config(page_icon=str(HERE / "static/icon.svg"), layout="wide")
st.html(HERE / "style.css")
PAGES = {
    # The folder is not called pages/, or Streamlit lists it by itself and a direct link opens "Page not found".
    st.Page("screens/pricing.py", title="Định giá, SmartPrice", default=True): pricing.FIELDS,
    st.Page("screens/market.py", title="Thị trường, SmartPrice", url_path="thi-truong"):
        [*(f"q_{name}" for name in market.FILTERS), "q_mark"],
    st.Page("screens/scores.py", title="Đánh giá mô hình, SmartPrice", url_path="danh-gia"): ["v_tab"],
}
here = st.navigation(list(PAGES), position="hidden")
# Streamlit forgets a page's widgets as soon as another page opens, so their values are copied to `saved`
# and put back when the page returns. Only then: later it would overwrite what is being typed.
state = st.session_state
saved = state.setdefault("saved", {})
if state.get("open_page") == here.url_path:
    saved.update({key: state[key] for key in PAGES[here] if key in state})
else:
    state.update({key: saved[key] for key in PAGES[here] if key in saved})
here.run()
state.open_page = here.url_path  # Not reached when the run is cut short, so the next one puts them back again.
