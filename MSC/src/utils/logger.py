"""
Logging utilities
"""
import logging
import logging.config
from pathlib import Path
from datetime import datetime

from config.config import LOGGING_CONFIG, LOGS_DIR


def setup_logging(log_file: str = None):
    """
    Setup logging configuration

    Args:
        log_file: Optional log file name
    """
    # Create logs directory if it doesn't exist
    LOGS_DIR.mkdir(parents=True, exist_ok=True)

    # Update log file path if provided
    if log_file:
        log_path = LOGS_DIR / log_file
        LOGGING_CONFIG['handlers']['file']['filename'] = str(log_path)

    # Configure logging
    logging.config.dictConfig(LOGGING_CONFIG)

    logger = logging.getLogger(__name__)
    logger.info(f"Logging initialized. Log file: {LOGGING_CONFIG['handlers']['file']['filename']}")


def get_logger(name: str) -> logging.Logger:
    """
    Get a logger with the specified name

    Args:
        name: Logger name

    Returns:
        Logger instance
    """
    return logging.getLogger(name)


class LoggerMixin:
    """Mixin class to add logging capabilities to any class"""

    @property
    def logger(self):
        """Get logger for this class"""
        name = f"{self.__class__.__module__}.{self.__class__.__name__}"
        return logging.getLogger(name)
