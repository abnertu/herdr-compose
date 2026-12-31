# pyright: standard
"""An isolated home, a Git repo with the fixture project, and its worktrees."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PCW = ROOT / "pcw"
FIXTURE = ROOT / "tests" / "fixture"
WINDOWS = sys.platform == "win32"
# `exec` makes a service a direct child of the daemon. The shell cmd has no such command.
PYTHON = "python" if WINDOWS else "exec python3"
PRINT_ENVIRONMENT = "import os; print(*(f'{k}={v}' for k, v in os.environ.items()), sep='\\n')"


def wait_for(condition, timeout=20, message="the condition did not become true"):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = condition()
        if value:
            return value

        time.sleep(0.1)

    raise AssertionError(message)


def fetch(port):
    """The JSON answer of a fixture service, or None if nothing answers."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=2) as reply:
            return json.load(reply)
    except OSError:
        return None


def processes():
    """The parent PID and the name of each process on Windows, by PID."""
    query = "Get-CimInstance Win32_Process | Select-Object ProcessId, ParentProcessId, Name"
    command = ["powershell", "-NoProfile", "-Command", f"{query} | ConvertTo-Json"]
    found = json.loads(subprocess.run(command, capture_output=True, check=True, text=True).stdout)

    return {entry["ProcessId"]: (entry["ParentProcessId"], entry["Name"]) for entry in found}


def alive(pid):
    if WINDOWS:
        return pid in processes()

    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
    except FileNotFoundError:
        return False


class IsolatedCase(unittest.TestCase):
    def setUp(self):
        # A Unix socket path has a limit of 107 bytes, so the base must be short.
        self.base = Path(tempfile.mkdtemp(prefix="pcw-", dir=None if WINDOWS else "/tmp")).resolve()
        self.addCleanup(shutil.rmtree, self.base, ignore_errors=True)
        self.env = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith(("PC_", "PCW_", "HERDR_", "GIT_", "XDG_"))
        }
        for name, directory in {
            "HOME": "home",
            "XDG_STATE_HOME": "state",
            "XDG_CONFIG_HOME": "config",
            "XDG_RUNTIME_DIR": "run",
            "USERPROFILE": "home",
            "LOCALAPPDATA": "local",
        }.items():
            (self.base / directory).mkdir(mode=0o700, exist_ok=True)
            self.env[name] = str(self.base / directory)

        if not WINDOWS:
            self.env["SHELL"] = "/bin/bash"

        self.env.update(
            PCW_TEST_PYTHON=PYTHON,
            GIT_CONFIG_NOSYSTEM="1",
            GIT_AUTHOR_NAME="test",
            GIT_AUTHOR_EMAIL="test@example.invalid",
            GIT_COMMITTER_NAME="test",
            GIT_COMMITTER_EMAIL="test@example.invalid",
        )
        self.trees = []
        self.addCleanup(self.stop_all)

        self.repo = self.base / "repo"
        shutil.copytree(FIXTURE, self.repo)
        self.git("init", "-qb", "main")
        self.commit()

    def stop_all(self):
        for tree in self.trees:
            self.pcw("down", "--worktree", str(tree), cwd=self.base)

    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.repo, env=self.env, check=True, capture_output=True)

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-qm", "fixture")

    def compose(self, text):
        """Replace the project of the fixture. Call this before worktree()."""
        (self.repo / "process-compose.yaml").write_text('version: "0.5"\nprocesses:\n' + text)
        self.commit()

    def worktree(self, name):
        path = self.base / name
        self.trees.append(path)
        self.git("worktree", "add", "-qb", name, str(path))

        return path

    def start(self, *args, cwd):
        return subprocess.Popen(
            [sys.executable, PCW, *args] if WINDOWS else [PCW, *args],
            cwd=cwd,
            env=self.env,
            text=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )

    def finish(self, process, timeout=60):
        out, err = process.communicate(timeout=timeout)
        return subprocess.CompletedProcess(process.args, process.returncode, out, err)

    def pcw(self, *args, cwd):
        return self.finish(self.start(*args, cwd=cwd))

    def environment(self, cwd):
        """What `pcw run` prints for a command that shows its environment."""
        return self.pcw("run", "--", sys.executable, "-c", PRINT_ENVIRONMENT, cwd=cwd)

    def up(self, cwd):
        """Start the instance and return its ports."""
        result = self.pcw("up", "--timeout", "30", cwd=cwd)
        self.assertEqual(result.returncode, 0, result.stderr)

        return self.ports(result.stdout)

    def assert_released(self, ports):
        """The next worktree gets the block, so no record and no listener holds it."""
        result = self.environment(self.worktree("next"))
        self.assertEqual(self.ports(result.stdout), ports)

    def ports(self, text):
        lines = (line.partition("=") for line in text.splitlines())
        ports = {name: int(value) for name, _, value in lines if name.startswith("PCW_PORT_")}
        self.assertEqual(sorted(ports), [f"PCW_PORT_{n}" for n in range(10)], text)

        return [ports[f"PCW_PORT_{n}"] for n in range(10)]
