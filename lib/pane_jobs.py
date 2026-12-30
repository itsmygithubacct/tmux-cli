"""Commands that the program in a pane has started and that still run.

A coding agent can sit with a still screen while a command it started, such as
``sleep 600`` or a build, runs in the background; it carries on when that
command ends. Such commands run in a process session of their own, apart from
the pane's. Helpers that live as long as the program normally stay in the
pane's session, so they do not count.

Reads ``/proc``, so this works on Linux only.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import NamedTuple

# Ignore commands younger than this. Status-line hooks and similar one-shot
# commands come and go all the time.
MIN_AGE_SEC = 1.0
_LABEL_MAX = 60


class _Proc(NamedTuple):
    pid: int
    ppid: int
    sid: int
    state: str
    start: int  # clock ticks since boot


def supported(proc: Path = Path("/proc")) -> bool:
    return (proc / "self" / "stat").exists()


def _parse_stat(text: str) -> _Proc:
    # The command name is in parentheses and may itself contain spaces or ')'.
    fields = text[text.rindex(")") + 2:].split()
    return _Proc(int(text.split(" ", 1)[0]), int(fields[1]), int(fields[3]),
                 fields[0], int(fields[19]))


def _read_all(proc: Path) -> dict[int, _Proc]:
    found = {}
    for entry in os.scandir(proc):
        if entry.name.isdigit():
            try:
                item = _parse_stat((proc / entry.name / "stat").read_text(
                    errors="replace"))
            except (OSError, ValueError, IndexError):
                continue  # it ended while we were looking
            found[item.pid] = item
    return found


def _label(proc: Path, pid: int) -> str:
    try:
        raw = (proc / str(pid) / "cmdline").read_bytes()
    except OSError:
        raw = b""
    text = raw.replace(b"\0", b" ").decode(errors="replace").strip()
    text = "".join(c if c.isprintable() else " " for c in text)
    text = text or f"pid {pid}"
    return text if len(text) <= _LABEL_MAX else text[:_LABEL_MAX - 1] + "…"


def running(pane_pid: int, proc: Path = Path("/proc")) -> list[str]:
    """Command lines of the commands started from the pane, innermost first.

    Only the innermost command of each chain is named: for ``bash -c 'sleep 9'``
    that is ``sleep 9``.
    """
    procs = _read_all(proc)
    if pane_pid not in procs:
        return []
    children: dict[int, list[_Proc]] = {}
    for item in procs.values():
        children.setdefault(item.ppid, []).append(item)
    uptime = float((proc / "uptime").read_text().split()[0])
    ticks = os.sysconf("SC_CLK_TCK")
    pane_sid = procs[pane_pid].sid

    labels = []
    stack = [(pane_pid, False)]
    while stack:
        pid, inside_job = stack.pop()
        live = [c for c in children.get(pid, []) if c.state not in "ZX"]
        for child in live:
            job = inside_job or (
                child.sid != pane_sid
                and uptime - child.start / ticks >= MIN_AGE_SEC)
            stack.append((child.pid, job))
        if inside_job and not live:
            labels.append(_label(proc, pid))
    return sorted(labels)
