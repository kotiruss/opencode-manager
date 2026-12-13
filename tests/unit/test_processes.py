from __future__ import annotations

import ctypes
import os
import subprocess
import sys
from ctypes import wintypes

import pytest

from opencode_manager import processes
from opencode_manager.processes import ProcessInfo, ProcessTree

WINDOWS_ONLY = pytest.mark.skipif(os.name != "nt", reason="Windows only")


def test_attach_without_pid_is_noop() -> None:
    assert ProcessTree.attach(object()) is None  # type: ignore[arg-type]


@WINDOWS_ONLY
def test_process_tree_kills_children() -> None:
    # venv-редиректор запускает реальный python отдельным процессом,
    # поэтому для проверки наследования job нужен базовый интерпретатор.
    python = getattr(sys, "_base_executable", sys.executable)
    script = (
        "import subprocess, sys, time\n"
        "print('ready', flush=True)\n"
        "sys.stdin.readline()\n"
        "child = subprocess.Popen("
        "[sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        "print(child.pid, flush=True)\n"
        "time.sleep(60)\n"
    )
    parent = subprocess.Popen(
        [python, "-c", script],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    assert parent.stdin is not None
    assert parent.stdout is not None
    assert parent.stdout.readline().strip() == "ready"

    tree = ProcessTree.attach(parent)
    assert tree is not None

    parent.stdin.write("go\n")
    parent.stdin.flush()
    child_pid = int(parent.stdout.readline().strip())

    tree.close()

    assert parent.wait(timeout=10) != 0
    assert not _is_alive(child_pid)


def _is_alive(pid: int) -> bool:
    if os.name != "nt":
        return False
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel32.OpenProcess(0x00100000, False, pid)
    if not handle:
        return False
    try:
        return kernel32.WaitForSingleObject(handle, 5000) == 0x00000102
    finally:
        kernel32.CloseHandle(handle)


@WINDOWS_ONLY
def test_terminates_descendants_and_orphans_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    own_pid = os.getpid()
    snapshot = [
        ProcessInfo(1, 0, "explorer.exe"),
        ProcessInfo(own_pid, 1, "python.exe"),
        ProcessInfo(10, 999, "opencode.exe"),  # осиротевший
        ProcessInfo(11, 1, "opencode.exe"),  # жив, чужой
        ProcessInfo(12, 999, "bun.exe"),  # осиротевший, путь opencode
        ProcessInfo(13, 999, "bun.exe"),  # осиротевший, чужой bun
        ProcessInfo(14, 999, "notepad.exe"),
        ProcessInfo(15, own_pid, "opencode.exe"),  # потомок менеджера
    ]
    paths = {
        12: r"C:\opencode\node_modules\@opencode\cli\bin\bun.exe",
        13: r"C:\Users\User\.bun\bin\bun.exe",
    }
    monkeypatch.setattr(processes, "_snapshot", lambda: snapshot)
    monkeypatch.setattr(
        processes, "_executable_path", lambda pid: paths.get(pid, "")
    )
    killed: list[int] = []

    count = processes.terminate_opencode_processes(kill=killed.append)

    assert count == 3
    assert killed == [10, 12, 15]
