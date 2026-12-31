# pyright: standard, reportOptionalSubscript=false
# `fetch` gives None for a service that does not answer. The TypeError of a subscript then fails the test.
import json
import os
import signal
import socket
import subprocess
import sys
import time
import unittest
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from tests.support import PYTHON, WINDOWS, IsolatedCase, alive, fetch, processes, wait_for

SLEEP = f"{PYTHON} -c 'import time; time.sleep(300)'"
if WINDOWS:
    SLEEP = "ping -n 300 127.0.0.1"

# Process Compose stops a service after some failed probes. This one then exits 0.
NEVER_READY = f"""\
  stuck:
    command: "{SLEEP if WINDOWS else "trap 'exit 0' TERM; while :; do sleep 0.1; done"}"
    readiness_probe:
      exec:
        command: "exit 1"
      period_seconds: 1
"""


# This one stays in the state "Running, not ready".
SLOW = f"""\
  slow:
    command: "{SLEEP}"
    readiness_probe:
      exec:
        command: "exit 1"
      period_seconds: 1
      failure_threshold: 1000
"""


class ParallelWorktrees(IsolatedCase):
    def test_each_worktree_has_its_own_services(self):
        trees = [self.worktree("a"), self.worktree("b")]
        results = [self.finish(p) for p in [self.start("up", cwd=tree) for tree in trees]]
        for tree, result in zip(trees, results, strict=True):
            self.assertEqual(result.returncode, 0, result.stderr)
            ports = self.ports(result.stdout)
            for port, service in zip(ports, ["frontend", "backend"], strict=False):
                answer = fetch(port)
                self.assertEqual((answer["service"], answer["worktree"]), (service, str(tree)))


