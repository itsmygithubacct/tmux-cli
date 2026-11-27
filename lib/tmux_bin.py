"""The one tmux argument prefix and the server registry reader.

``TB_SOCKET`` selects a private server. Unset, the prefix is ``["tmux"]`` and
every existing caller keeps the default server. A registry file is one JSON
object: ``label``, ``socket``, ``read_only``, and an optional ``attach``
command. A file whose socket is missing or is not a socket is skipped.
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
from pathlib import Path

from .errors import UsageError


def tmux_argv(*args: str) -> list[str]:
    """Return ``["tmux", ...]`` or ``["tmux", "-S", PATH, ...]``."""
    prefix = ["tmux"]
    socket = os.environ.get("TB_SOCKET", "")
    if socket:
        prefix.extend(("-S", socket))
    prefix.extend(args)
    return prefix


def validate_socket(path: str) -> str:
    """Accept an absolute path that is a socket or does not exist yet."""
    if not path or not os.path.isabs(path):
        raise UsageError("socket path must be absolute")
    try:
        info = os.stat(path)
    except FileNotFoundError:
        return path
    except OSError as exc:
        raise UsageError(f"socket path is not usable: {exc.strerror}") from exc
    if not stat.S_ISSOCK(info.st_mode):
        raise UsageError("socket path must be a socket or absent")
    return path


def default_socket_path() -> str:
    """The socket tmux uses when ``-S`` is not passed. Does not start a server."""
    base = os.environ.get("TMUX_TMPDIR") or "/tmp"
    return os.path.join(base, f"tmux-{os.getuid()}", "default")


def registry_dir() -> Path | None:
    base = os.environ.get("XDG_RUNTIME_DIR", "")
    if not base:
        candidate = f"/run/user/{os.getuid()}"
        if not os.path.isdir(candidate):
            return None
        base = candidate
    return Path(base) / "tmux-servers.d"


def registry_name(socket: str) -> str:
    return hashlib.sha256(socket.encode("utf-8")).hexdigest()[:16] + ".json"


def list_servers() -> list[dict]:
    """The default server, then every registry entry whose socket still exists."""
    default_path = default_socket_path()
    servers = [{
        "label": "default",
        "socket": default_path,
        "read_only": False,
        "attach": "",
        "default": True,
    }]
    directory = registry_dir()
    if directory is None or not directory.is_dir():
        return servers
    seen = {default_path}
    for path in sorted(directory.iterdir()):
        if not path.is_file() or path.suffix != ".json":
            continue
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(payload, dict):
            continue
        socket = payload.get("socket")
        label = payload.get("label")
        if not isinstance(socket, str) or not isinstance(label, str) or not label:
            continue
        if socket in seen:
            continue
        try:
            info = os.stat(socket)
        except OSError:
            continue
        if not stat.S_ISSOCK(info.st_mode):
            continue
        attach = payload.get("attach", "")
        if not isinstance(attach, str):
            attach = ""
        servers.append({
            "label": label,
            "socket": socket,
            "read_only": bool(payload.get("read_only", False)),
            "attach": attach,
            "default": False,
        })
        seen.add(socket)
    return servers
