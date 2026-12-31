"""Windows Job Objects: a job holds a process and all its descendants.

As a script, this file is the supervisor of one instance:

    python job.py NAME COMMAND...

It puts itself in a new job and runs the command there. The supervisor holds
the only lasting handle of the job. When the supervisor or the command ends for
any reason, Windows closes the handle and ends every process in the job.
"""

import ctypes
import subprocess
import sys
import time
from ctypes import wintypes
from typing import Any

# The type check reads this file for Windows only.
assert sys.platform == "win32"

QUERY = 0x0004
TERMINATE = 0x0008
KILL_ON_JOB_CLOSE = 0x2000
BASIC_ACCOUNTING_INFORMATION = 1
EXTENDED_LIMIT_INFORMATION = 9


class BasicLimits(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", wintypes.LARGE_INTEGER),
        ("PerJobUserTimeLimit", wintypes.LARGE_INTEGER),
        ("LimitFlags", wintypes.DWORD),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    ]


class ExtendedLimits(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", BasicLimits),
        ("IoInfo", ctypes.c_ulonglong * 6),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


class Accounting(ctypes.Structure):
    _fields_ = [
        ("TotalUserTime", wintypes.LARGE_INTEGER),
        ("TotalKernelTime", wintypes.LARGE_INTEGER),
        ("ThisPeriodTotalUserTime", wintypes.LARGE_INTEGER),
        ("ThisPeriodTotalKernelTime", wintypes.LARGE_INTEGER),
        ("TotalPageFaultCount", wintypes.DWORD),
        ("TotalProcesses", wintypes.DWORD),
        ("ActiveProcesses", wintypes.DWORD),
        ("TotalTerminatedProcesses", wintypes.DWORD),
    ]


def declare(name: str, result: Any, *arguments: Any) -> Any:
    """A kernel32 function with its types. ctypes would cut a handle to 32 bits."""
    function = getattr(ctypes.WinDLL("kernel32", use_last_error=True), name)
    function.restype = result
    function.argtypes = arguments

    return function


BOOL, DWORD, HANDLE, NAME = wintypes.BOOL, wintypes.DWORD, wintypes.HANDLE, wintypes.LPCWSTR
POINTER = wintypes.LPVOID

create_job = declare("CreateJobObjectW", HANDLE, POINTER, NAME)
open_job = declare("OpenJobObjectW", HANDLE, DWORD, BOOL, NAME)
set_information = declare("SetInformationJobObject", BOOL, HANDLE, ctypes.c_int, POINTER, DWORD)
query_information = declare("QueryInformationJobObject", BOOL, HANDLE, ctypes.c_int, POINTER, DWORD, POINTER)
assign_process = declare("AssignProcessToJobObject", BOOL, HANDLE, HANDLE)
terminate_job = declare("TerminateJobObject", BOOL, HANDLE, wintypes.UINT)
current_process = declare("GetCurrentProcess", HANDLE)
close_handle = declare("CloseHandle", BOOL, HANDLE)


def check(result: Any) -> Any:
    if not result:
        raise ctypes.WinError(ctypes.get_last_error())

    return result


def exists(name: str) -> bool:
    job = open_job(QUERY, False, name)
    if job:
        close_handle(job)

    return bool(job)


def active_processes(job: Any) -> int:
    info = Accounting()
    size = ctypes.sizeof(info)
    check(query_information(job, BASIC_ACCOUNTING_INFORMATION, ctypes.byref(info), size, None))

    return info.ActiveProcesses


def terminate(name: str, patience: float) -> bool:
    """End every process in the job. Return False if some are still active."""
    job = open_job(QUERY | TERMINATE, False, name)
    if not job:
        return True

    try:
        check(terminate_job(job, 1))
        deadline = time.monotonic() + patience
        while active_processes(job):
            if time.monotonic() >= deadline:
                return False

            time.sleep(0.05)

        return True
    finally:
        close_handle(job)


def supervise(name: str, command: list[str]) -> int:
    limits = ExtendedLimits()
    limits.BasicLimitInformation.LimitFlags = KILL_ON_JOB_CLOSE
    size = ctypes.sizeof(limits)

    # No code closes this handle: its end is the end of the instance.
    job = check(create_job(None, name))
    check(set_information(job, EXTENDED_LIMIT_INFORMATION, ctypes.byref(limits), size))
    check(assign_process(job, current_process()))

    return subprocess.run(command, stdin=subprocess.DEVNULL).returncode


if __name__ == "__main__":
    sys.exit(supervise(sys.argv[1], sys.argv[2:]))
