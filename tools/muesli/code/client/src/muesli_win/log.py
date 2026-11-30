import logging
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path


def setup(home: Path) -> logging.Logger:
    home.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("muesli_win")
    logger.setLevel(logging.INFO)
    if not logger.handlers:
        h = RotatingFileHandler(home / "muesli.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")
        f = logging.Formatter("[%(asctime)sZ] %(threadName)s %(message)s", "%Y-%m-%dT%H:%M:%S")
        f.converter = time.gmtime
        h.setFormatter(f)
        logger.addHandler(h)
    return logger
