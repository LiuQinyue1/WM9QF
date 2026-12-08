"""Structured logging: emit only allow-listed fields, support cross-process rotation, and never log request bodies or exception contents."""

import contextvars
import errno
import json
import logging
import math
import os
import re
import stat
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

request_context = contextvars.ContextVar("campus_log_context", default=None)
_TOKEN = re.compile(r"[A-Za-z0-9_.:-]{1,100}\Z")
_CATEGORIES = {"application", "access", "audit", "security"}
_INTEGER = {"actor_id", "target_id", "audit_id", "status_code", "count", "no_shows", "expired_pending",
            "restored_users", "skipped", "created", "updated", "failed", "rows", "batch_size", "port"}
_LABEL = {"target_type", "action", "outcome", "error_code", "command", "method"}
_fallback_lock = threading.Lock()
_fallback_at = None


def logging_failure():
    """A failure must not expose the original `LogRecord`, nor should it cause a committed transaction to result in a 500 error."""
    global _fallback_at
    now = time.monotonic()
    with _fallback_lock:
        if _fallback_at is not None and now - _fallback_at < 60:
            return
        _fallback_at = now
    try:
        sys.stderr.write('{"event_name":"logging.write_failed","severity_text":"ERROR",'
                         '"body":"Log output unavailable; check disk space and permissions."}\n')
        sys.stderr.flush()
    except Exception:
        pass


def safe_attributes(values):
    result = {}
    for name, value in values.items():
        if name in _INTEGER and type(value) is int and 0 <= value <= 9223372036854775807:
            result[name] = value
        elif name in _LABEL and isinstance(value, str) and _TOKEN.fullmatch(value):
            result[name] = value
        elif name == "request_id" and isinstance(value, str) and re.fullmatch(r"[0-9a-f]{32}", value):
            result[name] = value
        elif name == "route" and isinstance(value, str) and len(value) <= 200:
            # Generated solely from the URL resolver's templates; the actual path provided by the user is never used.
            if re.fullmatch(r"[A-Za-z0-9_/:<>.\-]*", value):
                result[name] = value
        elif name == "duration_ms" and type(value) in {int, float} and math.isfinite(value) and value >= 0:
            result[name] = round(value, 3)
    return result


def capture_context():
    return safe_attributes(request_context.get() or {})


def emit_event(event_name, *, category="application", level=logging.INFO, context=None, exc_info=None, **attributes):
    """Use in-app event codes for `event_name`/`attributes`; do not pass arbitrary business text."""
    if not isinstance(event_name, str) or not _TOKEN.fullmatch(event_name):
        event_name = "application.event"
    category = category if category in _CATEGORIES else "application"
    fields = capture_context() if context is None else safe_attributes(context)
    # Explicitly setting this to `None` clears any captured identity—for instance, ensuring that a failed login attempt is not associated with the account previously logged into the browser.
    for name, value in attributes.items():
        if value is None:
            fields.pop(name, None)
    fields.update(safe_attributes(attributes))
    try:
        logging.getLogger("campus." + category).log(
            level, event_name, exc_info=exc_info,
            extra={"event_name": event_name, "category": category, "event_attributes": fields},
        )
    except Exception:
        logging_failure()


def safe_exception(info):
    if not info or not info[0]:
        return None
    kind = info[0].__name__
    frames, tb = [], info[2]
    # Avoid accessing exception `str()`, `cause`, local variables, or source code lines to prevent SQL queries or passwords from appearing in logs.
    while tb is not None:
        code = tb.tb_frame.f_code
        frames.append({"file": Path(code.co_filename).name[:100],
                       "function": code.co_name[:100], "line": tb.tb_lineno})
        tb = tb.tb_next
    return {"type": kind[:100], "frames": frames[-20:]}


class StructuredJsonFormatter(logging.Formatter):
    def __init__(self, environment="local"):
        super().__init__()
        self.environment = environment

    def format(self, record):
        event = getattr(record, "event_name", None)
        if not isinstance(event, str) or not _TOKEN.fullmatch(event):
            event = "security.framework" if record.name.startswith("django.security") else "framework.log"
        category = getattr(record, "category", "application")
        if record.name.startswith("django.security"):
            category = "security"
        stored = getattr(record, "event_attributes", None)
        # `emit_event` has frozen the event context; deferred submission callbacks cannot incorporate the identity of subsequent requests.
        request = getattr(record, "request", None)
        completed_context = getattr(request, "campus_log_context", None)
        attributes = (safe_attributes(stored) if isinstance(stored, dict) else
                      safe_attributes(completed_context) if isinstance(completed_context, dict) else capture_context())
        attributes.update({"category": category if category in _CATEGORIES else "application",
                           "logger": record.name[:100], "process_id": record.process})
        exception = safe_exception(record.exc_info)
        if exception:
            attributes["exception"] = exception
        severity = (21 if record.levelno >= 50 else 17 if record.levelno >= 40 else
                    13 if record.levelno >= 30 else 9 if record.levelno >= 20 else 5)
        data = {
            "schema_version": 1,
            "timestamp": datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            "severity_text": record.levelname, "severity_number": severity,
            "event_name": event, "body": event,
            "resource": {"service.name": "campus-booking", "deployment.environment": self.environment},
            "attributes": attributes,
        }
        # Do not render framework-level `message`, `args`, `request`, or `stack_info` fields, in order to prevent the accidental exposure of queries or credentials in third-party logs.
        return json.dumps(data, ensure_ascii=True, allow_nan=False, separators=(",", ":"))


class CategoryFilter(logging.Filter):
    def __init__(self, categories):
        super().__init__()
        self.categories = set(categories)

    def filter(self, record):
        category = getattr(record, "category", "application")
        if record.name.startswith("django.security"):
            category = "security"
        return category in self.categories


