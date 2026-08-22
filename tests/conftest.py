import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from logging_config import setup_logging
import logging

setup_logging(level=logging.DEBUG)
