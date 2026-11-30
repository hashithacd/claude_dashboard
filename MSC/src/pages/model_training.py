"""Model Training page - Train and manage ML models"""
import streamlit as st
import os
from pathlib import Path
from datetime import datetime
import logging

logger = logging.getLogger(__name__)


def render():
    """Render the model training page"""
    st.markdown('<p class="main-header">🎯 Model Training</p>', unsafe_allow_html=True)
    st.markdown('<p class="sub-header">Train machine learning models for denial prediction</p>', unsafe_allow_html=True)

    tab1, tab2 = st.tabs(["🚀 Train Models", "📁 Model Management"])

    with tab1:
        render_training_tab()

    with tab2:
        render_model_management_tab()


def render_training_tab():
    """Render the training tab"""
    st.subheader("Train Prediction Models")

    st.info("""
    **Training Process:**
    1. **Data Preprocessing** - Clean and engineer features
    2. **Carrier Clustering** - Group carriers with similar patterns
    3. **Embedding Network** - Learn feature representations
    4. **Classification** - Train cluster-specific models
    5. **Ensemble** - Combine models for better predictions
    6. **Anomaly Detection** - Identify unusual patterns
    """)

    # Training configuration
    st.markdown("### Training Configuration")

    col1, col2 = st.columns(2)

    with col1:
        skip_data_load = st.checkbox(
            "Skip Data Loading",
            value=True,
            help="Use existing database data instead of loading from file"
        )

        use_multiprocessing = st.checkbox(
            "Use Multiprocessing",
            value=False,
            help="Enable parallel processing (disable for GPU training)"
        )

    with col2:
        n_jobs = st.slider(
            "Number of CPU Cores",
            min_value=-1,
            max_value=os.cpu_count(),
            value=-1,
            help="-1 means use all available cores"
        )

        data_file = st.text_input(
            "Data File Path (if not skipping)",
            value="data/dataset.xlsx",
            disabled=skip_data_load
        )

    # Start training button
    st.markdown("---")

    col1, col2, col3 = st.columns([1, 1, 2])

    with col1:
        start_training = st.button("🚀 Start Training", type="primary", width='stretch')

    with col2:
        show_logs = st.checkbox("Show Detailed Logs", value=True)

    if start_training:
        st.markdown("### Training Progress")

        progress_bar = st.progress(0)
        status_text = st.empty()
        log_container = st.expander("Training Logs", expanded=show_logs)

        try:
            # Import training function
            from train import train_complete_pipeline

            # Prepare parameters
            data_file_path = None if skip_data_load else data_file

            # Start training
            status_text.info("🔄 Initializing training pipeline...")
            progress_bar.progress(10)

            with st.spinner("Training in progress..."):
                # Redirect logs to Streamlit
                if show_logs:
                    import sys
                    from io import StringIO

                    # Capture output
                    old_stdout = sys.stdout
                    sys.stdout = log_buffer = StringIO()

                    try:
                        # Train
                        train_complete_pipeline(
                            data_file=data_file_path,
                            skip_data_load=skip_data_load,
                            use_multiprocessing=use_multiprocessing,
                            n_jobs=n_jobs
                        )

                        # Show logs
                        log_output = log_buffer.getvalue()
                        with log_container:
                            st.code(log_output, language="log")

                    finally:
                        sys.stdout = old_stdout
                else:
                    train_complete_pipeline(
                        data_file=data_file_path,
                        skip_data_load=skip_data_load,
                        use_multiprocessing=use_multiprocessing,
                        n_jobs=n_jobs
                    )

            progress_bar.progress(100)
            status_text.success("✅ Training completed successfully!")

            st.balloons()

            # Show next steps
            st.markdown("### Next Steps")
            st.success("""
            **Training Complete!** Your models are now ready to use.

            You can:
            - Go to **Make Predictions** to predict denial categories for new claims
            - Go to **Analytics & Reports** to view model performance metrics
            - Go to **Model Management** to view saved model files
            """)

        except Exception as e:
            progress_bar.progress(0)
            status_text.error(f"❌ Training failed: {str(e)}")
            st.error(f"Error during training: {str(e)}")
            logger.error(f"Training error: {e}", exc_info=True)

            with log_container:
                st.code(str(e), language="log")


def render_model_management_tab():
    """Render the model management tab"""
    st.subheader("Model Files")

    models_dir = Path("data/models")

    if not models_dir.exists():
        st.warning("No models directory found. Train models first.")
        return

    # List model files
    model_files = list(models_dir.glob("*.pkl")) + list(models_dir.glob("*.h5"))

    if not model_files:
        st.info("No trained models found. Start training to create models.")
        return

    st.write(f"**Found {len(model_files)} model files:**")

    # Display models in a table
    model_data = []
    for model_file in sorted(model_files):
        file_stat = model_file.stat()
        model_data.append({
            "File Name": model_file.name,
            "Size": f"{file_stat.st_size / 1024:.2f} KB",
            "Modified": datetime.fromtimestamp(file_stat.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
            "Type": "Ensemble" if "ensemble" in model_file.name
                   else "Clustering" if "clustering" in model_file.name
                   else "Embedding" if "embedding" in model_file.name
                   else "Preprocessor" if "preprocessor" in model_file.name
                   else "Other"
        })

    import pandas as pd
    df_models = pd.DataFrame(model_data)
    st.dataframe(df_models, width='stretch')

    # Model actions
    st.markdown("---")
    st.subheader("Model Actions")

    col1, col2 = st.columns(2)

    with col1:
        st.markdown("### Backup Models")
        if st.button("💾 Create Backup", width='stretch'):
            try:
                import shutil
                timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                backup_dir = Path(f"data/models_backup_{timestamp}")
                shutil.copytree(models_dir, backup_dir)
                st.success(f"✅ Models backed up to: {backup_dir}")
            except Exception as e:
                st.error(f"Error creating backup: {str(e)}")

    with col2:
        st.markdown("### Delete Models")
        if st.button("🗑️ Delete All Models", type="secondary", width='stretch'):
            if st.button("⚠️ Confirm Delete", type="primary"):
                try:
                    import shutil
                    shutil.rmtree(models_dir)
                    models_dir.mkdir(parents=True, exist_ok=True)
                    st.success("✅ All models deleted")
                    st.rerun()
                except Exception as e:
                    st.error(f"Error deleting models: {str(e)}")
