"""Logging and console UI helpers backed by cmon-logging and Rich."""

from __future__ import annotations

import logging
import re
import uuid
from enum import Enum
from pathlib import Path
from typing import Any

from rich.console import Console

try:
    from cmon_logging import (
        Logger as _CmonLogger,
        check_trace_status as _cmon_check_trace_status,
        create_logger as _create_cmon_logger,
        new_trace_id as _cmon_new_trace_id,
    )

    _HAS_CMON_LOGGING = True
except ImportError:
    _CmonLogger = None  # type: ignore[assignment,misc]
    _cmon_check_trace_status = None  # type: ignore[assignment]
    _create_cmon_logger = None  # type: ignore[assignment]
    _cmon_new_trace_id = None  # type: ignore[assignment]
    _HAS_CMON_LOGGING = False

_console = Console()
_stdlib_logger = logging.getLogger("simon_distrolocs")
_logger: Any = None

_LEVEL_ALIASES: dict[str, str] = {
    "TRACE": "TRACE",
    "DEBUG": "DEBUG",
    "INFO": "INFO",
    "SUCCESS": "SUCCESS",
    "WARN": "WARN",
    "WARNING": "WARN",
    "ERROR": "ERROR",
    "CRITICAL": "ERROR",
}


class LogStatus(Enum):
    """Log severity levels for post-clone script verification."""

    SUCCESS = "success"
    WARNING = "warning"
    ERROR = "error"


def _get_logger() -> Any:
    global _logger
    if _logger is None and _HAS_CMON_LOGGING and _create_cmon_logger is not None:
        _logger = _create_cmon_logger(name="simon-distrolocs", console=False)
    return _logger


def clog(level: str, message: str, fields: dict[str, Any] | None = None) -> None:
    """Write an operational log line via cmon-logging (or stdlib logging fallback)."""
    normalized = _LEVEL_ALIASES.get(level.strip().upper(), "INFO")
    logger = _get_logger()
    if logger is not None:
        logger.clog(normalized, message, fields)
        return
    stdlib_level = {
        "TRACE": logging.DEBUG,
        "DEBUG": logging.DEBUG,
        "INFO": logging.INFO,
        "SUCCESS": logging.INFO,
        "WARN": logging.WARNING,
        "ERROR": logging.ERROR,
    }.get(normalized, logging.INFO)
    _stdlib_logger.log(stdlib_level, message)


def cprint(level: str, message: str) -> None:
    """Write Rich-formatted UI output to stdout without writing a log file entry."""
    _ = level
    _console.print(message)


def new_trace_id() -> str:
    """Generate a monotonic ULID trace ID via cmon-logging (or UUID hex fallback)."""
    if _HAS_CMON_LOGGING and _cmon_new_trace_id is not None:
        return _cmon_new_trace_id()
    return uuid.uuid4().hex


def _parse_log_level(line: str) -> LogStatus:
    parts = line.split("|")
    if len(parts) >= 2:
        level_str = parts[1].strip().upper()
        if level_str in ("ERROR", "CRITICAL"):
            return LogStatus.ERROR
        if level_str in ("WARN", "WARNING"):
            return LogStatus.WARNING
    return LogStatus.SUCCESS


def check_script_status(script_path: str, trace_id: str) -> LogStatus:
    """Verify post-clone script status by scanning `<script_dir>/_clog/*.log` for `cmon_trace`."""
    clog_dir = Path(script_path).parent / "_clog"
    if not clog_dir.exists():
        raise ValueError(f"No _clog directory found at {clog_dir.parent}")

    if _HAS_CMON_LOGGING and _cmon_check_trace_status is not None:
        status = _cmon_check_trace_status(str(clog_dir), trace_id)
        if status is None:
            raise ValueError(f"No logs found with trace_id={trace_id}")
        if status == "ERROR":
            return LogStatus.ERROR
        if status == "WARN":
            return LogStatus.WARNING
        return LogStatus.SUCCESS

    trace_pattern = re.compile(rf"\| cmon_trace={re.escape(trace_id)}$")
    highest: LogStatus | None = None
    found_any = False

    for log_file in clog_dir.glob("*.log"):
        try:
            with open(log_file, "r", encoding="utf-8", errors="replace") as fh:
                for raw_line in fh:
                    line = raw_line.rstrip("\r\n")
                    if not trace_pattern.search(line):
                        continue
                    found_any = True
                    status = _parse_log_level(line)
                    if status == LogStatus.ERROR:
                        return LogStatus.ERROR
                    if status == LogStatus.WARNING:
                        highest = LogStatus.WARNING
                    elif highest is None:
                        highest = LogStatus.SUCCESS
        except OSError:
            continue

    if not found_any:
        raise ValueError(f"No logs found with trace_id={trace_id}")

    return highest if highest is not None else LogStatus.SUCCESS
