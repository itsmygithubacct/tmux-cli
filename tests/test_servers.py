"""Private-socket server selection and the runtime registry."""

import json
import os
import socket
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import tb  # noqa: E402
from lib.tmux_bin import list_servers, tmux_argv, validate_socket  # noqa: E402
from lib.errors import UsageError  # noqa: E402


class PrefixTests(unittest.TestCase):
    def test_default_prefix_is_unchanged(self):
        env = os.environ.pop("TB_SOCKET", None)
        try:
            self.assertEqual(tmux_argv("list-sessions"), ["tmux", "list-sessions"])
        finally:
            if env is not None:
                os.environ["TB_SOCKET"] = env

    def test_socket_is_inserted_once(self):
        os.environ["TB_SOCKET"] = "/tmp/tb-test.sock"
        try:
            self.assertEqual(
                tmux_argv("list-sessions"),
                ["tmux", "-S", "/tmp/tb-test.sock", "list-sessions"],
            )
        finally:
            del os.environ["TB_SOCKET"]


class ValidateTests(unittest.TestCase):
    def test_relative_path_is_refused(self):
        with self.assertRaises(UsageError):
            validate_socket("tmux.sock")

    def test_regular_file_is_refused(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "not-a-socket"
            path.write_text("nope")
            with self.assertRaises(UsageError):
                validate_socket(str(path))

    def test_absent_path_is_accepted(self):
        with tempfile.TemporaryDirectory() as temp:
            path = str(Path(temp) / "missing.sock")
            self.assertEqual(validate_socket(path), path)

    def test_socket_is_accepted(self):
        with tempfile.TemporaryDirectory() as temp:
            path = str(Path(temp) / "real.sock")
            server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            try:
                server.bind(path)
                self.assertEqual(validate_socket(path), path)
                self.assertTrue(stat.S_ISSOCK(os.stat(path).st_mode))
            finally:
                server.close()


class RegistryTests(unittest.TestCase):
    def test_stale_entry_is_skipped_and_live_ones_are_listed(self):
        with tempfile.TemporaryDirectory() as temp:
            runtime = Path(temp) / "run"
            runtime.mkdir()
            live_a = Path(temp) / "a.sock"
            live_b = Path(temp) / "b.sock"
            gone = Path(temp) / "gone.sock"
            for path in (live_a, live_b):
                server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                server.bind(str(path))
                server.close()
            directory = runtime / "tmux-servers.d"
            directory.mkdir()
            regular = Path(temp) / "regular"
            regular.write_text("file")
            rows = [
                ("a.json", {"label": "alpha", "socket": str(live_a), "read_only": False}),
                ("b.json", {"label": "beta", "socket": str(live_b), "read_only": True}),
                ("gone.json", {"label": "gone", "socket": str(gone), "read_only": False}),
                ("file.json", {"label": "file", "socket": str(regular), "read_only": False}),
            ]
            for name, payload in rows:
                (directory / name).write_text(json.dumps(payload))
            env = os.environ.get("XDG_RUNTIME_DIR")
            os.environ["XDG_RUNTIME_DIR"] = str(runtime)
            try:
                servers = list_servers()
            finally:
                if env is None:
                    os.environ.pop("XDG_RUNTIME_DIR", None)
                else:
                    os.environ["XDG_RUNTIME_DIR"] = env
            labels = [item["label"] for item in servers]
            self.assertEqual(labels[0], "default")
            self.assertEqual(labels[1:], ["alpha", "beta"])
            self.assertTrue(servers[2]["read_only"])
            self.assertEqual(len(servers), 3)


class CommandTests(unittest.TestCase):
    def test_flag_refuses_a_regular_file(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "plain"
            path.write_text("nope")
            rc = tb.main(["--socket", str(path), "servers", "--json"])
            self.assertEqual(rc, 2)

    def test_two_private_servers_stay_separate(self):
        if not subprocess.call(["tmux", "-V"], stdout=subprocess.DEVNULL) == 0:
            self.skipTest("tmux is not installed")
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            runtime = root / "run"
            runtime.mkdir()
            conf = root / "tmux.conf"
            conf.write_text("set -g status off\n")
            sock_a = root / "a.sock"
            sock_b = root / "b.sock"
            servers = []
            for sock, name in ((sock_a, "alpha"), (sock_b, "beta")):
                server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                server.bind(str(sock))
                server.close()
                os.unlink(sock)
                subprocess.run(
                    ["tmux", "-S", str(sock), "-f", str(conf),
                     "new-session", "-d", "-s", name],
                    check=True,
                )
                servers.append(sock)
            directory = runtime / "tmux-servers.d"
            directory.mkdir()
            for label, sock in (("one", sock_a), ("two", sock_b)):
                (directory / f"{label}.json").write_text(json.dumps({
                    "label": label,
                    "socket": str(sock),
                    "read_only": False,
                }))
            env = os.environ.copy()
            env["XDG_RUNTIME_DIR"] = str(runtime)
            env.pop("TB_SOCKET", None)
            try:
                listed = subprocess.run(
                    [sys.executable, str(Path(__file__).resolve().parent.parent / "tb.py"),
                     "--json", "servers"],
                    check=True, capture_output=True, text=True, env=env,
                )
                payload = json.loads(listed.stdout)
                labels = [item["label"] for item in payload["data"]["servers"]]
                self.assertEqual(labels, ["default", "one", "two"])
                seen = subprocess.run(
                    [sys.executable, str(Path(__file__).resolve().parent.parent / "tb.py"),
                     "--socket", str(sock_a), "ls"],
                    check=True, capture_output=True, text=True, env=env,
                )
                self.assertIn("alpha", seen.stdout)
                self.assertNotIn("beta", seen.stdout)
            finally:
                for sock in servers:
                    subprocess.run(
                        ["tmux", "-S", str(sock), "kill-server"],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    )


if __name__ == "__main__":
    unittest.main()
