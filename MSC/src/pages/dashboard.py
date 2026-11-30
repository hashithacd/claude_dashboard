"""Dashboard page - Overview of the system"""
import streamlit as st
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from sqlalchemy import func
from database.database import db_manager
from database.models import Claim
import logging

logger = logging.getLogger(__name__)


def render():
    """Render the dashboard page"""
    st.markdown('<p class="main-header">📊 Dashboard</p>', unsafe_allow_html=True)
    st.markdown('<p class="sub-header">System Overview and Key Metrics</p>', unsafe_allow_html=True)

    try:
        with db_manager.session_scope() as session:
            # Get key metrics
            total_claims = session.query(Claim).count()
            denied_claims = session.query(Claim).filter(
                Claim.denial_status == 'DENIED'
            ).count()
            paid_claims = session.query(Claim).filter(
                Claim.denial_status == 'PAID'
            ).count()

            # Metrics row
            col1, col2, col3, col4 = st.columns(4)

            with col1:
                st.metric(
                    label="Total Claims",
                    value=f"{total_claims:,}",
                    delta=None
                )

            with col2:
                denial_rate = (denied_claims / total_claims * 100) if total_claims > 0 else 0
                st.metric(
                    label="Denied Claims",
                    value=f"{denied_claims:,}",
                    delta=f"{denial_rate:.1f}%"
                )

            with col3:
                paid_rate = (paid_claims / total_claims * 100) if total_claims > 0 else 0
                st.metric(
                    label="Paid Claims",
                    value=f"{paid_claims:,}",
                    delta=f"{paid_rate:.1f}%"
                )

            with col4:
                unique_carriers = session.query(Claim.carrier_name).distinct().count()
                st.metric(
                    label="Insurance Carriers",
                    value=f"{unique_carriers:,}",
                    delta=None
                )

            st.markdown("---")

            # Charts row
            col1, col2 = st.columns(2)

            with col1:
                st.subheader("Denial Categories Distribution")

                # Get denial category counts
                category_query = session.query(
                    Claim.denial_category,
                    func.count(Claim.id).label('count')
                ).filter(
                    Claim.denial_category.isnot(None)
                ).group_by(
                    Claim.denial_category
                ).order_by(
                    func.count(Claim.id).desc()
                ).limit(10)

                category_data = category_query.all()

                if category_data:
                    df_categories = pd.DataFrame(category_data, columns=['Category', 'Count'])

                    fig = px.bar(
                        df_categories,
                        x='Count',
                        y='Category',
                        orientation='h',
                        title='Top 10 Denial Categories',
                        color='Count',
                        color_continuous_scale='Blues'
                    )
                    fig.update_layout(height=400)
                    st.plotly_chart(fig, width='stretch')
                else:
                    st.info("No denial category data available")

            with col2:
                st.subheader("Top Insurance Carriers")

                # Get carrier counts
                carrier_query = session.query(
                    Claim.carrier_name,
                    func.count(Claim.id).label('count')
                ).group_by(
                    Claim.carrier_name
                ).order_by(
                    func.count(Claim.id).desc()
                ).limit(10)

                carrier_data = carrier_query.all()

                if carrier_data:
                    df_carriers = pd.DataFrame(carrier_data, columns=['Carrier', 'Count'])

                    fig = px.pie(
                        df_carriers,
                        values='Count',
                        names='Carrier',
                        title='Top 10 Carriers by Claim Volume'
                    )
                    fig.update_layout(height=400)
                    st.plotly_chart(fig, width='stretch')
                else:
                    st.info("No carrier data available")

            st.markdown("---")

            # Claim amounts
            st.subheader("Financial Overview")

            col1, col2, col3 = st.columns(3)

            # Total claim amount
            total_amount = session.query(
                func.sum(Claim.claim_amount)
            ).scalar() or 0

            with col1:
                st.metric(
                    label="Total Claim Amount",
                    value=f"${total_amount:,.2f}"
                )

            # Average claim amount
            avg_amount = session.query(
                func.avg(Claim.claim_amount)
            ).scalar() or 0

            with col2:
                st.metric(
                    label="Average Claim Amount",
                    value=f"${avg_amount:,.2f}"
                )

            # Total denied amount
            denied_amount = session.query(
                func.sum(Claim.claim_amount)
            ).filter(
                Claim.denial_status == 'DENIED'
            ).scalar() or 0

            with col3:
                st.metric(
                    label="Total Denied Amount",
                    value=f"${denied_amount:,.2f}",
                    delta=f"-${denied_amount:,.2f}" if denied_amount > 0 else None,
                    delta_color="inverse"
                )

    except Exception as e:
        st.error(f"Error loading dashboard data: {str(e)}")
        logger.error(f"Dashboard error: {e}", exc_info=True)
