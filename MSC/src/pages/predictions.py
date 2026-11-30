"""Predictions page - Make denial predictions"""
import streamlit as st
import pandas as pd
from pathlib import Path
from datetime import datetime
import logging

logger = logging.getLogger(__name__)


def render():
    """Render the predictions page"""
    st.markdown('<p class="main-header">🔮 Make Predictions</p>', unsafe_allow_html=True)
    st.markdown('<p class="sub-header">Predict denial categories for new claims</p>', unsafe_allow_html=True)

    # Check if models exist
    models_dir = Path("data/models")
    if not models_dir.exists() or not list(models_dir.glob("ensemble_cluster_*.pkl")):
        st.error("❌ No trained models found. Please train models first in the **Model Training** page.")
        return

    tab1, tab2, tab3 = st.tabs(["📤 Upload File", "✍️ Manual Entry", "📜 Prediction History"])

    with tab1:
        render_file_upload_tab()

    with tab2:
        render_manual_entry_tab()

    with tab3:
        render_history_tab()


def render_file_upload_tab():
    """Render file upload tab for batch predictions"""
    st.subheader("Batch Predictions from File")

    st.info("""
    **Upload a CSV or Excel file** containing claims data to predict denial categories in batch.

    **Expected Columns:** case_id, client_key, dos, insurance_name, patientState, doctor_profile, denial, primary_dx, etc.
    """)

    uploaded_file = st.file_uploader(
        "Choose a file",
        type=['csv', 'xlsx', 'xls'],
        help="Upload your claims file for prediction"
    )

    if uploaded_file is not None:
        try:
            # Read file
            if uploaded_file.name.endswith('.csv'):
                df = pd.read_csv(uploaded_file)
            else:
                df = pd.read_excel(uploaded_file)

            st.success(f"✅ Loaded {len(df):,} claims from file")

            # Preview
            with st.expander("📋 Preview Data", expanded=False):
                st.dataframe(df.head(10), width='stretch')

            # Predict button
            col1, col2, col3 = st.columns([1, 1, 2])

            with col1:
                if st.button("🔮 Make Predictions", type="primary", width='stretch'):
                    make_batch_predictions(df, uploaded_file.name)

            with col2:
                save_to_db = st.checkbox("Save to Database", value=False)

        except Exception as e:
            st.error(f"Error reading file: {str(e)}")
            logger.error(f"File read error: {e}", exc_info=True)


def make_batch_predictions(df, filename):
    """Make batch predictions on DataFrame"""
    try:
        from prediction import PredictionPipeline
        from app import apply_column_mapping

        with st.spinner("Loading models and making predictions..."):
            # Progress bar
            progress_bar = st.progress(0)
            status_text = st.empty()

            # Load pipeline
            status_text.info("Loading prediction models...")
            progress_bar.progress(20)

            pipeline = PredictionPipeline()
            pipeline.load_models()

            # Apply column mapping
            status_text.info("Preprocessing data...")
            progress_bar.progress(40)

            df_mapped = apply_column_mapping(df)

            # Make predictions
            status_text.info("Making predictions...")
            progress_bar.progress(60)

            results = pipeline.predict(df_mapped, return_proba=True)

            progress_bar.progress(100)
            status_text.success("✅ Predictions complete!")

        # Display results
        st.markdown("### Prediction Results")

        st.dataframe(results, width='stretch', height=400)

        # Summary statistics
        st.markdown("### Prediction Summary")

        col1, col2, col3, col4 = st.columns(4)

        with col1:
            st.metric("Total Predictions", len(results))

        with col2:
            avg_confidence = results['confidence_score'].mean()
            st.metric("Avg Confidence", f"{avg_confidence:.1%}")

        with col3:
            high_risk = (results['confidence_score'] >= 0.7).sum()
            st.metric("High Confidence (≥70%)", high_risk)

        with col4:
            anomalies = results['is_anomaly'].sum()
            st.metric("Anomalies Detected", anomalies)

        # Category distribution
        st.markdown("### Predicted Categories Distribution")
        category_counts = results['predicted_category'].value_counts()

        import plotly.express as px
        fig = px.bar(
            x=category_counts.index,
            y=category_counts.values,
            labels={'x': 'Denial Category', 'y': 'Count'},
            title='Distribution of Predicted Denial Categories'
        )
        st.plotly_chart(fig, width='stretch')

        # Download results
        st.markdown("### Download Results")

        col1, col2 = st.columns(2)

        with col1:
            csv = results.to_csv(index=False)
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            st.download_button(
                label="📥 Download as CSV",
                data=csv,
                file_name=f"predictions_{timestamp}.csv",
                mime="text/csv",
                width='stretch'
            )

        with col2:
            # Export to Excel
            import io
            buffer = io.BytesIO()
            with pd.ExcelWriter(buffer, engine='openpyxl') as writer:
                results.to_excel(writer, index=False, sheet_name='Predictions')
            buffer.seek(0)

            st.download_button(
                label="📥 Download as Excel",
                data=buffer,
                file_name=f"predictions_{timestamp}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                width='stretch'
            )

    except Exception as e:
        st.error(f"❌ Error making predictions: {str(e)}")
        logger.error(f"Prediction error: {e}", exc_info=True)


