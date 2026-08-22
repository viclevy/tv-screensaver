"""Logging configuration helper for the tv-screensaver project.

Provides a simple setup function that routes INFO and below to stdout,
WARNING+ to stderr, and all messages to a rotating log file.
"""
import logging
import logging.handlers
import os
import sys

LOG_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "logs")
LOG_FILE = os.path.join(LOG_DIR, "tv-screensaver.log")


class _MaxLevelFilter(logging.Filter):
    def __init__(self, level):
        super().__init__()
        self._level = level

    def filter(self, record):
        return record.levelno <= self._level


def setup_logging(level=None):
    """Configure root logger handlers: INFO -> stdout, WARNING+ -> stderr,
    all -> rotating log file.

    Call this once from the top-level entrypoints (scripts or main)."""
    if level is None:
        level = getattr(logging, os.getenv("LOG_LEVEL", "INFO").upper(), logging.INFO)
    root = logging.getLogger()
    # remove existing handlers to make repeated calls idempotent
    for h in list(root.handlers):
        root.removeHandler(h)

    root.setLevel(logging.DEBUG)

    fmt = logging.Formatter("%(asctime)s %(levelname)-8s [%(name)s] %(message)s", "%Y-%m-%d %H:%M:%S")

    # stdout handler for INFO and below
    stdout_h = logging.StreamHandler(sys.stdout)
    stdout_h.setLevel(level)
    stdout_h.addFilter(_MaxLevelFilter(logging.INFO))
    stdout_h.setFormatter(fmt)
    root.addHandler(stdout_h)

    # stderr handler for WARNING and above
    stderr_h = logging.StreamHandler(sys.stderr)
    stderr_h.setLevel(logging.WARNING)
    stderr_h.setFormatter(fmt)
    root.addHandler(stderr_h)

    # rotating file handler — 5 MB per file, keep 3 backups
    os.makedirs(LOG_DIR, exist_ok=True)
    file_h = logging.handlers.RotatingFileHandler(
        LOG_FILE, maxBytes=5 * 1024 * 1024, backupCount=3,
    )
    file_h.setLevel(logging.DEBUG)
    file_h.setFormatter(fmt)
    root.addHandler(file_h)

    # prevent double logging in some environments
    root.propagate = False