class Allocation(IsolatedCase):
    def test_blocks_are_disjoint_and_free(self):
        first = self.ports(self.environment(self.repo).stdout)
        held = socket.create_server(("127.0.0.1", first[0] + 13))
        self.addCleanup(held.close)

        trees = [self.base / "many" / str(n) for n in range(200)]
        for tree in trees:
            (tree / ".git").mkdir(parents=True)
            (tree / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
            (tree / ".git" / "objects").mkdir()
            (tree / ".git" / "refs").mkdir()

        with ThreadPoolExecutor(20) as pool:
            results = list(pool.map(self.environment, trees))

        ports = list(first)
        for result in results:
            self.assertEqual(result.returncode, 0, result.stderr)
            ports += self.ports(result.stdout)

        self.assertEqual(len(ports), len(set(ports)))
        self.assertNotIn(first[0] + 13, ports)


class ConcurrentUp(IsolatedCase):
    def test_all_calls_share_one_instance(self):
        tree = self.worktree("a")
        results = [self.finish(p) for p in [self.start("up", cwd=tree) for _ in range(8)]]
        for result in results:
            self.assertEqual(result.returncode, 0, result.stderr)

        self.assertEqual(len({result.stdout for result in results}), 1)

        self.assertEqual(len(self.daemons(tree)), 1)

    def daemons(self, tree):
        if WINDOWS:
            return [pid for pid, (_, name) in processes().items() if name == "process-compose.exe"]

        return [
            entry.name
            for entry in Path("/proc").iterdir()
            if entry.name.isdigit() and self.is_daemon_of(entry, tree)
        ]

    def is_daemon_of(self, entry, tree):
        try:
            command = (entry / "cmdline").read_bytes()
            return b"process-compose" in command.split(b"\0")[0] and os.readlink(entry / "cwd") == str(tree)
        except OSError:
            return False


class RepeatedUp(IsolatedCase):
    def test_a_second_up_changes_nothing(self):
        tree = self.worktree("a")
        ports = self.up(tree)
        before = [fetch(port) for port in ports[:2]]
        self.assertEqual(self.up(tree), ports)
        self.assertEqual([fetch(port) for port in ports[:2]], before)


class RestartIsolation(IsolatedCase):
    def test_a_restart_affects_one_worktree(self):
        a, b = self.worktree("a"), self.worktree("b")
        port_a, port_b = self.up(a)[1], self.up(b)[1]
        old_a, old_b = fetch(port_a)["pid"], fetch(port_b)["pid"]
        result = self.pcw("pc", "process", "restart", "backend", cwd=a)
        self.assertEqual(result.returncode, 0, result.stderr)
        wait_for(lambda: (fetch(port_a) or {"pid": old_a})["pid"] != old_a)
        self.assertEqual(fetch(port_b)["pid"], old_b)


class NotReady(IsolatedCase):
    def test_a_timeout_names_the_service(self):
        self.compose(NEVER_READY)
        start = time.monotonic()
        result = self.pcw("up", "--timeout", "5", cwd=self.worktree("a"))
        self.assertLess(time.monotonic() - start, 15)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("stuck", result.stderr)

    def test_a_failed_process_ends_the_wait(self):
        self.compose('  crash:\n    command: "exit 3"\n')
        start = time.monotonic()
        result = self.pcw("up", "--timeout", "40", cwd=self.worktree("a"))
        self.assertLess(time.monotonic() - start, 15)
        self.assertRegex(result.stderr, "crash.*3")

    def test_a_missing_project_takes_no_ports(self):
        (self.repo / "process-compose.yaml").unlink()
        self.commit()
        free = self.ports(self.environment(self.repo).stdout)
        self.pcw("down", cwd=self.repo)
        result = self.pcw("up", cwd=self.worktree("a"))
        self.assertIn("process-compose.yaml", result.stderr)
        self.assert_released(free)


class ProbeRequired(IsolatedCase):
    def test_a_running_service_needs_a_probe(self):
        self.compose('  once:\n    command: "exit 0"\n')
        self.up(self.worktree("ok"))

        self.compose('  once:\n    command: "exit 0"\n  blind:\n    command: "' + SLEEP + '"\n')
        result = self.pcw("up", "--timeout", "5", cwd=self.worktree("a"))
        self.assertNotEqual(result.returncode, 0)
        self.assertRegex(result.stderr, r"blind.*no readiness probe")
        self.assertNotIn("once", result.stderr)


class DownDuringWait(IsolatedCase):
    def test_down_ends_a_waiting_up(self):
        self.compose(SLOW)
        tree = self.worktree("a")
        waiting = self.start("up", "--timeout", "50", cwd=tree)
        wait_for(lambda: "Running" in self.pcw("pc", "process", "list", "-o", "json", cwd=tree).stdout)
        start = time.monotonic()
        self.assertEqual(self.pcw("down", cwd=tree).returncode, 0)
        self.assertLess(time.monotonic() - start, 15)
        self.assertNotEqual(self.finish(waiting, timeout=10).returncode, 0)


class RunEnvironment(IsolatedCase):
    def test_a_command_gets_the_ports_and_returns_its_status(self):
        tree = self.worktree("a")
        self.up(tree)
        (tree / "sub").mkdir()
        script = (
            "import os, sys, urllib.request as request\n"
            "print(request.urlopen(f'http://127.0.0.1:{os.environ[\"PCW_PORT_1\"]}/').read().decode())\n"
            "sys.exit(7)"
        )
        result = self.pcw("run", "--", sys.executable, "-c", script, cwd=tree / "sub")
        self.assertEqual(json.loads(result.stdout)["worktree"], str(tree))
        self.assertEqual(result.returncode, 7)


class Down(IsolatedCase):
    def test_down_leaves_nothing(self):
        tree = self.worktree("a")
        ports = self.up(tree)
        pids = [fetch(port)["pid"] for port in ports[:2]]
        result = self.pcw("down", cwd=tree)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([pid for pid in pids if alive(pid)], [])
        self.assert_released(ports)


class StaleInstance(IsolatedCase):
    """The daemon was killed, so nothing stopped its services in the usual way."""

    def kill_daemon(self, tree):
        """Kill only the daemon. Return the ports and the PIDs of the services."""
        ports = self.up(tree)
        pids = [fetch(port)["pid"] for port in ports[:2]]

        if WINDOWS:
            self.kill(self.ancestor(pids[1], "process-compose.exe"))
            return ports, pids

        stat = Path(f"/proc/{pids[1]}/stat").read_text()
        self.kill(int(stat.rsplit(")", 1)[1].split()[1]))
        time.sleep(0.5)
        self.assertEqual([pid for pid in pids if alive(pid)], pids)

        return ports, pids

    def kill(self, pid):
        # On Windows, each signal except the console events ends the process at once.
        os.kill(pid, signal.SIGTERM if sys.platform == "win32" else signal.SIGKILL)

    def ancestor(self, pid, name):
        table = processes()
        while table[pid][1] != name:
            pid = table[pid][0]

        return pid

    def test_up_replaces_the_old_services(self):
        tree = self.worktree("a")
        ports, old = self.kill_daemon(tree)
        self.assertEqual(self.up(tree), ports)
        self.assertEqual([pid for pid in old if alive(pid)], [])

    def test_down_stops_the_old_services(self):
        tree = self.worktree("a")
        _, old = self.kill_daemon(tree)
        self.assertEqual(self.pcw("down", cwd=tree).returncode, 0)
        self.assertEqual([pid for pid in old if alive(pid)], [])

    @unittest.skipUnless(WINDOWS, "only Windows has a supervisor")
    def test_no_service_survives_the_supervisor(self):
        tree = self.worktree("a")
        ports = self.up(tree)
        old = [fetch(port)["pid"] for port in ports[:2]]
        daemon = self.ancestor(old[0], "process-compose.exe")
        self.kill(processes()[daemon][0])
        wait_for(lambda: not {*old, daemon} & processes().keys())
        self.assertEqual(self.up(tree), ports)


@unittest.skipUnless(WINDOWS, "Linux uses a Unix socket")
class ApiAccess(IsolatedCase):
    def test_the_api_needs_the_token_and_listens_on_loopback(self):
        tree = self.worktree("a")
        self.up(tree)
        port = self.api_port(tree)

        with self.assertRaises(urllib.error.HTTPError) as refusal:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/processes", timeout=5)

        refusal.exception.close()
        self.assertEqual(refusal.exception.code, 401)

        table = subprocess.run(["netstat", "-ano"], capture_output=True, text=True).stdout
        rows = [line.split() for line in table.splitlines() if "LISTENING" in line]
        listeners = [row[1] for row in rows if row[1].endswith(f":{port}")]
        self.assertEqual(listeners, [f"127.0.0.1:{port}"])

    def test_a_taken_api_port_is_skipped_or_named(self):
        tree = self.worktree("a")
        port = self.api_port(tree)
        with socket.create_server(("127.0.0.1", port)):
            result = self.pcw("up", cwd=tree)
            self.assertEqual(result.returncode, 1)
            self.assertIn(f"another program uses the API port {port}", result.stderr)

            self.pcw("down", cwd=tree)
            self.assertNotEqual(self.api_port(tree), port)

        self.up(tree)

    def api_port(self, tree):
        lines = (line.partition("=") for line in self.environment(tree).stdout.splitlines())
        return int({name: value for name, _, value in lines}["PC_PORT_NUM"])


@unittest.skipUnless(WINDOWS, "Linux finds programs without pcw")
class ProgramLookup(IsolatedCase):
    def test_run_finds_a_batch_file(self):
        (self.base / "tool.cmd").write_text("@exit /b 7\n")
        self.env["PATH"] = f"{self.base};{self.env['PATH']}"
        self.assertEqual(self.pcw("run", "--", "tool", cwd=self.repo).returncode, 7)
        self.pcw("down", cwd=self.repo)

    def test_up_names_a_missing_process_compose(self):
        directories = self.env["PATH"].split(";")
        self.env["PATH"] = ";".join(
            path for path in directories if not (Path(path) / "process-compose.exe").exists()
        )
        result = self.pcw("up", cwd=self.worktree("a"))
        self.assertEqual(result.stderr.strip(), "pcw: process-compose: not found")


def remove_worktree(case, tree):
    """Remove a worktree while its services run.

    Windows keeps the empty directory, because the services use it, and Git fails.
    """
    if WINDOWS:
        with case.assertRaises(subprocess.CalledProcessError):
            case.git("worktree", "remove", "--force", str(tree))
    else:
        case.git("worktree", "remove", "--force", str(tree))


class RecreatedWorktree(IsolatedCase):
    def test_up_does_not_use_the_services_of_the_old_worktree(self):
        tree = self.worktree("a")
        old = [fetch(port)["pid"] for port in self.up(tree)[:2]]
        remove_worktree(self, tree)
        self.git("worktree", "add", str(tree), "a")
        port = self.up(tree)[1]
        self.assertEqual(fetch(port)["worktree"], str(tree))
        self.assertEqual([pid for pid in old if alive(pid)], [])


@unittest.skipIf(WINDOWS, "Windows uses a TCP port")
class SocketDirectory(IsolatedCase):
    def test_a_shared_directory_is_refused_for_a_known_worktree(self):
        tree = self.worktree("a")
        self.assertEqual(self.pcw("run", "--", "true", cwd=tree).returncode, 0)
        (self.base / "run" / "pcw").chmod(0o777)
        result = self.pcw("up", "--timeout", "10", cwd=tree)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("only this user", result.stderr)


class Prune(IsolatedCase):
    def test_prune_stops_only_removed_worktrees(self):
        gone, kept = self.worktree("gone"), self.worktree("kept")
        gone_ports, kept_port = self.up(gone), self.up(kept)[1]
        remove_worktree(self, gone)
        result = self.pcw("prune", cwd=self.base)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIsNone(fetch(gone_ports[1]))
        self.assertIsNotNone(fetch(kept_port))
        self.assert_released(gone_ports)
        if WINDOWS:
            gone.rmdir()
