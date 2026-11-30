"""Home/Welcome page"""
import streamlit as st
from pathlib import Path
from database.database import db_manager
from database.models import Claim
import logging

logger = logging.getLogger(__name__)


def render():
    """Render the home/welcome page"""
    st.markdown('<p class="main-header">🏥 Healthcare Claims Denial Prediction System</p>', unsafe_allow_html=True)
    st.markdown('<p class="sub-header">Welcome to the ML-powered claims denial prediction platform</p>', unsafe_allow_html=True)

    # Check system status
    st.markdown("## 📋 System Status")

    col1, col2, col3 = st.columns(3)

    # Check database
    with col1:
        try:
            with db_manager.session_scope() as session:
                claim_count = session.query(Claim).count()

            if claim_count > 0:
                st.success(f"✅ Database: {claim_count:,} claims")
                db_status = "ready"
            else:
                st.warning("⚠️ Database: Empty")
                db_status = "empty"

        except Exception as e:
            st.error("❌ Database: Not connected")
            db_status = "error"
            logger.error(f"Database check error: {e}")

    # Check models
    with col2:
        models_dir = Path("data/models")
        if models_dir.exists():
            model_files = list(models_dir.glob("ensemble_cluster_*.pkl"))
            if model_files:
                st.success(f"✅ Models: {len(model_files)} trained")
                model_status = "ready"
            else:
                st.warning("⚠️ Models: Not trained")
                model_status = "empty"
        else:
            st.warning("⚠️ Models: Directory missing")
            model_status = "missing"

    # Check logs
    with col3:
        logs_dir = Path("logs")
        if logs_dir.exists():
            log_files = list(logs_dir.glob("*.log"))
            st.info(f"📝 Logs: {len(log_files)} files")
        else:
            st.info("📝 Logs: No logs yet")

    st.markdown("---")

    # Getting Started Guide
    st.markdown("## 🚀 Getting Started")

    if db_status == "empty" or db_status == "error":
        st.info("""
        ### Step 1: Load Your Data

        To get started, you need to upload claims data to the database.

        👉 **Use the sidebar** to navigate to **'📂 Data Management'** and upload your CSV or Excel file.
        """)

    elif model_status == "empty" or model_status == "missing":
        st.info("""
        ### Step 2: Train Models

        Your data is loaded! Now train the machine learning models.

        👉 **Use the sidebar** to navigate to **'🎯 Model Training'** and start training.
        """)

    else:
        st.success("""
        ### ✅ System Ready!

        Your system is fully set up and ready to make predictions.

        **What you can do:**
        - 🔮 Make predictions on new claims (sidebar → Make Predictions)
        - 📊 View dashboard analytics (sidebar → Dashboard)
        - 📈 Generate reports (sidebar → Analytics & Reports)
        - 💾 Explore database statistics (sidebar → Database Statistics)
        """)

    st.markdown("---")

    # Quick Links
    st.markdown("## 📚 Quick Links")

    col1, col2 = st.columns(2)

    with col1:
        st.markdown("""
        ### 📖 Documentation
        - **Data Management**: Upload and manage claims data
        - **Model Training**: Train ML models with your data
        - **Predictions**: Get denial category predictions
        - **Analytics**: View performance metrics and insights
        """)

    with col2:
        st.markdown("""
        ### 💡 Features
        - Multi-model ensemble learning
        - Carrier-specific clustering
        - Real-time predictions
        - Anomaly detection
        - Comprehensive reporting
        """)

    st.markdown("---")

    # System Information
    with st.expander("ℹ️ System Information"):
        st.markdown("""
        **Application:** Healthcare Claims Denial Prediction System
        **Version:** 1.0.0
        **Framework:** Streamlit + scikit-learn + TensorFlow
        **Purpose:** Predict denial categories to reduce revenue loss

        **Supported Formats:**
        - CSV (.csv)
        - Excel (.xlsx, .xls)

        **ML Models:**
        - Random Forest
        - Gradient Boosting
        - Neural Networks
        - Ensemble Methods
        """)
