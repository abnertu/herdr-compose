"""Windows: a loopback port with a token for the API, and a job for the processes."""

import contextlib
import errno
import hashlib
import msvcrt
import os
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

from pcwlib import Failure, job

FIRST_API_PORT = 27000
START_TIMEOUT = 30


# Files


def state_home():
    return Path(os.environ["LOCALAPPDATA"])


def config_home():
    return Path(os.environ.get("XDG_CONFIG_HOME") or os.environ["LOCALAPPDATA"])


@contextlib.contextmanager
def locked(path):
    with path.open("w") as file:
        while True:
            # LK_LOCK gives up after 10 seconds.
            with contextlib.suppress(OSError):
                msvcrt.locking(file.fileno(), msvcrt.LK_LOCK, 1)
                break

        try:
            yield
        finally:
            file.seek(0)
            msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1)


def remove(path):
    """Delete a file. A process that just ended can hold it for a moment."""
    deadline = time.monotonic() + 5
    while True:
        try:
            path.unlink(missing_ok=True)
            return
        except PermissionError:
            if time.monotonic() >= deadline:
                raise

        time.sleep(0.05)


# Ports and the API


def is_free(port):
    """True if no program listens on the port, on any local address."""
    with socket.socket(socket.AF_INET6) as probe:
        # SO_REUSEADDR would let the bind succeed over a live listener.
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        probe.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        try:
            probe.bind(("::", port))
            return True
        except OSError:
            return False


def api_ports(block):
    """The ports that the API of a block needs, outside the ports of the project."""
    return [FIRST_API_PORT + block]


def create_endpoint(state, instance, block):
    # Other users of the host can reach a loopback port, so the API needs a token.
    token = state / f"{instance}.token"
    token.write_text(secrets.token_urlsafe(32))

    return {"port": api_ports(block)[0], "token": str(token)}


def client_settings(record):
    return {
        "PC_ADDRESS": "127.0.0.1",
        "PC_PORT_NUM": str(record["endpoint"]["port"]),
        "PC_API_TOKEN_PATH": record["endpoint"]["token"],
    }


# The daemon


def job_name(record):
    # All users share these names, but the token path differs for each user.
    user_and_instance = hashlib.sha256(record["endpoint"]["token"].encode()).hexdigest()[:16]
    return rf"Global\pcw-{user_and_instance}"


def identity_file(record, state):
    return state / f"{record['id']}.worktree"


def output_file(record, state):
    return state / f"{record['id']}.out"


def worktree_identity(record):
    """The file ID of .git, or None.

    Windows keeps the directory of a removed worktree while a service runs in it,
    and a new worktree can reuse that directory. Only .git shows the difference.
    """
    try:
        return str(os.stat(Path(record["path"]) / ".git").st_ino)
    except FileNotFoundError:
        return None


def start(record, command, env, state):
    """Start Process Compose in the background. Return when it answers."""
    port = record["endpoint"]["port"]
    # The listener of a daemon that just ended can stay for a moment. is_free() is
    # too strict here: it also fails for the old connections of that daemon.
    if not wait_until(lambda: not answers(port), 5):
        raise Failure(f"another program uses the API port {port}; run `pcw down`, then `pcw up`")

    program = find_program(command[0], env)
    identity_file(record, state).write_text(worktree_identity(record) or "")
    output = output_file(record, state)

    with output.open("w") as file:
        supervisor = subprocess.Popen(
            [sys.executable, job.__file__, job_name(record), program, *command[1:], "-t=false"],
            cwd=record["path"],
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=file,
            stderr=file,
            # A console of its own: the instance must survive the terminal of the caller.
            creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP,
        )

    wait_until(lambda: answers(port) or supervisor.poll() is not None, START_TIMEOUT)
    if supervisor.poll() is not None or not answers(port):
        reap(record)
        text = output.read_text(encoding="utf-8", errors="replace")

        raise Failure(f"Process Compose did not start:\n{text.strip()}")


def wait_until(condition, patience):
    """Return False if the condition stays false for this many seconds."""
    deadline = time.monotonic() + patience
    while not condition():
        if time.monotonic() >= deadline:
            return False

        time.sleep(0.05)

    return True


def answers(port):
    with contextlib.suppress(OSError):
        socket.create_connection(("127.0.0.1", port), timeout=1).close()
        return True

    return False


def is_running(record):
    return job.exists(job_name(record))


def is_abandoned(record, state):
    """True if the worktree is gone, or if a new one replaced it at the same path."""
    identity = worktree_identity(record)
    if identity is None:
        return True

    return is_running(record) and identity != identity_file(record, state).read_text()


def reap(record):
    """Stop every process of the instance, also without a daemon."""
    if not job.terminate(job_name(record), patience=10):
        raise Failure(f"some processes in the job {job_name(record)} do not stop")


def forget(record, state):
    """Delete the files that this module made for the instance."""
    for file in (
        Path(record["endpoint"]["token"]),
        identity_file(record, state),
        output_file(record, state),
    ):
        remove(file)


# Commands


def find_program(name, env):
    # CreateProcess finds only .exe files, but many tools, such as npm, are .cmd files.
    program = shutil.which(name, path=env.get("PATH"))
    if not program:
        raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), name)

    return program


def execute(command, env):
    """Run the command and exit with its status. Windows cannot replace a process."""
    program = find_program(command[0], env)

    # Ctrl+C reaches both processes. Only the command decides what it means.
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    sys.exit(subprocess.run([program, *command[1:]], env=env).returncode)


def pane_command(script, *args):
    """The text that runs pcw in a Herdr pane, which needs PowerShell as its shell."""
    words = [sys.executable, str(script), *args]

    return "& " + " ".join("'" + word.replace("'", "''") + "'" for word in words)
