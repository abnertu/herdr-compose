# pyright: standard, reportOptionalSubscript=false
# `fetch` gives None for a service that does not answer. The TypeError of a subscript then fails the test.
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

from tests.support import PCW, ROOT, WINDOWS, IsolatedCase, alive, fetch, processes, wait_for


class PluginCase(IsolatedCase):
    def setUp(self):
        super().setUp()
        # On Linux, panes run login shells, which can reset PATH.
        (self.base / "home" / ".bash_profile").write_text(f"export PATH='{self.env['PATH']}'\n")
        server = subprocess.Popen(
            ["herdr", "server"],
            cwd=self.base,
            env=self.env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self.addCleanup(server.wait, 10)
        self.addCleanup(server.terminate)
        wait_for(lambda: self.herdr("workspace", "list", check=False).returncode == 0)
        self.herdr("plugin", "link", str(ROOT))
        self.herdr("workspace", "create", "--cwd", str(self.repo))

    def herdr(self, *args, check=True):
        result = subprocess.run(
            ["herdr", *args], cwd=self.base, env=self.env, capture_output=True, encoding="utf-8", timeout=20
        )
        if check:
            self.assertEqual(result.returncode, 0, result.stderr + result.stdout)

        return result

    def create(self, branch, *options):
        """Create a worktree. Return its workspace ID, pane ID and path."""
        out = self.herdr("worktree", "create", "--cwd", str(self.repo), "--branch", branch, *options)
        result = json.loads(out.stdout)["result"]
        path = Path(result["worktree"]["path"]).resolve()
        self.trees.append(path)

        return result["workspace"]["workspace_id"], result["root_pane"]["pane_id"], path

    def wait_for_command(self, event):
        """Wait until the plugin command for the event succeeded."""

        def finished():
            logs = json.loads(self.herdr("plugin", "log", "list").stdout)["result"]["logs"]
            ended = [log for log in logs if log.get("event") == event and log.get("finished_unix_ms")]
            for log in ended:
                self.assertEqual(log["exit_code"], 0, log)

            return ended

        wait_for(finished, message=f"no {event} hook finished")

    def backend(self, tree):
        """The answer of the backend of a worktree, without starting anything."""
        if self.pcw("pc", "process", "list", cwd=tree).returncode:
            return None

        return fetch(self.ports(self.environment(tree).stdout)[1])


class Autostart(PluginCase):
    def test_services_start_with_the_worktree(self):
        self.git("config", "pcw.autostart", "true")
        _, _, tree = self.create("a")
        self.assertEqual(wait_for(lambda: self.backend(tree))["worktree"], str(tree))

    def test_nothing_starts_without_the_setting(self):
        self.create("a")
        self.wait_for_command("worktree.created")
        tabs = json.loads(self.herdr("tab", "list").stdout)["result"]["tabs"]
        self.assertNotIn("services", [tab["label"] for tab in tabs])


@unittest.skipIf(WINDOWS, "Windows cannot remove a worktree while its services run")
class RemoveCleansUp(PluginCase):
    def test_services_stop_with_the_worktree(self):
        workspace, _, tree = self.create("a")
        ports = self.up(tree)
        pids = [fetch(port)["pid"] for port in ports[:2]]
        self.herdr("worktree", "remove", "--workspace", workspace, "--force")
        self.wait_for_command("worktree.removed")
        self.assertEqual([pid for pid in pids if alive(pid)], [])
        self.assert_released(ports)


@unittest.skipUnless(WINDOWS, "RemoveCleansUp covers this on Linux")
class RemoveReleasesPorts(PluginCase):
    def test_the_ports_of_a_worktree_without_services_are_free_again(self):
        workspace, _, tree = self.create("a")
        ports = self.ports(self.environment(tree).stdout)
        self.herdr("worktree", "remove", "--workspace", workspace, "--force")
        self.wait_for_command("worktree.removed")
        self.assert_released(ports)


class OutlivesPane(PluginCase):
    def test_services_survive_the_pane_that_started_them(self):
        _, _, tree = self.create("a")
        tab = json.loads(self.herdr("tab", "create", "--cwd", str(tree)).stdout)["result"]
        pane = tab["root_pane"]["pane_id"]
        self.herdr("pane", "run", pane, self.script())
        wait_for((self.base / "ready").exists, timeout=40)
        before = self.backend(tree)
        self.herdr("pane", "close", pane)
        shell = int((self.base / "shell").read_text(encoding="utf-8-sig"))
        wait_for(lambda: not alive(shell))
        self.assertEqual(self.backend(tree), before)

    def script(self):
        """Commands for the shell of the pane that write its PID and start the services."""
        shell, ready = self.base / "shell", self.base / "ready"
        if WINDOWS:
            up = f"& '{sys.executable}' '{PCW}' up"
            return f"$PID | Out-File -Encoding utf8 '{shell}'; {up}; New-Item '{ready}'"

        return f"echo $$ > {shell}; {PCW} up; touch {ready}"


class DevTab(PluginCase):
    def processes(self, tree):
        """The command lines of the processes that run in the worktree."""
        found = []
        for entry in Path("/proc").iterdir():
            try:
                if entry.name.isdigit() and os.readlink(entry / "cwd") == str(tree):
                    found.append((entry / "cmdline").read_bytes().decode().split("\0")[:-1])
            except OSError:
                pass

        return [[Path(command[0]).name, *command[1:]] for command in found if command]

    def test_the_tab_shows_neovim_and_the_services(self):
        _, _, tree = self.create("a", "--focus")
        action = "dev-windows" if WINDOWS else "dev"
        self.herdr("plugin", "action", "invoke", action, "--plugin", "herdr-compose")
        if WINDOWS:
            wait_for(lambda: self.backend(tree), timeout=40)
            self.assertIn("nvim.exe", [name for _, name in processes().values()])
        else:
            wait_for(lambda: ["process-compose", "attach"] in self.processes(tree))
            self.assertIsNotNone(self.backend(tree))
            self.assertIn("nvim", [command[0] for command in self.processes(tree)])

        tabs = json.loads(self.herdr("tab", "list").stdout)["result"]["tabs"]
        tab = next(tab["tab_id"] for tab in tabs if tab["label"] == "dev")
        panes = json.loads(self.herdr("pane", "list").stdout)["result"]["panes"]
        panes = [pane["pane_id"] for pane in panes if pane["tab_id"] == tab]
        self.assertEqual(len(panes), 2)
        wait_for(
            lambda: any("backend" in self.herdr("pane", "read", pane).stdout for pane in panes),
            message="no pane shows the services",
        )
