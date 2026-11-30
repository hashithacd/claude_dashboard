"""
Database models for Healthcare Claims System
Using SQLAlchemy ORM for database abstraction
"""
from sqlalchemy import Column, Integer, String, Float, Date, DateTime, Boolean, UniqueConstraint
from sqlalchemy.ext.declarative import declarative_base
from datetime import datetime

Base = declarative_base()


class Claim(Base):
    """Healthcare Claim record"""
    __tablename__ = 'claims'
    __table_args__ = (UniqueConstraint('client_id', 'claim_id', name='uq_client_claim'),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    client_id = Column(String(50), nullable=False, index=True, default='default')
    claim_id = Column(String(50), nullable=False, index=True)
    subscriber_id = Column(String(50), nullable=False, index=True)
    payer_id = Column(String(50), nullable=False, index=True)
    carrier_name = Column(String(100), nullable=False, index=True)
    provider_id = Column(String(50), nullable=False)

    # Service information
    procedure_code = Column(String(20), nullable=False)
    diagnosis_code = Column(String(20), nullable=False)
    place_of_service = Column(String(50))

    # Amounts
    claim_amount = Column(Float, nullable=False)
    allowed_amount = Column(Float)
    paid_amount = Column(Float)

    # Dates
    service_date = Column(Date, nullable=False)
    submission_date = Column(Date, nullable=False)
    processed_date = Column(Date)

    # Subscriber demographics
    subscriber_gender = Column(String(10))
    subscriber_age = Column(Integer)
    subscriber_state = Column(String(2))

    # Service details
    service_duration = Column(Integer)  # in days
    units = Column(Integer)
    days_to_process = Column(Integer)

    # Denial information
    denial_status = Column(String(20), index=True)  # 'PAID', 'DENIED', 'PENDING'
    denial_category = Column(String(50), index=True)
    denial_reason = Column(String(255))

    # Metadata
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class ClaimPrediction(Base):
    """Prediction results for claims"""
    __tablename__ = 'claim_predictions'

    id = Column(Integer, primary_key=True, autoincrement=True)
    client_id = Column(String(50), nullable=False, index=True, default='default')
    claim_id = Column(String(50), nullable=False, index=True)

    # Prediction details
    predicted_category = Column(String(50), nullable=False)
    confidence_score = Column(Float)
    model_version = Column(String(50))
    cluster_id = Column(Integer)

    # Prediction probabilities for all classes (stored as JSON string)
    prediction_probabilities = Column(String(500))

    # Feature importance (stored as JSON string)
    feature_importance = Column(String(1000))

    # Anomaly detection
    is_anomaly = Column(Boolean, default=False)
    anomaly_score = Column(Float)

    # Metadata
    prediction_date = Column(DateTime, default=datetime.utcnow)


class Carrier(Base):
    """Insurance Carrier/Payer information"""
    __tablename__ = 'carriers'

    id = Column(Integer, primary_key=True, autoincrement=True)
    client_id = Column(String(50), nullable=False, index=True, default='default')
    carrier_id = Column(String(50), nullable=False)
    carrier_name = Column(String(100), nullable=False)
    payer_id = Column(String(50), nullable=False)

    # Carrier characteristics
    avg_denial_rate = Column(Float)
    total_claims_processed = Column(Integer)
    cluster_id = Column(Integer, index=True)

    # Metadata
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class ClusterInfo(Base):
    """Cluster information for carrier grouping"""
    __tablename__ = 'clusters'

    id = Column(Integer, primary_key=True, autoincrement=True)
    client_id = Column(String(50), nullable=False, index=True, default='default')
    cluster_id = Column(Integer, nullable=False)
    cluster_name = Column(String(100))

    # Cluster characteristics
    n_carriers = Column(Integer)
    avg_denial_rate = Column(Float)
    dominant_denial_categories = Column(String(255))

    # Model information
    model_version = Column(String(50))
    silhouette_score = Column(Float)

    # Metadata
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class ModelMetadata(Base):
    """Metadata for trained models"""
    __tablename__ = 'model_metadata'

    id = Column(Integer, primary_key=True, autoincrement=True)
    client_id = Column(String(50), nullable=False, index=True, default='default')
    model_name = Column(String(100), nullable=False)
    model_type = Column(String(50), nullable=False)  # 'embedding', 'clustering', 'classification'
    model_version = Column(String(50), nullable=False)

    # Model performance
    accuracy = Column(Float)
    precision = Column(Float)
    recall = Column(Float)
    f1_score = Column(Float)

    # Model path
    model_path = Column(String(255))

    # Training information
    training_date = Column(DateTime, default=datetime.utcnow)
    training_samples = Column(Integer)
    cluster_id = Column(Integer)  # For cluster-specific models

    # Hyperparameters (stored as JSON string)
    hyperparameters = Column(String(1000))

    # Status
    is_active = Column(Boolean, default=True)

    # Metadata
    created_at = Column(DateTime, default=datetime.utcnow)


class DenialCategory(Base):
    """Denial category reference table"""
    __tablename__ = 'denial_categories'

    id = Column(Integer, primary_key=True, autoincrement=True)
    category_code = Column(String(50), unique=True, nullable=False)
    category_name = Column(String(100), nullable=False)
    category_description = Column(String(255))

    # Statistics
    frequency = Column(Integer, default=0)
    avg_claim_amount = Column(Float)

    # Metadata
    created_at = Column(DateTime, default=datetime.utcnow)
