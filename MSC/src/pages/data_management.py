"""Data Management page - Upload, view, and manage data"""
import streamlit as st
import pandas as pd
from database import init_database, load_initial_data
from database.database import db_manager
from database.models import Claim
import logging

logger = logging.getLogger(__name__)


def render():
    """Render the data management page"""
    st.markdown('<p class="main-header">📊 Data Management</p>', unsafe_allow_html=True)
    st.markdown('<p class="sub-header">Upload, view, and manage your claims data</p>', unsafe_allow_html=True)

    tab1, tab2, tab3 = st.tabs(["📤 Upload Data", "👁️ View Data", "🗑️ Manage Data"])

    with tab1:
        render_upload_tab()

    with tab2:
        render_view_tab()

    with tab3:
        render_manage_tab()


def render_upload_tab():
    """Render the upload data tab"""
    st.subheader("Upload Claims Data")

    st.info("""
    **Supported Formats:** Excel (.xlsx, .xls) or CSV (.csv)

    **Required Columns:**
    - case_id or claim_id
    - client_key or subscriber_id
    - insurance_name or carrier_name
    - dos or service_date
    - action or denial_category
    - primary_dx or diagnosis_code
    """)

    col1, col2 = st.columns([2, 1])

    with col1:
        uploaded_file = st.file_uploader(
            "Choose a file",
            type=['csv', 'xlsx', 'xls'],
            help="Upload your claims data file"
        )

    with col2:
        initialize_db = st.checkbox(
            "Initialize Database",
            value=False,
            help="Check this to initialize/reset the database before loading data"
        )

    if uploaded_file is not None:
        try:
            # Preview data
            st.subheader("Data Preview")

            if uploaded_file.name.endswith('.csv'):
                df = pd.read_csv(uploaded_file)
            else:
                df = pd.read_excel(uploaded_file)

            st.write(f"**Rows:** {len(df):,} | **Columns:** {len(df.columns)}")
            st.dataframe(df.head(10), width='stretch')

            # Show column info
            st.subheader("Column Information")
            col_info = pd.DataFrame({
                'Column': df.columns,
                'Type': df.dtypes.astype(str),
                'Non-Null': df.count().values,
                'Null': df.isnull().sum().values
            })
            st.dataframe(col_info, width='stretch')

            # Load button
            st.markdown("---")
            col1, col2, col3 = st.columns([1, 1, 2])

            with col1:
                if st.button("🚀 Load Data", type="primary", width='stretch'):
                    with st.spinner("Loading data..."):
                        try:
                            # Save uploaded file temporarily
                            temp_path = f"temp_{uploaded_file.name}"
                            with open(temp_path, "wb") as f:
                                f.write(uploaded_file.getbuffer())

                            # Initialize database if requested
                            if initialize_db:
                                st.info("Initializing database...")
                                init_database()

                            # Load data
                            st.info("Loading data into database...")
                            count = load_initial_data(temp_path)

                            # Clean up
                            import os
                            os.remove(temp_path)

                            st.success(f"✅ Successfully loaded {count:,} claims into the database!")

                        except Exception as e:
                            st.error(f"❌ Error loading data: {str(e)}")
                            logger.error(f"Data load error: {e}", exc_info=True)

            with col2:
                if st.button("🔄 Reload Preview", width='stretch'):
                    st.rerun()

        except Exception as e:
            st.error(f"Error reading file: {str(e)}")
            logger.error(f"File read error: {e}", exc_info=True)


