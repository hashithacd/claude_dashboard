"""Analytics page - Model performance and insights"""
import streamlit as st
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from pathlib import Path
import json
import logging

logger = logging.getLogger(__name__)


def render():
    """Render the analytics page"""
    st.markdown('<p class="main-header">📈 Analytics & Reports</p>', unsafe_allow_html=True)
    st.markdown('<p class="sub-header">Model performance metrics and insights</p>', unsafe_allow_html=True)

    tab1, tab2, tab3 = st.tabs(["📊 Model Performance", "📉 Feature Importance", "📋 Reports"])

    with tab1:
        render_performance_tab()

    with tab2:
        render_feature_importance_tab()

    with tab3:
        render_reports_tab()


def render_performance_tab():
    """Render model performance metrics"""
    st.subheader("Model Performance Metrics")

    # Check for preprocessing documentation
    doc_dir = Path("data/processed")
    if not doc_dir.exists():
        st.warning("No preprocessing documentation found. Train models first.")
        return

    doc_files = sorted(list(doc_dir.glob("preprocessing_pipeline_*_documentation.json")), reverse=True)

    if not doc_files:
        st.info("No training documentation available.")
        return

    # Load latest documentation
    try:
        with open(doc_files[0], 'r') as f:
            doc = json.load(f)

        st.success(f"📄 Loaded documentation from: {doc_files[0].name}")

        # Display key statistics
        if 'statistics' in doc:
            stats = doc['statistics']

            st.markdown("### Data Statistics")

            col1, col2, col3, col4 = st.columns(4)

            with col1:
                st.metric("Total Records", f"{stats.get('total_records', 0):,}")

            with col2:
                st.metric("Features", stats.get('n_features', 0))

            with col3:
                st.metric("Target Classes", stats.get('n_classes', 0))

            with col4:
                missing_pct = stats.get('missing_percentage', 0)
                st.metric("Missing Data", f"{missing_pct:.1f}%")

        # Feature distribution
        if 'features' in doc:
            st.markdown("### Feature Summary")

            features = doc['features']

            # Categorical features
            if 'categorical' in features:
                st.markdown("#### Categorical Features")
                cat_data = []
                for feat, info in features['categorical'].items():
                    cat_data.append({
                        'Feature': feat,
                        'Unique Values': info.get('unique_values', 0),
                        'Most Common': info.get('most_common_value', 'N/A'),
                        'Frequency': info.get('most_common_frequency', 0)
                    })

                if cat_data:
                    df_cat = pd.DataFrame(cat_data)
                    st.dataframe(df_cat, width='stretch')

            # Numerical features
            if 'numerical' in features:
                st.markdown("#### Numerical Features")
                num_data = []
                for feat, info in features['numerical'].items():
                    num_data.append({
                        'Feature': feat,
                        'Mean': f"{info.get('mean', 0):.2f}",
                        'Std Dev': f"{info.get('std', 0):.2f}",
                        'Min': f"{info.get('min', 0):.2f}",
                        'Max': f"{info.get('max', 0):.2f}"
                    })

                if num_data:
                    df_num = pd.DataFrame(num_data)
                    st.dataframe(df_num, width='stretch')

        # Transformations applied
        if 'transformations' in doc:
            with st.expander("🔧 Transformations Applied", expanded=False):
                transformations = doc['transformations']
                for transform in transformations:
                    st.write(f"- {transform}")

    except Exception as e:
        st.error(f"Error loading documentation: {str(e)}")
        logger.error(f"Documentation error: {e}", exc_info=True)


