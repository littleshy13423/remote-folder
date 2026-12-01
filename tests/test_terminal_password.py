from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from app.terminal import command_args, prepare_mac_launch


class TerminalPasswordTests(unittest.TestCase):
    def test_posix_ssh_does_not_use_the_windows_null_device(self):
        session = {"host": "example.test", "username": "user", "port": 22, "auth": "password"}
        with patch("app.terminal.get_home", return_value=Path("/tmp/remote-folder-home")):
            argv = command_args(session, "/data", auto_password=True)
        expected = "GlobalKnownHostsFile=NUL" if os.name == "nt" else "GlobalKnownHostsFile=/dev/null"
        self.assertIn(expected, argv)

    def test_mac_launcher_keeps_the_password_out_of_the_command(self):
        if not shutil.which("expect"):
            self.skipTest("expect is not installed")
        password = "s3cret-token"
        command, _directory = prepare_mac_launch(["ssh", "user@example.test"], password)
        self.assertNotIn(password, command)
        launcher = Path(command.split("'")[1])
        directory = launcher.parent
        self.addCleanup(shutil.rmtree, directory, True)
        self.assertNotIn(password, (directory / "login.exp").read_text(encoding="utf-8"))
        self.assertNotIn(password, (directory / "launch.sh").read_text(encoding="utf-8"))
        self.assertEqual((directory / "secret").read_text(encoding="utf-8"), password)

    @unittest.skipUnless(sys.platform == "darwin", "macOS expect login")
    def test_mac_expect_answers_keyboard_interactive_password(self):
        import paramiko

        class Auth(paramiko.ServerInterface):
            def __init__(self):
                self.password = None

            def get_allowed_auths(self, username):
                return "keyboard-interactive"

            def check_auth_interactive(self, username, submethods):
                return paramiko.InteractiveQuery("", "", ("Password: ", False))

            def check_auth_interactive_response(self, responses):
                self.password = responses[0] if responses else None
                if self.password == "s3cret-token":
                    return paramiko.AUTH_SUCCESSFUL
                return paramiko.AUTH_FAILED

            def check_channel_request(self, kind, chanid):
                return paramiko.OPEN_SUCCEEDED

            def check_channel_exec_request(self, channel, command):
                channel.send(b"ready\n")
                channel.send_exit_status(0)
                return True

            def check_channel_pty_request(self, channel, term, width, height, pixelwidth, pixelheight, modes):
                return True

        host_key = paramiko.RSAKey.generate(2048)
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        sock.listen(1)
        port = sock.getsockname()[1]
        auth = Auth()

        def serve():
            client, _ = sock.accept()
            transport = paramiko.Transport(client)
            transport.add_server_key(host_key)
            try:
                transport.start_server(server=auth)
            except Exception:
                transport.close()
                return
            channel = transport.accept(8)
            if channel is not None:
                channel.recv(1024)
                channel.close()
            transport.close()

        threading.Thread(target=serve, daemon=True).start()
        self.addCleanup(sock.close)
        command, _directory = prepare_mac_launch(
            [
                "ssh",
                "-tt",
                "-p",
                str(port),
                "-o",
                "UserKnownHostsFile=/dev/null",
                "-o",
                "GlobalKnownHostsFile=/dev/null",
                "-o",
                "StrictHostKeyChecking=no",
                "-o",
                "PubkeyAuthentication=no",
                "-o",
                "PreferredAuthentications=keyboard-interactive",
                "-o",
                "NumberOfPasswordPrompts=1",
                "user@127.0.0.1",
                "true",
            ],
            "s3cret-token",
        )
        output = tempfile.TemporaryFile()
        self.addCleanup(output.close)
        completed = subprocess.run(
            ["script", "-q", "/dev/null", "sh", "-c", command.removeprefix("exec ")],
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=subprocess.STDOUT,
            timeout=20,
            check=False,
        )
        output.seek(0)
        text = output.read().decode("utf-8", "replace")
        self.assertEqual(auth.password, "s3cret-token", text)
        self.assertNotIn("s3cret-token", text)
        self.assertEqual(completed.returncode, 0, text)
