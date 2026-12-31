"""The parts of pcw that depend on the operating system.

`linux` and `windows` offer the same functions, and `host` is the one for this
system. A record is the dictionary that pcw stores for each worktree. Its
`endpoint` belongs to the host module.
"""

from typing import Any, TypedDict


class Record(TypedDict):
    """What pcw stores for one worktree."""

    id: str
    path: str
    port: int
    endpoint: dict[str, Any]


class Failure(Exception):
    """An error that pcw reports to the user without a traceback."""