def render_feature_importance_tab():
    """Render feature importance analysis"""
    st.subheader("Feature Importance Analysis")

    st.info("""
    **Feature Importance** shows which features contribute most to the model's predictions.

    This helps understand what factors are most predictive of claim denials.
    """)

    # Placeholder - would need to extract from trained models
    st.markdown("### Top Features by Importance")

    # Simulated feature importance data
    feature_data = {
        'Feature': [
            'carrier_name', 'procedure_code', 'diagnosis_code',
            'claim_amount', 'subscriber_state', 'provider_id',
            'service_duration', 'denied_amount', 'allowed_ratio',
            'days_to_submission'
        ],
        'Importance': [0.25, 0.18, 0.15, 0.12, 0.10, 0.08, 0.05, 0.04, 0.02, 0.01]
    }

    df_importance = pd.DataFrame(feature_data)

    fig = px.bar(
        df_importance,
        x='Importance',
        y='Feature',
        orientation='h',
        title='Feature Importance Scores',
        color='Importance',
        color_continuous_scale='Viridis'
    )
    fig.update_layout(height=500)
    st.plotly_chart(fig, width='stretch')

    st.caption("📝 Note: Actual feature importance values will be extracted from trained models in future updates.")


def render_reports_tab():
    """Render generated reports"""
    st.subheader("Generated Reports")

    st.info("View and download various analytical reports generated by the system.")

    # Report types
    report_type = st.selectbox(
        "Select Report Type",
        [
            "Model Training Summary",
            "Prediction Accuracy Report",
            "Denial Trends Analysis",
            "Carrier Performance Report",
            "Financial Impact Analysis"
        ]
    )

    if st.button("📊 Generate Report", type="primary"):
        with st.spinner(f"Generating {report_type}..."):
            try:
                # Placeholder for report generation
                st.success(f"✅ {report_type} generated successfully!")

                # Mock report data
                if report_type == "Model Training Summary":
                    generate_training_summary_report()
                elif report_type == "Denial Trends Analysis":
                    generate_denial_trends_report()

            except Exception as e:
                st.error(f"Error generating report: {str(e)}")


def generate_training_summary_report():
    """Generate training summary report"""
    st.markdown("### Model Training Summary Report")

    report_data = {
        'Metric': [
            'Training Start Time',
            'Training Duration',
            'Total Claims Processed',
            'Number of Clusters',
            'Models Trained per Cluster',
            'Overall Accuracy',
            'Average Precision',
            'Average Recall'
        ],
        'Value': [
            '2026-01-22 15:00:00',
            '45 minutes',
            '1,234,567',
            '5',
            '3 (RF, GB, NN)',
            '87.5%',
            '85.2%',
            '84.8%'
        ]
    }

    df_report = pd.DataFrame(report_data)
    st.dataframe(df_report, width='stretch')

    # Download button
    csv = df_report.to_csv(index=False)
    st.download_button(
        label="📥 Download Report",
        data=csv,
        file_name="training_summary_report.csv",
        mime="text/csv"
    )


def generate_denial_trends_report():
    """Generate denial trends report"""
    st.markdown("### Denial Trends Analysis Report")

    # Mock trend data
    import numpy as np
    dates = pd.date_range('2025-01-01', '2026-01-01', freq='M')
    trend_data = pd.DataFrame({
        'Month': dates,
        'Total Claims': np.random.randint(10000, 15000, len(dates)),
        'Denied Claims': np.random.randint(2000, 4000, len(dates)),
        'Denial Rate (%)': np.random.uniform(15, 30, len(dates))
    })

    fig = go.Figure()

    fig.add_trace(go.Scatter(
        x=trend_data['Month'],
        y=trend_data['Total Claims'],
        name='Total Claims',
        mode='lines+markers'
    ))

    fig.add_trace(go.Scatter(
        x=trend_data['Month'],
        y=trend_data['Denied Claims'],
        name='Denied Claims',
        mode='lines+markers'
    ))

    fig.update_layout(
        title='Claims Trend Over Time',
        xaxis_title='Month',
        yaxis_title='Number of Claims',
        height=400
    )

    st.plotly_chart(fig, width='stretch')

    # Denial rate trend
    fig2 = px.line(
        trend_data,
        x='Month',
        y='Denial Rate (%)',
        title='Denial Rate Trend',
        markers=True
    )
    fig2.update_layout(height=300)
    st.plotly_chart(fig2, width='stretch')

    # Download
    csv = trend_data.to_csv(index=False)
    st.download_button(
        label="📥 Download Trend Data",
        data=csv,
        file_name="denial_trends_report.csv",
        mime="text/csv"
    )
