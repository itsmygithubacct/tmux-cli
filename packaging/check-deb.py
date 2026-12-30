#!/usr/bin/env python3
"""check-deb.py DEB : the tmux-cli archive package has the copying layout."""

import subprocess
import sys
import tempfile
from pathlib import Path


def fail(message: str) -> None:
    print(f"check-deb: {message}", file=sys.stderr)
    raise SystemExit(1)


def main() -> None:
    if len(sys.argv) != 2:
        fail("usage: check-deb.py DEB")
    deb = Path(sys.argv[1])
    fields = subprocess.run(
        ["dpkg-deb", "-f", str(deb), "Package", "Version", "Architecture"],
        check=True, capture_output=True, text=True).stdout
    if "Package: tmux-cli\n" not in fields:
        fail(f"unexpected package fields:\n{fields}")
    if "Version: 0.7.9.10+packaging1\n" not in fields:
        fail(f"unexpected version:\n{fields}")
    if "Architecture: all\n" not in fields:
        fail(f"unexpected architecture:\n{fields}")
    with tempfile.TemporaryDirectory(prefix="tmux-cli-deb.") as raw:
        root = Path(raw)
        subprocess.run(["dpkg-deb", "-x", str(deb), str(root)], check=True)
        link = root / "usr/bin/tb"
        if not link.is_symlink() or link.readlink() != Path("../share/tmux-cli/tb.py"):
            fail(f"tb link is {link.readlink() if link.is_symlink() else 'missing'}")
        tree = root / "usr/share/tmux-cli"
        if not (tree / "lib/version.py").is_file():
            fail("library missing")
        if "__version__ = \"0.7.9.10\"" not in (tree / "lib/version.py").read_text():
            fail("library version differs")
        if not (tree / "bin/ttyd_wrap.sh").is_file():
            fail("ttyd wrapper missing")
        if (tree / "bin/update_tb.py").exists():
            fail("developer updater was packaged")
        if any(tree.rglob("__pycache__")):
            fail("bytecode was packaged")
        shown = subprocess.run(
            ["python3", str(link), "--version"],
            check=True, capture_output=True, text=True).stdout.strip()
        if shown != "tb 0.7.9.10":
            fail(f"version output is {shown!r}")
    print("check-deb: passed")


if __name__ == "__main__":
    main()
