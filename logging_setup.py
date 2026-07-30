"""
Centralised logging configuration.
Call setup_logging() once at program start.
"""
import logging
import sys


def setup_logging(level: int = logging.INFO):
    """Configure root logger with a clean, timestamped format."""
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter(
        fmt="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
        datefmt="%H:%M:%S"
    ))
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level)