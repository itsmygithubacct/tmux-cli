"""Shared helpers for ``tb`` subcommand modules.

Lives in its own module so ``tb_cmds/__init__.py`` can import submodules at
the top of the file instead of after the helper definitions (avoiding the
forward-declaration smell where submodules imported from their own package's
__init__).
"""

from __future__ import annotations

import argparse
import math

from .. import sessions, targeting
from ..errors import SessionNotFound, TBError, Timeout, TmuxFailed, UsageError
from ..targeting import Target


def parse_target(expr: str) -> Target:
    """Parse a target expression, mapping ValueError → UsageError."""
    try:
        return targeting.parse(expr)
    except ValueError as e:
        raise UsageError(str(e))


def require_target(expr: str) -> Target:
    """Parse + validate existence. Standard preamble for target-taking verbs.

    Raises ``UsageError`` for malformed expressions and ``SessionNotFound``
    when the session doesn't exist — both map to stable exit codes.
    """
    t = parse_target(expr)
    if not sessions.exists(t.session):
        raise SessionNotFound(f"no such session: {t.session}")
    return t


def wait_error(err: str, prefix: str = "") -> TBError:
    """Map a ``sessions.wait_idle`` failure message to its typed error."""
    if err.startswith("no such session"):
        return SessionNotFound(prefix + err)
    if err.startswith("timed out after"):
        return Timeout(prefix + err)
    return TmuxFailed(prefix + err)


def positive_int(value: str) -> int:
    parsed = int(value)
    if parsed <= 0:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return parsed


def nonnegative_int(value: str) -> int:
    parsed = int(value)
    if parsed < 0:
        raise argparse.ArgumentTypeError("must be a non-negative integer")
    return parsed


def positive_float(value: str) -> float:
    parsed = float(value)
    if not math.isfinite(parsed) or parsed <= 0:
        raise argparse.ArgumentTypeError("must be a finite positive number")
    return parsed


def nonnegative_float(value: str) -> float:
    parsed = float(value)
    if not math.isfinite(parsed) or parsed < 0:
        raise argparse.ArgumentTypeError(
            "must be a finite non-negative number",
        )
    return parsed
