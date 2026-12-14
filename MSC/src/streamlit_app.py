"""
Healthcare Claims Denial Prediction System - Streamlit Frontend
A comprehensive web interface for managing and predicting healthcare claim denials
"""
import streamlit as st
import sys
from pathlib import Path

# Add src to path
sys.path.insert(0, str(Path(__file__).parent))

# Page configuration
st.set_page_config(
    page_title="Claims Denial Prediction System",
    page_icon="🏥",
    layout="wide",
    initial_sidebar_state="expanded"
)

# Custom CSS
st.markdown("""
<style>
    /* Hide Streamlit's auto-generated multipage nav (duplicates the radio below) */
    [data-testid="stSidebarNav"] {
        display: none;
    }
    .main-header {
        font-size: 2.5rem;
        font-weight: bold;
        color: #1f77b4;
        margin-bottom: 0.5rem;
    }
    .sub-header {
        font-size: 1.2rem;
        color: #666;
        margin-bottom: 2rem;
    }
    .metric-card {
        background-color: #f0f2f6;
        padding: 1rem;
        border-radius: 0.5rem;
        border-left: 4px solid #1f77b4;
    }
    .stButton>button {
        width: 100%;
    }
    .success-box {
        padding: 1rem;
        border-radius: 0.5rem;
        background-color: #d4edda;
        border: 1px solid #c3e6cb;
        color: #155724;
    }
    .error-box {
        padding: 1rem;
        border-radius: 0.5rem;
        background-color: #f8d7da;
        border: 1px solid #f5c6cb;
        color: #721c24;
    }
    .info-box {
        padding: 1rem;
        border-radius: 0.5rem;
        background-color: #d1ecf1;
        border: 1px solid #bee5eb;
        color: #0c5460;
    }
</style>
""", unsafe_allow_html=True)

# Sidebar navigation
st.sidebar.markdown("# 🏥 Claims Denial Prediction")
st.sidebar.markdown("---")

page = st.sidebar.radio(
    "Navigation",
    [
        "🏠 Home",
        "📊 Dashboard",
        "📂 Data Management",
        "🎯 Model Training",
        "🔮 Make Predictions",
        "🕸️ Knowledge Graph",
        "🤝 Federated Learning",
        "📈 Analytics & Reports",
        "📑 Results & Reporting",
        "💾 Database Statistics",
        "💻 Command Center",
        "⚙️ Settings"
    ]
)

st.sidebar.markdown("---")
st.sidebar.markdown("### About")
st.sidebar.info(
    """
    **Healthcare Claims Denial Prediction System**

    This system uses advanced machine learning to predict claim denial categories,
    helping healthcare organizations proactively manage denials and reduce revenue loss.

    **Features:**
    - Automated data loading
    - ML model training
    - Real-time predictions
    - Performance analytics
    - Database management
    - Integrated command terminal
    """
)

# Main content area
try:
    if page == "🏠 Home":
        from pages import home
        home.render()

    elif page == "📊 Dashboard":
        from pages import dashboard
        dashboard.render()

    elif page == "📂 Data Management":
        from pages import data_management
        data_management.render()

    elif page == "🎯 Model Training":
        from pages import model_training
        model_training.render()

    elif page == "🔮 Make Predictions":
        from pages import predictions
        predictions.render()

    elif page == "🕸️ Knowledge Graph":
        from pages import knowledge_graph
        knowledge_graph.render()

    elif page == "🤝 Federated Learning":
        from pages import federated_learning
        federated_learning.render()

    elif page == "📈 Analytics & Reports":
        from pages import analytics
        analytics.render()

    elif page == "📑 Results & Reporting":
        from pages import reporting
        reporting.render()

    elif page == "💾 Database Statistics":
        from pages import database_stats
        database_stats.render()

    elif page == "💻 Command Center":
        from pages import terminal
        terminal.render()

    elif page == "⚙️ Settings":
        from pages import settings
        settings.render()

except Exception as e:
    st.error(f"❌ Error loading page: {str(e)}")
    with st.expander("🔍 Click to see error details"):
        st.code(str(e))
        import traceback
        st.code(traceback.format_exc())
