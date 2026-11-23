import logging
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path


def setup(home: Path) -> logging.Logger:
    home.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("voice_key_win")
    logger.setLevel(logging.INFO)
    if not logger.handlers:
        h = RotatingFileHandler(
            home / "voice-key.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8"
        )
        # UTC to match the server's log timestamps
        formatter = logging.Formatter("[%(asctime)sZ] %(message)s", "%Y-%m-%dT%H:%M:%S")
        formatter.converter = time.gmtime
        h.setFormatter(formatter)
        logger.addHandler(h)
    return logger
