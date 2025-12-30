"""
Cloud SQL Database Connection Manager with IAM Authentication
Per-request connection management (no singleton)
"""

from google.cloud.sql.connector import Connector
import sqlalchemy
from sqlalchemy import text
from google.oauth2 import service_account
from typing import Optional
import logging

# Setup logging
logger = logging.getLogger(__name__)


class CloudSQLConnection:
    """
    Cloud SQL connection manager with IAM authentication.
    Creates new connection pool per instance (no singleton).
    """
    
    def __init__(
        self,
        service_credentials: dict,
        instance_connection_name: str,
        database_name: str,
        pool_size: int = 5,  # Smaller pool since we close after each request
        max_overflow: int = 2,
        pool_timeout: int = 30,
        pool_recycle: int = 1800
    ):
        """
        Initialize Cloud SQL connection with optimized pooling.
        
        Args:
            service_credentials: GCP service account credentials dict
            instance_connection_name: Format "project:region:instance"
            database_name: Target database name
            pool_size: Number of permanent connections in pool (default: 5)
            max_overflow: Additional temporary connections (default: 2)
            pool_timeout: Seconds to wait for connection (default: 30)
            pool_recycle: Seconds before recycling connection (default: 1800)
        """
        self.service_credentials = service_credentials
        self.instance_connection_name = instance_connection_name
        self.database_name = database_name
        
        # Format IAM user (remove .gserviceaccount.com suffix)
        full_email = service_credentials["client_email"]
        self.iam_user = (
            full_email.replace(".gserviceaccount.com", "")
            if full_email.endswith(".gserviceaccount.com")
            else full_email
        )
        
        logger.info(f"🔧 Creating connection - DB: {database_name}, IAM user: {self.iam_user}")
        
        # Initialize Google Auth credentials
        self.credentials = service_account.Credentials.from_service_account_info(
            service_credentials,
            scopes=["https://www.googleapis.com/auth/cloud-platform"]
        )
        
        # Initialize Cloud SQL Connector with lazy refresh
        self.connector = Connector(
            credentials=self.credentials,
            refresh_strategy="lazy"  # Performance optimization
        )
        
        # Create optimized SQLAlchemy engine
        self.engine = sqlalchemy.create_engine(
            "postgresql+pg8000://",
            creator=self._get_connection,
            pool_size=pool_size,
            max_overflow=max_overflow,
            pool_timeout=pool_timeout,
            pool_recycle=pool_recycle,
            pool_pre_ping=True,  # Verify connections before use
            echo=False,
            pool_use_lifo=True,  # Use LIFO for better connection reuse
            connect_args={
                "application_name": "document_retriever"  # For monitoring
            }
        )
        
        logger.info(f"✅ Connection pool created for database: {database_name}")
    
    def _get_connection(self):
        """Create database connection using IAM authentication"""
        try:
            conn = self.connector.connect(
                self.instance_connection_name,
                "pg8000",
                user=self.iam_user,
                db=self.database_name,
                enable_iam_auth=True,
                ip_type="public"
            )
            return conn
        except Exception as e:
            logger.error(f"❌ Connection failed: {e}")
            raise
    
    def get_engine(self):
        """Get SQLAlchemy engine for executing queries"""
        return self.engine
    
    def execute_query(self, query: str, params: Optional[dict] = None):
        """
        Execute a SQL query with connection pooling.
        
        Args:
            query: SQL query string
            params: Query parameters dict
            
        Returns:
            Query result
        """
        with self.engine.connect() as conn:
            result = conn.execute(text(query), params or {})
            return result
    
    def close(self):
        """Close connector and dispose engine - call after each API request"""
        try:
            if hasattr(self, 'connector') and self.connector:
                self.connector.close()
                logger.info(f"🔒 Connector closed for: {self.database_name}")
            if hasattr(self, 'engine') and self.engine:
                self.engine.dispose()
                logger.info(f"🔒 Engine disposed for: {self.database_name}")
        except Exception as e:
            logger.error(f"❌ Error closing connections: {e}")
    
    def cleanup(self):
        """Alias for close() - for consistency with your existing code"""
        self.close()
    
    def __enter__(self):
        """Context manager entry"""
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        """Context manager exit - closes connections"""
        self.close()
        if exc_type:
            logger.error(f"Error in context: {exc_val}")
        return False


# ✅ NO SINGLETON - Create new connection for each request
def get_db_connection(
    service_credentials: dict,
    instance_connection_name: str,
    database_name: str,
    **kwargs
) -> CloudSQLConnection:
    """
    Create NEW database connection for each request.
    Caller is responsible for closing via cleanup() or context manager.
    
    Args:
        service_credentials: GCP service account credentials dict
        instance_connection_name: Format "project:region:instance"
        database_name: Target database name
        **kwargs: Additional arguments for CloudSQLConnection
        
    Returns:
        New CloudSQLConnection instance
    """
    return CloudSQLConnection(
        service_credentials,
        instance_connection_name,
        database_name,
        **kwargs
    )
