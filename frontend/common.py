"""What every page shares: the header with the menu, the API address and the messages."""
import os
from base64 import b64encode
from datetime import date
from html import escape
from pathlib import Path

import streamlit as st

from frontend.api import TIMEOUT, ApiFailure, call

ICON = b64encode((Path(__file__).parent / "static/icon.svg").read_bytes()).decode()
PAGES = {"screens/pricing.py": "Định giá", "screens/market.py": "Thị trường", "screens/scores.py": "Đánh giá mô hình"}
# kind: headline, what to know or do, button.
FAILURES = {
    "offline": ("Không gọi được máy chủ", "Kiểm tra máy chủ rồi thử lại.", "Thử lại"),
    "timeout": ("Không gọi được máy chủ", f"Máy chủ không trả lời sau {TIMEOUT} giây.", "Thử lại"),
    "bad_response": ("Không gọi được máy chủ", "Địa chỉ máy chủ có trả lời, nhưng không phải API của SmartPrice.",
                     "Thử lại"),
}


def api(path, payload=None):
    return call(os.environ.get("SMARTPRICE_API_URL", "http://127.0.0.1:8000").rstrip("/"), path, payload)


def fetch(path, texts):
    """api(), with any failure the page has no text for turned into "server"."""
    try:
        return api(path)
    except ApiFailure as failure:
        raise failure if failure.kind in texts else ApiFailure("server", request_id=failure.request_id) from None


def day(iso):
    return f"{date.fromisoformat(iso):%d/%m/%Y}"


def header(here, dates=None):
    """dates: first and last day of the data on this page, once known."""
    with st.container(horizontal=True, vertical_alignment="center", key="header"):
        st.html(f'<div class="sp-logo"><img src="data:image/svg+xml;base64,{ICON}" alt="" width="34" height="30">'
                "<span>SmartPrice</span></div>")
        for path, label in PAGES.items():
            with st.container(key="nav_here" if label == here else f"nav_{list(PAGES).index(path)}", width="content"):
                st.page_link(path, label=label)
        if dates:
            st.html(f'<p class="sp-dates">Dữ liệu chụp từ {day(dates[0])} đến {day(dates[1])}</p>')


def say(headline, *lines, css=""):
    body = "".join(f"<p>{line}</p>" for line in lines)
    st.html(f'<div class="sp-say {css}" role="status"><h1>{headline}</h1>{body}</div>')


def say_failure(failure, texts):
    """Returns the label for the button, or None when trying again cannot help."""
    headline, line, action = texts[failure.kind]
    extra = [f"Mã yêu cầu để tra log: {escape(failure.request_id)}"] if failure.kind == "server" and failure.request_id else []
    say(headline, line, *extra)
    return action