class SafeStreamHandler(logging.StreamHandler):
    def handleError(self, record):
        logging_failure()


class LockedRotatingFileHandler(logging.Handler):
    """Local file system: Thread locks and OS process locks are used for overwrite, rotation, and append operations; file handles are closed after each operation.

    There are upper limits on the number and size of retained files; in the event of disk errors or lock timeouts, the system falls back to issuing a warning to `stderr` (excluding the original record).
    NFS/SMB multi-host shared directories are not supported; for containerized deployments, use `stdout` along with the container logging driver.
    """
    def __init__(self, filename, max_bytes=10485760, backup_count=5, lock_timeout=0.5):
        super().__init__()
        self.filename = Path(filename).absolute()
        self.max_bytes = int(max_bytes)
        self.backup_count = int(backup_count)
        self.lock_timeout = float(lock_timeout)
        if self.max_bytes < 1 or self.backup_count < 1 or self.lock_timeout < 0:
            raise ValueError("Invalid log rotation limits.")
        self._check_path(self.filename.parent, directory=True)
        self.filename.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.lock_filename = self.filename.with_name(self.filename.name + ".lock")

    @staticmethod
    def _check_path(path, directory=False):
        """Links, Windows reparse points, and special files are disallowed; directories must remain exclusive to the service account."""
        for item in [path, *path.parents]:
            try:
                details = item.lstat()
            except FileNotFoundError:
                continue
            if stat.S_ISLNK(details.st_mode) or getattr(details, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                raise OSError("Log paths cannot contain links or reparse points.")
            expected_directory = directory or item != path
            if expected_directory and not stat.S_ISDIR(details.st_mode):
                raise OSError("Log parent must be a directory.")
            if not expected_directory and not stat.S_ISREG(details.st_mode):
                raise OSError("Log destination must be a regular file.")

    def _lock(self, stream):
        deadline = time.monotonic() + self.lock_timeout
        while True:
            try:
                if os.name == "nt":
                    import msvcrt
                    stream.seek(0)
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                return
            except OSError as error:
                if error.errno not in {errno.EACCES, errno.EAGAIN, errno.EDEADLK}:
                    raise
                if time.monotonic() >= deadline:
                    raise TimeoutError("Log lock timeout") from None
                time.sleep(0.01)

    @staticmethod
    def _unlock(stream):
        if os.name == "nt":
            import msvcrt
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream.fileno(), fcntl.LOCK_UN)

    def _rotate(self, length):
        self._check_path(self.filename)
        if not self.filename.exists() or self.filename.stat().st_size + length <= self.max_bytes:
            return
        for index in range(self.backup_count, 0, -1):
            destination = self.filename.with_name(self.filename.name + "." + str(index))
            source = self.filename if index == 1 else self.filename.with_name(self.filename.name + "." + str(index - 1))
            self._check_path(source)
            self._check_path(destination)
            if source.exists():
                os.replace(source, destination)

    def emit(self, record):
        try:
            encoded = (self.format(record) + "\n").encode("utf-8")
            if len(encoded) > 65536:
                raise ValueError("Log record exceeds size limit")
            self._check_path(self.lock_filename)
            flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
            with os.fdopen(os.open(self.lock_filename, flags, 0o600), "r+b", buffering=0) as lock:
                self._lock(lock)
                try:
                    self._rotate(len(encoded))
                    self._check_path(self.filename)
                    flags = os.O_CREAT | os.O_APPEND | os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
                    with os.fdopen(os.open(self.filename, flags, 0o600), "ab") as stream:
                        stream.write(encoded)
                        stream.flush()
                finally:
                    self._unlock(lock)
        except Exception:
            self.handleError(record)

    def handleError(self, record):
        logging_failure()


def make_logging_config(log_dir, level="INFO", to_file=True, max_bytes=10485760, backup_count=5, environment="local"):
    handlers = {"console": {"class": "booking.observability.SafeStreamHandler", "formatter": "json"}}
    if to_file:
        for name in ("application", "access", "audit", "error"):
            handlers[name] = {
                "class": "booking.observability.LockedRotatingFileHandler", "formatter": "json",
                "filename": str(Path(log_dir) / (name + ".jsonl")),
                "max_bytes": max_bytes, "backup_count": backup_count,
                **({"level": "ERROR"} if name == "error" else {"filters": [name]}),
            }
    return {
        "version": 1, "disable_existing_loggers": False,
        "formatters": {"json": {"()": "booking.observability.StructuredJsonFormatter", "environment": environment}},
        "filters": {"application": {"()": "booking.observability.CategoryFilter", "categories": ["application"]},
                    "access": {"()": "booking.observability.CategoryFilter", "categories": ["access"]},
                    "audit": {"()": "booking.observability.CategoryFilter", "categories": ["audit", "security"]}},
        "handlers": {**handlers, "discard": {"class": "logging.NullHandler"}},
        "root": {"handlers": list(handlers), "level": level},
        "loggers": {
            "campus": {"handlers": [], "level": level, "propagate": True},
            # Critical audit events will not be silently lost even if an operator raises the application log threshold.
            "campus.audit": {"handlers": [], "level": "INFO", "propagate": True},
            "campus.security": {"handlers": [], "level": "INFO", "propagate": True},
            "campus.access": {"handlers": [], "level": "INFO", "propagate": True},
            "django": {"handlers": [], "level": "INFO", "propagate": True},
            "django.server": {"handlers": ["discard"], "level": "CRITICAL", "propagate": False},
            "django.request": {"handlers": [], "level": "WARNING", "propagate": True},
            "django.security": {"handlers": [], "level": "WARNING", "propagate": True},
            "django.db.backends": {"handlers": [], "level": "WARNING", "propagate": True},
        },
    }
