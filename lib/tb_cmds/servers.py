"""``tb servers`` lists the default server and the runtime registry."""

from __future__ import annotations

import argparse

from .. import output
from ..tmux_bin import list_servers


def cmd_servers(args: argparse.Namespace) -> int:
    servers = list_servers()
    if args.json:
        output.emit_json({"servers": servers})
        return 0
    if not servers:
        print("(none)")
        return 0
    if not args.no_header:
        print(f"{'LABEL':<24} {'RO':<3} SOCKET")
    for server in servers:
        flag = "yes" if server["read_only"] else "no"
        print(f"{server['label']:<24} {flag:<3} {server['socket']}")
    return 0


def register(sub, common) -> None:
    parser = sub.add_parser(
        "servers",
        help="list the default tmux server and registered servers",
        parents=[common],
    )
    parser.set_defaults(func=cmd_servers, needs_server=False)
