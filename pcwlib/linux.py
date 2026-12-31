"""Linux: a Unix socket for the API, and /proc to find the processes."""

import contextlib
import errno
import fcntl
import os
import shlex
import signal
import socket
import stat
import struct
import subprocess
import sys
import time
from collections.abc import Generator
from pathlib import Path
from typing import Any, NoReturn

from pcwlib import Failure, Record

# The type check reads this file for Linux only.
assert sys.platform != "win32"

SOCKET_LIMIT = 107


# Files


def state_home() -> Path:
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")


def config_home() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")


@contextlib.contextmanager
def locked(path: Path) -> Generator[None]:
    with path.open("w") as file:
        fcntl.flock(file, fcntl.LOCK_EX)
        yield


def remove(path: Path) -> None:
    path.unlink(missing_ok=True)


# Ports and the API


def is_free(port: int) -> bool:
    """True if no program listens on the port, on any local address."""
    try:
        with socket.socket(socket.AF_INET6) as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            probe.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
            probe.bind(("::", port))

            return True
    except OSError as error:
        if error.errno == errno.EADDRINUSE:
            return False

    with socket.socket() as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind(("0.0.0.0", port))
            return True
        except OSError:
            return False


def api_ports(block: int) -> list[int]:
    """The ports that the API of a block needs. A Unix socket needs none."""
    return []


def create_endpoint(state: Path, instance: str, block: int) -> dict[str, Any]:
    path = socket_dir() / f"{instance}.sock"
    make_private(path.parent)
    if len(os.fsencode(path)) > SOCKET_LIMIT:
        raise Failure(f"the socket path is longer than {SOCKET_LIMIT} bytes: {path}")

    return {"socket": str(path)}


def client_settings(record: Record) -> dict[str, str]:
    return {"PC_SOCKET_PATH": record["endpoint"]["socket"]}


def socket_dir() -> Path:
    if runtime := os.environ.get("XDG_RUNTIME_DIR"):
        return Path(runtime) / "pcw"

    return Path(f"/tmp/pcw-{os.getuid()}")


def make_private(path: Path) -> None:
    path.mkdir(mode=0o700, exist_ok=True)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise Failure(f"{path} must be a directory that only this user can access")


# The daemon


def start(record: Record, command: list[str], env: dict[str, str], state: Path) -> None:
    """Start Process Compose in the background. Return when it answers."""
    # XDG_RUNTIME_DIR is empty after a new login, so check the directory each time.
    make_private(Path(record["endpoint"]["socket"]).parent)

    result = subprocess.run(
        [*command, "-D"],
        cwd=record["path"],
        env=env | {"PCW_INSTANCE": record["id"]},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
    )
    if result.returncode:
        reap(record)
        raise Failure(f"Process Compose did not start:\n{result.stderr.strip()}")


def daemon(record: Record) -> int | None:
    """The PID of the daemon that answers on the socket, or None."""
    with socket.socket(socket.AF_UNIX) as client:
        try:
            client.connect(record["endpoint"]["socket"])
        except OSError:
            return None

        peer = client.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))

        return struct.unpack("3i", peer)[0]


def is_running(record: Record) -> bool:
    return daemon(record) is not None


def is_abandoned(record: Record, state: Path) -> bool:
    """True if the worktree is gone, or if a new one replaced it at the same path."""
    try:
        now = os.stat(record["path"])
    except FileNotFoundError:
        return True

    pid = daemon(record)
    if pid is None:
        return False

    try:
        return not os.path.samestat(os.stat(f"/proc/{pid}/cwd"), now)
    except FileNotFoundError:
        return False


def leftovers(record: Record) -> list[int]:
    """Processes that descend from a daemon of this instance."""
    mark = f"PCW_INSTANCE={record['id']}".encode()
    found: list[int] = []

    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit() or int(entry.name) == os.getpid():
            continue

        # Other users' processes and processes that just ended cannot be read.
        with contextlib.suppress(OSError):
            if mark in (entry / "environ").read_bytes().split(b"\0"):
                found.append(int(entry.name))

    return found


def reap(record: Record) -> None:
    """Stop every process of the instance, also without a daemon."""
    pids: list[int] = []
    for number, patience in [(signal.SIGTERM, 5), (signal.SIGKILL, 5)]:
        deadline = time.monotonic() + patience
        pids = leftovers(record)

        for pid in pids:
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, number)

        while pids and time.monotonic() < deadline:
            time.sleep(0.05)
            pids = leftovers(record)

        if not pids:
            return

    raise Failure(f"these processes do not stop: {pids}")


def forget(record: Record, state: Path) -> None:
    """Delete the files that this module made for the instance."""
    remove(Path(record["endpoint"]["socket"]))


# Commands


def execute(command: list[str], env: dict[str, str]) -> NoReturn:
    """Replace pcw by the command."""
    try:
        os.execvpe(command[0], command, env)
    except OSError as error:
        raise Failure(f"{command[0]}: {error.strerror}") from error


def pane_command(script: Path, *args: str) -> str:
    """The text that runs pcw in the shell of a Herdr pane."""
    return shlex.join([str(script), *args])
