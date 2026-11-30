"""Simple test to verify Streamlit works"""
import streamlit as st
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

st.set_page_config(page_title="Test App", layout="wide")

st.title("🧪 Streamlit Test")

page = st.sidebar.radio("Select Page", ["Test 1", "Test 2", "Test 3"])

st.write(f"Current page: {page}")

if page == "Test 1":
    st.header("Test Page 1")
    st.write("This is test page 1")
    st.success("Page 1 is working!")

elif page == "Test 2":
    st.header("Test Page 2")
    st.write("This is test page 2")

    try:
        from pages import dashboard
        st.info("Dashboard module imported successfully")

        # Try to call render
        st.write("Attempting to render dashboard...")
        dashboard.render()

    except Exception as e:
        st.error(f"Error: {e}")
        st.exception(e)

elif page == "Test 3":
    st.header("Test Page 3")

    # Test database connection
    try:
        from database.database import db_manager
        from database.models import Claim

        with db_manager.session_scope() as session:
            count = session.query(Claim).count()
            st.success(f"Database connected! Found {count:,} claims")

    except Exception as e:
        st.error(f"Database error: {e}")
        st.exception(e)

st.write("---")
st.write("If you can see this, Streamlit is working!")
