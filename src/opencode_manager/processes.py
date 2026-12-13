"""Завершение процессов opencode (Bun) при выходе из менеджера."""

from __future__ import annotations

import ctypes
import logging
import os
import subprocess
from collections.abc import Callable
from ctypes import wintypes
from dataclasses import dataclass

logger = logging.getLogger(__name__)

OPENCODE_PROCESS_NAMES = frozenset({"opencode.exe", "bun.exe"})
PROCESS_SET_QUOTA = 0x0100
PROCESS_TERMINATE = 0x0001
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS = 9
TH32CS_SNAPPROCESS = 0x00000002
MAX_PATH = 260
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value


@dataclass(frozen=True)
class ProcessInfo:
    pid: int
    parent_pid: int
    name: str


class _JobBasicLimitInformation(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_int64),
        ("PerJobUserTimeLimit", ctypes.c_int64),
        ("LimitFlags", wintypes.DWORD),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    ]


class _IoCounters(ctypes.Structure):
    _fields_ = [
        ("ReadOperationCount", ctypes.c_uint64),
        ("WriteOperationCount", ctypes.c_uint64),
        ("OtherOperationCount", ctypes.c_uint64),
        ("ReadTransferCount", ctypes.c_uint64),
        ("WriteTransferCount", ctypes.c_uint64),
        ("OtherTransferCount", ctypes.c_uint64),
    ]


class _JobExtendedLimitInformation(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _JobBasicLimitInformation),
        ("IoInfo", _IoCounters),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


class _ProcessEntry32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", wintypes.LONG),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * MAX_PATH),
    ]


def _load_kernel32() -> ctypes.WinDLL | None:  # type: ignore[name-defined]
    if os.name != "nt":
        return None
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel32.SetInformationJobObject.restype = wintypes.BOOL
    kernel32.SetInformationJobObject.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
    kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel32.TerminateJobObject.restype = wintypes.BOOL
    kernel32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel32.Process32FirstW.restype = wintypes.BOOL
    kernel32.Process32FirstW.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(_ProcessEntry32W),
    ]
    kernel32.Process32NextW.restype = wintypes.BOOL
    kernel32.Process32NextW.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(_ProcessEntry32W),
    ]
    kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD),
    ]
    return kernel32


_KERNEL32 = _load_kernel32()


class ProcessTree:
    """Job Object: закрытие убивает процесс и всех его потомков.

    Срабатывает при любом завершении менеджера, включая аварийное закрытие
    окна терминала: Windows закрывает handle job и уничтожает дерево.
    """

    def __init__(self) -> None:
        self._handle: int | None = None

    @classmethod
    def attach(cls, process: subprocess.Popen[bytes]) -> ProcessTree | None:
        if _KERNEL32 is None:
            return None
        pid = getattr(process, "pid", None)
        if not pid:
            return None
        job = _KERNEL32.CreateJobObjectW(None, None)
        if not job:
            return None
        info = _JobExtendedLimitInformation()
        info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not _KERNEL32.SetInformationJobObject(
            job,
            JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS,
            ctypes.byref(info),
            ctypes.sizeof(info),
        ):
            _KERNEL32.CloseHandle(job)
            return None
        handle = _KERNEL32.OpenProcess(
            PROCESS_SET_QUOTA | PROCESS_TERMINATE,
            False,
            pid,
        )
        if not handle:
            _KERNEL32.CloseHandle(job)
            return None
        try:
            assigned = _KERNEL32.AssignProcessToJobObject(job, handle)
        finally:
            _KERNEL32.CloseHandle(handle)
        if not assigned:
            _KERNEL32.CloseHandle(job)
            return None
        tree = cls()
        tree._handle = job
        return tree

    def close(self) -> None:
        handle, self._handle = self._handle, None
        if handle is None or _KERNEL32 is None:
            return
        try:
            _KERNEL32.TerminateJobObject(handle, 1)
        except OSError:
            logger.exception("Не удалось завершить дерево процессов opencode")
        finally:
            _KERNEL32.CloseHandle(handle)


def _snapshot() -> list[ProcessInfo]:
    if _KERNEL32 is None:
        return []
    snapshot = _KERNEL32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not snapshot or snapshot == INVALID_HANDLE_VALUE:
        return []
    entry = _ProcessEntry32W()
    entry.dwSize = ctypes.sizeof(entry)
    processes: list[ProcessInfo] = []
    try:
        found = _KERNEL32.Process32FirstW(snapshot, ctypes.byref(entry))
        while found:
            processes.append(
                ProcessInfo(
                    pid=int(entry.th32ProcessID),
                    parent_pid=int(entry.th32ParentProcessID),
                    name=entry.szExeFile,
                )
            )
            found = _KERNEL32.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        _KERNEL32.CloseHandle(snapshot)
    return processes


def _executable_path(pid: int) -> str:
    if _KERNEL32 is None:
        return ""
    handle = _KERNEL32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        size = wintypes.DWORD(MAX_PATH * 4)
        buffer = ctypes.create_unicode_buffer(size.value)
        if _KERNEL32.QueryFullProcessImageNameW(
            handle, 0, buffer, ctypes.byref(size)
        ):
            return buffer.value
        return ""
    finally:
        _KERNEL32.CloseHandle(handle)


def _kill_tree(pid: int) -> None:
    try:
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(pid)],
            capture_output=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning("Не удалось завершить процесс %s: %s", pid, exc)


def _is_descendant(pid: int, ancestor: int, parents: dict[int, int]) -> bool:
    current = pid
    seen: set[int] = set()
    while current in parents and current not in seen:
        seen.add(current)
        current = parents[current]
        if current == ancestor:
            return True
    return False


def terminate_opencode_processes(
    kill: Callable[[int], None] | None = None,
) -> int:
    """Завершает процессы opencode/Bun, оставшиеся от менеджера.

    Убиваются потомки текущего процесса и осиротевшие процессы (их родитель
    уже завершился). Живые сессии, запущенные из другого терминала, не
    затрагиваются.
    """

    if os.name != "nt":
        return 0
    processes = _snapshot()
    if not processes:
        return 0
    alive = {process.pid for process in processes}
    parents = {process.pid: process.parent_pid for process in processes}
    own_pid = os.getpid()
    killer = kill or _kill_tree
    killed = 0
    for process in processes:
        name = process.name.lower()
        if name not in OPENCODE_PROCESS_NAMES:
            continue
        if process.pid == own_pid:
            continue
        descendant = _is_descendant(process.pid, own_pid, parents)
        orphan = process.parent_pid not in alive
        if not (descendant or orphan):
            continue
        if (
            name == "bun.exe"
            and not descendant
            and "opencode" not in _executable_path(process.pid).lower()
        ):
            continue
        killer(process.pid)
        killed += 1
    if killed:
        logger.info("Завершено процессов opencode/Bun: %d", killed)
    return killed
