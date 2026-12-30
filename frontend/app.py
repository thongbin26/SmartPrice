"""SmartPrice web app. Run from the project root: uv run streamlit run frontend/app.py"""
import sys
from pathlib import Path

import streamlit as st

HERE = Path(__file__).resolve().parent
if str(HERE.parent) not in sys.path:  # Streamlit puts only this folder on the path.
    sys.path.insert(0, str(HERE.parent))

from frontend import pricing  # noqa: E402

st.set_page_config(page_title="SmartPrice", page_icon=str(HERE / "static/icon.svg"), layout="wide")
st.html(HERE / "style.css")
pricing.show()