def render_manual_entry_tab():
    """Render manual entry tab for single predictions"""
    st.subheader("Single Claim Prediction")

    st.info("Enter claim details manually to get a prediction for a single claim.")

    with st.form("manual_prediction_form"):
        col1, col2 = st.columns(2)

        with col1:
            claim_id = st.text_input("Claim ID*", placeholder="e.g., CLM123456")
            subscriber_id = st.text_input("Subscriber ID*", placeholder="e.g., SUB789")
            insurance_name = st.text_input("Insurance Carrier*", placeholder="e.g., Insurance_12345")
            service_date = st.date_input("Service Date*")
            claim_amount = st.number_input("Claim Amount*", min_value=0.0, value=100.0, step=10.0)

        with col2:
            provider_id = st.text_input("Provider ID*", placeholder="e.g., PROV123")
            diagnosis_code = st.text_input("Diagnosis Code*", placeholder="e.g., A10.5")
            procedure_code = st.text_input("Procedure Code", placeholder="e.g., 99213", value="UNKNOWN")
            patient_state = st.text_input("Patient State", placeholder="e.g., CA", value="")
            denial_reason = st.text_input("Denial Reason Code", placeholder="e.g., CO16", value="")

        submitted = st.form_submit_button("🔮 Predict", type="primary", width='stretch')

        if submitted:
            if not all([claim_id, subscriber_id, insurance_name, provider_id, diagnosis_code]):
                st.error("Please fill in all required fields marked with *")
            else:
                # Create DataFrame
                claim_data = {
                    'case_id': [claim_id],
                    'client_key': [subscriber_id],
                    'insurance_name': [insurance_name],
                    'dos': [service_date.strftime("%Y-%m-%d")],
                    'doctor_profile': [provider_id],
                    'primary_dx': [diagnosis_code],
                    'procedure_code': [procedure_code],
                    'patientState': [patient_state],
                    'denial': [denial_reason],
                    'claim_amount': [claim_amount],
                    'action': ['UNKNOWN']  # Placeholder
                }

                df = pd.DataFrame(claim_data)

                # Make prediction
                make_batch_predictions(df, "manual_entry")


def render_history_tab():
    """Render prediction history tab"""
    st.subheader("Prediction History")

    # Check for saved predictions
    history_dir = Path("data/predictions")

    if not history_dir.exists():
        st.info("No prediction history found. Make some predictions first!")
        return

    prediction_files = sorted(list(history_dir.glob("predictions_*.csv")), reverse=True)

    if not prediction_files:
        st.info("No saved predictions found.")
        return

    st.write(f"**Found {len(prediction_files)} prediction files:**")

    # Select file
    selected_file = st.selectbox(
        "Select a prediction file",
        options=[f.name for f in prediction_files],
        format_func=lambda x: f"{x} ({datetime.fromtimestamp(Path(history_dir / x).stat().st_mtime).strftime('%Y-%m-%d %H:%M:%S')})"
    )

    if selected_file:
        try:
            file_path = history_dir / selected_file
            df = pd.read_csv(file_path)

            st.dataframe(df, width='stretch', height=400)

            # Download
            csv = df.to_csv(index=False)
            st.download_button(
                label="📥 Download",
                data=csv,
                file_name=selected_file,
                mime="text/csv"
            )

        except Exception as e:
            st.error(f"Error loading prediction file: {str(e)}")
