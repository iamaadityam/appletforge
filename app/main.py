"""Streamlit entry point: ``streamlit run app/main.py``."""

import streamlit as st

st.set_page_config(
    page_title="Applet Forge",
    page_icon="🔨",
    layout="wide",
    initial_sidebar_state="expanded",
)

navigation = st.navigation(
    [
        st.Page("views/home.py", title="Home", icon="🏠", default=True),
        st.Page("views/discover.py", title="Discover applets", icon="🔎", url_path="discover"),
        st.Page("views/integrate.py", title="Integrate (chat)", icon="🤖", url_path="integrate"),
        st.Page("views/settings.py", title="Settings & health", icon="⚙️", url_path="settings"),
    ]
)
navigation.run()
