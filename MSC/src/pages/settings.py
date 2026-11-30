"""Settings page - Application configuration"""
import streamlit as st
from pathlib import Path
import json
import logging

logger = logging.getLogger(__name__)


def render():
    """Render the settings page"""
    st.markdown('<p class="main-header">⚙️ Settings</p>', unsafe_allow_html=True)
    st.markdown('<p class="sub-header">Configure application settings and preferences</p>', unsafe_allow_html=True)

    tab1, tab2, tab3 = st.tabs(["🎨 Display Settings", "🔧 Model Settings", "📁 System Info"])

    with tab1:
        render_display_settings()

    with tab2:
        render_model_settings()

    with tab3:
        render_system_info()


def render_display_settings():
    """Render display settings"""
    st.subheader("Display Preferences")

    # Theme selection (note: Streamlit theme is browser-based)
    st.markdown("### Theme")
    st.info("💡 To change the theme, go to Settings (⋮) in the top-right corner and select 'Settings' → 'Theme'")

    # Data display settings
    st.markdown("### Data Display")

    col1, col2 = st.columns(2)

    with col1:
        rows_per_page = st.number_input(
            "Default Rows per Page",
            min_value=10,
            max_value=1000,
            value=100,
            step=10,
            help="Number of rows to display in data tables"
        )

    with col2:
        decimal_places = st.slider(
            "Decimal Places for Metrics",
            min_value=0,
            max_value=5,
            value=2,
            help="Number of decimal places for numerical metrics"
        )

    # Chart settings
    st.markdown("### Chart Preferences")

    col1, col2 = st.columns(2)

    with col1:
        default_chart_height = st.number_input(
            "Default Chart Height (px)",
            min_value=200,
            max_value=1000,
            value=400,
            step=50
        )

    with col2:
        color_scheme = st.selectbox(
            "Color Scheme",
            ["Blues", "Viridis", "Plasma", "Reds", "Greens", "Set2"],
            index=0
        )

    # Save settings
    if st.button("💾 Save Display Settings", type="primary"):
        settings = {
            'rows_per_page': rows_per_page,
            'decimal_places': decimal_places,
            'chart_height': default_chart_height,
            'color_scheme': color_scheme
        }

        try:
            settings_file = Path("data/app_settings.json")
            settings_file.parent.mkdir(parents=True, exist_ok=True)

            with open(settings_file, 'w') as f:
                json.dump(settings, f, indent=2)

            st.success("✅ Display settings saved successfully!")

        except Exception as e:
            st.error(f"Error saving settings: {str(e)}")


def render_model_settings():
    """Render model configuration settings"""
    st.subheader("Model Configuration")

    st.info("⚠️ Changing these settings will require retraining the models.")

    # Preprocessing settings
    st.markdown("### Preprocessing")

    col1, col2 = st.columns(2)

    with col1:
        test_size = st.slider(
            "Test Set Size (%)",
            min_value=10,
            max_value=40,
            value=20,
            step=5,
            help="Percentage of data to use for testing"
        )

    with col2:
        random_state = st.number_input(
            "Random Seed",
            min_value=0,
            max_value=1000,
            value=42,
            help="Random seed for reproducibility"
        )

    # Clustering settings
    st.markdown("### Clustering")

    col1, col2 = st.columns(2)

    with col1:
        n_clusters = st.slider(
            "Number of Clusters",
            min_value=2,
            max_value=10,
            value=5,
            help="Number of carrier clusters to create"
        )

    with col2:
        clustering_algorithm = st.selectbox(
            "Clustering Algorithm",
            ["kmeans", "hierarchical", "dbscan"],
            index=0
        )

    # Classification settings
    st.markdown("### Classification")

    models_to_use = st.multiselect(
        "Models to Train",
        ["Random Forest", "Gradient Boosting", "Neural Network"],
        default=["Random Forest", "Gradient Boosting", "Neural Network"]
    )

    col1, col2 = st.columns(2)

    with col1:
        cv_folds = st.slider(
            "Cross-Validation Folds",
            min_value=3,
            max_value=10,
            value=5
        )

    with col2:
        ensemble_method = st.selectbox(
            "Ensemble Method",
            ["voting", "stacking", "weighted"],
            index=1
        )

    # Prediction settings
    st.markdown("### Prediction")

    col1, col2 = st.columns(2)

    with col1:
        confidence_threshold = st.slider(
            "Confidence Threshold",
            min_value=0.0,
            max_value=1.0,
            value=0.7,
            step=0.05,
            help="Minimum confidence score for high-confidence predictions"
        )

    with col2:
        enable_anomaly_detection = st.checkbox(
            "Enable Anomaly Detection",
            value=True,
            help="Detect unusual claim patterns"
        )

    # Save settings
    if st.button("💾 Save Model Settings", type="primary"):
        st.warning("⚠️ Model settings changes require retraining. Save and retrain your models.")

        model_settings = {
            'preprocessing': {
                'test_size': test_size / 100,
                'random_state': random_state
            },
            'clustering': {
                'n_clusters': n_clusters,
                'algorithm': clustering_algorithm
            },
            'classification': {
                'models': models_to_use,
                'cv_folds': cv_folds
            },
            'ensemble': {
                'method': ensemble_method
            },
            'prediction': {
                'confidence_threshold': confidence_threshold,
                'enable_anomaly_detection': enable_anomaly_detection
            }
        }

        try:
            settings_file = Path("data/model_settings.json")
            with open(settings_file, 'w') as f:
                json.dump(model_settings, f, indent=2)

            st.success("✅ Model settings saved! Please retrain models for changes to take effect.")

        except Exception as e:
            st.error(f"Error saving settings: {str(e)}")


