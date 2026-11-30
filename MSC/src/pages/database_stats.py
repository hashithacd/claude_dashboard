"""Database Statistics page"""
import streamlit as st
import pandas as pd
import plotly.express as px
from sqlalchemy import func
from database.database import db_manager
from database.models import Claim
import logging

logger = logging.getLogger(__name__)


def render():
    """Render the database statistics page"""
    st.markdown('<p class="main-header">💾 Database Statistics</p>', unsafe_allow_html=True)
    st.markdown('<p class="sub-header">Comprehensive database analytics and insights</p>', unsafe_allow_html=True)

    try:
        with db_manager.session_scope() as session:
            total_claims = session.query(Claim).count()

            if total_claims == 0:
                st.warning("No data in database. Upload data first in the Data Management page.")
                return

            # Overview metrics
            st.markdown("### Database Overview")

            col1, col2, col3, col4 = st.columns(4)

            with col1:
                st.metric("Total Claims", f"{total_claims:,}")

            with col2:
                unique_subs = session.query(Claim.subscriber_id).distinct().count()
                st.metric("Unique Subscribers", f"{unique_subs:,}")

            with col3:
                unique_carriers = session.query(Claim.carrier_name).distinct().count()
                st.metric("Insurance Carriers", f"{unique_carriers:,}")

            with col4:
                unique_providers = session.query(Claim.provider_id).distinct().count()
                st.metric("Healthcare Providers", f"{unique_providers:,}")

            st.markdown("---")

            # Denial statistics
            st.markdown("### Denial Statistics")

            denied = session.query(Claim).filter(Claim.denial_status == 'DENIED').count()
            paid = session.query(Claim).filter(Claim.denial_status == 'PAID').count()
            pending = total_claims - denied - paid

            denial_data = pd.DataFrame({
                'Status': ['Denied', 'Paid', 'Pending'],
                'Count': [denied, paid, pending],
                'Percentage': [
                    denied/total_claims*100 if total_claims > 0 else 0,
                    paid/total_claims*100 if total_claims > 0 else 0,
                    pending/total_claims*100 if total_claims > 0 else 0
                ]
            })

            col1, col2 = st.columns([1, 1])

            with col1:
                fig = px.pie(
                    denial_data,
                    values='Count',
                    names='Status',
                    title='Claims by Status',
                    color='Status',
                    color_discrete_map={
                        'Denied': '#ff4444',
                        'Paid': '#44ff44',
                        'Pending': '#ffaa44'
                    }
                )
                st.plotly_chart(fig, width='stretch')

            with col2:
                for _, row in denial_data.iterrows():
                    st.metric(
                        label=row['Status'],
                        value=f"{int(row['Count']):,}",
                        delta=f"{row['Percentage']:.1f}%"
                    )

            st.markdown("---")

            # Top denial categories
            st.markdown("### Top Denial Categories")

            category_query = session.query(
                Claim.denial_category,
                func.count(Claim.id).label('count')
            ).filter(
                Claim.denial_category.isnot(None)
            ).group_by(
                Claim.denial_category
            ).order_by(
                func.count(Claim.id).desc()
            ).limit(15)

            category_data = category_query.all()

            if category_data:
                df_cat = pd.DataFrame(category_data, columns=['Category', 'Count'])

                fig = px.bar(
                    df_cat,
                    x='Count',
                    y='Category',
                    orientation='h',
                    title='Top 15 Denial Categories',
                    color='Count',
                    color_continuous_scale='Reds'
                )
                fig.update_layout(height=500)
                st.plotly_chart(fig, width='stretch')

            st.markdown("---")

            # State distribution
            st.markdown("### Geographic Distribution")

            state_query = session.query(
                Claim.subscriber_state,
                func.count(Claim.id).label('count')
            ).filter(
                Claim.subscriber_state.isnot(None),
                Claim.subscriber_state != ''
            ).group_by(
                Claim.subscriber_state
            ).order_by(
                func.count(Claim.id).desc()
            ).limit(20)

            state_data = state_query.all()

            if state_data:
                df_states = pd.DataFrame(state_data, columns=['State', 'Count'])

                col1, col2 = st.columns(2)

                with col1:
                    fig = px.bar(
                        df_states.head(10),
                        x='State',
                        y='Count',
                        title='Top 10 States by Claim Volume',
                        color='Count',
                        color_continuous_scale='Blues'
                    )
                    st.plotly_chart(fig, width='stretch')

                with col2:
                    st.dataframe(df_states, width='stretch', height=400)

            st.markdown("---")

            # Financial statistics
            st.markdown("### Financial Statistics")

            total_claim_amt = session.query(
                func.sum(Claim.claim_amount)
            ).scalar() or 0

            total_allowed = session.query(
                func.sum(Claim.allowed_amount)
            ).filter(
                Claim.allowed_amount.isnot(None)
            ).scalar() or 0

            total_paid = session.query(
                func.sum(Claim.paid_amount)
            ).filter(
                Claim.paid_amount.isnot(None)
            ).scalar() or 0

            denied_amt = session.query(
                func.sum(Claim.claim_amount)
            ).filter(
                Claim.denial_status == 'DENIED'
            ).scalar() or 0

            col1, col2, col3, col4 = st.columns(4)

            with col1:
                st.metric("Total Claimed", f"${total_claim_amt:,.2f}")

            with col2:
                st.metric("Total Allowed", f"${total_allowed:,.2f}")

            with col3:
                st.metric("Total Paid", f"${total_paid:,.2f}")

            with col4:
                st.metric(
                    "Denied Amount",
                    f"${denied_amt:,.2f}",
                    delta=f"-{denied_amt/total_claim_amt*100:.1f}%" if total_claim_amt > 0 else None,
                    delta_color="inverse"
                )

            # Financial breakdown chart
            financial_data = pd.DataFrame({
                'Category': ['Total Claimed', 'Allowed', 'Paid', 'Denied'],
                'Amount': [total_claim_amt, total_allowed, total_paid, denied_amt]
            })

            fig = px.bar(
                financial_data,
                x='Category',
                y='Amount',
                title='Financial Breakdown',
                color='Category',
                color_discrete_sequence=px.colors.qualitative.Set2
            )
            fig.update_layout(height=400)
            st.plotly_chart(fig, width='stretch')

    except Exception as e:
        st.error(f"Error loading database statistics: {str(e)}")
        logger.error(f"Database stats error: {e}", exc_info=True)
