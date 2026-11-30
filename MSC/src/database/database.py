"""
Database connection and session management
"""
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, scoped_session
from sqlalchemy.pool import StaticPool
from contextlib import contextmanager
import logging

from config.config import DATABASE_CONFIG
from database.models import Base

logger = logging.getLogger(__name__)


class DatabaseManager:
    """Manages database connections and sessions"""

    def __init__(self, config=None):
        """
        Initialize database manager

        Args:
            config: Database configuration dictionary (optional)
        """
        self.config = config or DATABASE_CONFIG
        self.engine = None
        self.SessionFactory = None
        self._initialize_engine()

    def _initialize_engine(self):
        """Initialize database engine based on configuration"""
        db_type = self.config.get('type', 'sqlite')

        if db_type == 'sqlite':
            database_url = f"sqlite:///{self.config['database']}"
            # Use StaticPool for SQLite to handle concurrent access
            self.engine = create_engine(
                database_url,
                connect_args={'check_same_thread': False},
                poolclass=StaticPool,
                echo=self.config.get('echo', False)
            )
        elif db_type == 'postgresql':
            database_url = (
                f"postgresql://{self.config['username']}:{self.config['password']}"
                f"@{self.config['host']}:{self.config['port']}/{self.config['database']}"
            )
            self.engine = create_engine(
                database_url,
                pool_size=10,
                max_overflow=20,
                echo=self.config.get('echo', False)
            )
        elif db_type == 'mysql':
            database_url = (
                f"mysql+pymysql://{self.config['username']}:{self.config['password']}"
                f"@{self.config['host']}:{self.config['port']}/{self.config['database']}"
            )
            self.engine = create_engine(
                database_url,
                pool_size=10,
                max_overflow=20,
                echo=self.config.get('echo', False)
            )
        else:
            raise ValueError(f"Unsupported database type: {db_type}")

        # Create session factory
        self.SessionFactory = scoped_session(sessionmaker(bind=self.engine))

        logger.info(f"Database engine initialized: {db_type}")

    def create_tables(self):
        """Create all tables in the database"""
        try:
            Base.metadata.create_all(self.engine)
            logger.info("Database tables created successfully")
        except Exception as e:
            logger.error(f"Error creating database tables: {e}")
            raise

    def drop_tables(self):
        """Drop all tables in the database (use with caution!)"""
        try:
            Base.metadata.drop_all(self.engine)
            logger.info("Database tables dropped successfully")
        except Exception as e:
            logger.error(f"Error dropping database tables: {e}")
            raise

    def get_session(self):
        """
        Get a new database session

        Returns:
            SQLAlchemy session object
        """
        return self.SessionFactory()

    @contextmanager
    def session_scope(self):
        """
        Provide a transactional scope for database operations

        Usage:
            with db_manager.session_scope() as session:
                session.add(obj)
                # Automatically commits on exit, rolls back on exception
        """
        session = self.get_session()
        try:
            yield session
            session.commit()
        except Exception as e:
            session.rollback()
            logger.error(f"Database session error: {e}")
            raise
        finally:
            session.close()

    def close(self):
        """Close all database connections"""
        if self.SessionFactory:
            self.SessionFactory.remove()
        if self.engine:
            self.engine.dispose()
        logger.info("Database connections closed")


# Global database manager instance
db_manager = DatabaseManager()


def init_database():
    """Initialize database and create tables"""
    db_manager.create_tables()
    logger.info("Database initialized successfully")


def get_db_session():
    """
    Get a database session (for dependency injection)

    Returns:
        SQLAlchemy session
    """
    return db_manager.get_session()