def render_system_info():
    """Render system information"""
    st.subheader("System Information")

    # Application info
    st.markdown("### Application")

    app_info = {
        'Application': 'Healthcare Claims Denial Prediction System',
        'Version': '1.0.0',
        'Python Version': '3.8+',
        'Framework': 'Streamlit',
        'ML Libraries': 'scikit-learn, TensorFlow, XGBoost'
    }

    for key, value in app_info.items():
        col1, col2 = st.columns([1, 2])
        with col1:
            st.write(f"**{key}:**")
        with col2:
            st.write(value)

    st.markdown("---")

    # Directory structure
    st.markdown("### Directory Structure")

    directories = {
        'Data Directory': Path('data'),
        'Models Directory': Path('data/models'),
        'Processed Data': Path('data/processed'),
        'Logs Directory': Path('logs')
    }

    for name, path in directories.items():
        col1, col2, col3 = st.columns([2, 1, 1])

        with col1:
            st.write(f"**{name}:**")

        with col2:
            exists = path.exists()
            if exists:
                st.success("✅ Exists")
            else:
                st.warning("⚠️ Missing")

        with col3:
            if exists:
                # Count files
                try:
                    file_count = len(list(path.glob('*')))
                    st.write(f"{file_count} items")
                except:
                    st.write("N/A")

    st.markdown("---")

    # Database info
    st.markdown("### Database")

    db_path = Path('data/claims_database.db')

    if db_path.exists():
        file_size = db_path.stat().st_size
        size_mb = file_size / (1024 * 1024)

        col1, col2 = st.columns(2)

        with col1:
            st.metric("Database Size", f"{size_mb:.2f} MB")

        with col2:
            from datetime import datetime
            mod_time = datetime.fromtimestamp(db_path.stat().st_mtime)
            st.metric("Last Modified", mod_time.strftime("%Y-%m-%d %H:%M"))
    else:
        st.warning("Database file not found")

    st.markdown("---")

    # Export/Import configuration
    st.markdown("### Configuration Management")

    col1, col2 = st.columns(2)

    with col1:
        if st.button("📤 Export Configuration", width='stretch'):
            try:
                config = {
                    'app_info': app_info,
                    'directories': {name: str(path) for name, path in directories.items()}
                }

                config_json = json.dumps(config, indent=2)
                st.download_button(
                    label="📥 Download Config",
                    data=config_json,
                    file_name="system_config.json",
                    mime="application/json"
                )

            except Exception as e:
                st.error(f"Error exporting configuration: {str(e)}")

    with col2:
        st.write("") # Spacer

    # About
    st.markdown("---")
    st.markdown("### About")

    st.info("""
    **Healthcare Claims Denial Prediction System**

    Developed as part of CS5902 - Research Seminar
    University of Moratuwa, Sri Lanka

    **Purpose:** Predict denial categories in US healthcare claims processing
    to reduce revenue loss and improve operational efficiency.

    **Key Features:**
    - Advanced ML models (Random Forest, Gradient Boosting, Neural Networks)
    - Carrier-specific clustering
    - Ensemble methods for robust predictions
    - Anomaly detection
    - Comprehensive analytics and reporting
    """)

    st.markdown("---")

    # Credits
    with st.expander("👥 Credits & Acknowledgments"):
        st.markdown("""
        **Development Team:**
        - Student: Dasanayaka D.G.B.M.H.C.
        - University: University of Moratuwa
        - Course: CS5902 - Research Seminar

        **Technologies:**
        - Python, Streamlit, scikit-learn
        - TensorFlow/Keras, XGBoost
        - SQLAlchemy, Plotly
        - pandas, numpy

        **Special Thanks:**
        - Course supervisors and instructors
        - Healthcare industry experts
        - Open-source community
        """)
