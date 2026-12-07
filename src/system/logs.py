"""Logging to the console, or without one to a size-capped rotating file."""
import logging
import os
import sys
from logging.handlers import RotatingFileHandler

from system.runtime import app_dir


# Off by default so the log never becomes a record of your mail.
DEBUG = "--debug" in sys.argv
log = logging.getLogger("otp_watcher")


def log_path():
    # A function, not a constant: app_dir() creates the folder, which must wait
    # until main() has moved the old one over.
    return os.path.join(app_dir(), "otp_watcher.log")


class _StreamToLogger:
    """File-like shim sending print() and tracebacks to the log, a line per record."""
    def __init__(self, logger, level):
        self.logger = logger
        self.level = level
        self._buf = ""

    def write(self, msg):
        self._buf += msg
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            if line:
                self.logger.log(self.level, line)

    def flush(self):
        if self._buf:
            self.logger.log(self.level, self._buf)
            self._buf = ""

    def isatty(self):
        return False


def setup_logging():
    """Without a console, log to a rotating file in app_dir() that stays under ~4 MB."""
    try:
        interactive = sys.stdout is not None and sys.stdout.isatty()
    except Exception:
        interactive = False
    log.setLevel(logging.DEBUG if DEBUG else logging.INFO)
    if interactive:
        if not log.handlers:
            log.addHandler(logging.StreamHandler(sys.stdout))
        return
    if not log.handlers:  # avoid duplicate handlers if called twice
        # 1 MB per file, 3 old files kept -> at most ~4 MB on disk, ever.
        handler = RotatingFileHandler(
            log_path(), maxBytes=1_000_000, backupCount=3, encoding="utf-8")
        handler.setFormatter(
            logging.Formatter("%(asctime)s %(message)s", "%Y-%m-%d %H:%M:%S"))
        log.addHandler(handler)

    sys.stdout = _StreamToLogger(log, logging.INFO)
    sys.stderr = _StreamToLogger(log, logging.ERROR)
    print("--- watcher started ---")
