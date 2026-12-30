"""Observe verbs: wait, watch.

``watch --json`` emits newline-delimited JSON (one event per line), **not**
the standard ``{ok, data}`` envelope. Streaming consumers find NDJSON much
easier to parse incrementally; the exception is documented in docs/tb.md.
"""

from __future__ import annotations

import argparse
import json
import time

from .. import output, pane_jobs, sessions
from ..errors import UsageError
from ._common import (
    nonnegative_float,
    positive_float,
    positive_int,
    require_target,
    wait_error,
)


def cmd_wait(args: argparse.Namespace) -> int:
    t = require_target(args.target)
    if args.jobs and not pane_jobs.supported():
        raise UsageError("--jobs needs /proc, which this system does not have")
    ok, err = sessions.wait_idle(
        t, idle_sec=args.idle, timeout_sec=args.timeout, jobs=args.jobs,
    )
    if not ok:
        raise wait_error(err)
    if args.json:
        output.emit_json({"idle_sec": args.idle})
    elif not args.quiet:
        print(f"idle for {args.idle}s")
    return 0


def cmd_watch(args: argparse.Namespace) -> int:
    t = require_target(args.target)
    # Compare captured content directly rather than its hash(): a hash
    # collision would silently swallow a change event.
    last_content = None
    try:
        while True:
            # Sleep at the top of the loop so that *every* iteration — including
            # the `continue` taken when capture fails but the session is still
            # alive — pays the poll interval. Sleeping only at the bottom let a
            # transient capture failure spin the loop at 100% CPU, hammering
            # tmux exactly when it's already struggling.
            time.sleep(args.interval)
            ok, content = sessions.capture_target(t, lines=args.lines)
            if not ok:
                # Session may have gone away.
                if not sessions.exists(t.session):
                    if args.json:
                        # NDJSON: one final event line, then exit 3.
                        print(json.dumps({
                            "t": time.time(), "target": str(t),
                            "event": "gone", "code": "ENOENT",
                        }), flush=True)
                    else:
                        print(f"[{_now_iso()}] session gone")
                    return 3
                continue
            if last_content is None:
                last_content = content
            elif content != last_content:
                last_content = content
                last_line = content.rstrip("\n").rsplit("\n", 1)[-1]
                if args.json:
                    print(json.dumps({
                        "t": time.time(),
                        "target": str(t),
                        "last_line": last_line,
                    }), flush=True)
                else:
                    print(f"[{_now_iso()}] {last_line}", flush=True)
    except KeyboardInterrupt:
        return 0


def _now_iso() -> str:
    return time.strftime("%H:%M:%S")


def register(sub, common) -> None:
    p = sub.add_parser("wait",
                       help="block until pane has been idle for N seconds",
                       parents=[common])
    p.add_argument("target")
    p.add_argument("--idle", type=positive_float, default=2.0,
                   help="seconds of silence required (default: 2)")
    p.add_argument("--timeout", type=nonnegative_float, default=0,
                   help="overall timeout (0 = no timeout)")
    p.add_argument("--jobs", action="store_true",
                   help="also wait for commands the pane's program started")
    p.set_defaults(func=cmd_wait)

    p = sub.add_parser("watch", help="stream activity events for a session",
                       parents=[common])
    p.add_argument("target")
    p.add_argument("--interval", type=positive_float, default=0.5)
    p.add_argument("-n", "--lines", type=positive_int, default=100)
    p.set_defaults(func=cmd_watch)