def render_view_tab():
    """Render the view data tab"""
    st.subheader("View Claims Data")

    try:
        with db_manager.session_scope() as session:
            total_claims = session.query(Claim).count()

            if total_claims == 0:
                st.warning("No data in database. Please upload data first.")
                return

            st.write(f"**Total Claims in Database:** {total_claims:,}")

            # Filters
            col1, col2, col3 = st.columns(3)

            with col1:
                # Get unique carriers
                carriers = session.query(Claim.carrier_name).distinct().all()
                carrier_list = ['All'] + sorted([c[0] for c in carriers if c[0]])
                selected_carrier = st.selectbox("Filter by Carrier", carrier_list)

            with col2:
                # Get unique denial categories
                categories = session.query(Claim.denial_category).distinct().all()
                category_list = ['All'] + sorted([c[0] for c in categories if c[0]])
                selected_category = st.selectbox("Filter by Denial Category", category_list)

            with col3:
                limit = st.number_input("Number of records to display", min_value=10, max_value=10000, value=100, step=10)

            # Build query
            query = session.query(Claim)

            if selected_carrier != 'All':
                query = query.filter(Claim.carrier_name == selected_carrier)

            if selected_category != 'All':
                query = query.filter(Claim.denial_category == selected_category)

            # Get data
            claims = query.limit(limit).all()

            if claims:
                # Convert to DataFrame
                data = []
                for claim in claims:
                    data.append({
                        'Claim ID': claim.claim_id,
                        'Subscriber ID': claim.subscriber_id,
                        'Carrier': claim.carrier_name,
                        'Provider': claim.provider_id,
                        'Service Date': claim.service_date,
                        'Claim Amount': claim.claim_amount,
                        'Denial Status': claim.denial_status,
                        'Denial Category': claim.denial_category,
                        'Denial Reason': claim.denial_reason
                    })

                df = pd.DataFrame(data)
                st.dataframe(df, width='stretch', height=400)

                # Download button
                csv = df.to_csv(index=False)
                st.download_button(
                    label="📥 Download as CSV",
                    data=csv,
                    file_name="claims_export.csv",
                    mime="text/csv"
                )
            else:
                st.info("No records match the selected filters.")

    except Exception as e:
        st.error(f"Error viewing data: {str(e)}")
        logger.error(f"View data error: {e}", exc_info=True)


def render_manage_tab():
    """Render the manage data tab"""
    st.subheader("Manage Database")

    st.warning("⚠️ **Warning:** These actions are irreversible!")

    col1, col2 = st.columns(2)

    with col1:
        st.markdown("### Clear Data")
        st.write("Remove all claims from the database while keeping the structure.")

        if st.button("🗑️ Clear All Claims", type="secondary"):
            if st.button("⚠️ Confirm Clear", type="primary"):
                try:
                    with db_manager.session_scope() as session:
                        deleted = session.query(Claim).delete()
                        session.commit()
                    st.success(f"✅ Cleared {deleted:,} claims from database")
                except Exception as e:
                    st.error(f"Error clearing data: {str(e)}")

    with col2:
        st.markdown("### Reset Database")
        st.write("Drop all tables and reinitialize the database structure.")

        if st.button("🔄 Reset Database", type="secondary"):
            if st.button("⚠️ Confirm Reset", type="primary"):
                try:
                    init_database()
                    st.success("✅ Database reset successfully")
                except Exception as e:
                    st.error(f"Error resetting database: {str(e)}")

    st.markdown("---")

    # Database statistics
    st.subheader("Database Statistics")

    try:
        with db_manager.session_scope() as session:
            stats = {
                "Total Claims": session.query(Claim).count(),
                "Unique Subscribers": session.query(Claim.subscriber_id).distinct().count(),
                "Unique Carriers": session.query(Claim.carrier_name).distinct().count(),
                "Unique Providers": session.query(Claim.provider_id).distinct().count(),
                "Unique Procedures": session.query(Claim.procedure_code).distinct().count(),
                "Unique Diagnoses": session.query(Claim.diagnosis_code).distinct().count(),
            }

            col1, col2, col3 = st.columns(3)
            cols = [col1, col2, col3]

            for idx, (key, value) in enumerate(stats.items()):
                with cols[idx % 3]:
                    st.metric(label=key, value=f"{value:,}")

    except Exception as e:
        st.error(f"Error loading statistics: {str(e)}")
