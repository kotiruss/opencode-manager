"""Windows console cleanup around the OpenCode launch.

OpenCode enables terminal mouse tracking and alternate-screen mode. OPM keeps
the process tree in a Job Object and terminates it with
``TerminateJobObject`` on exit. That is intentionally abrupt, so OpenCode may
not get a chance to disable mouse tracking itself. The leftover escape
sequences make the terminal print garbage when the mouse moves.

This module clears the pending console input and writes the matching reset
sequence before a launch and after the process tree is closed. It never
disables mouse support while OpenCode is running.
"""

from __future__ import annotations

import atexit
import ctypes
import logging
import os
import sys
import threading
from ctypes import wintypes
from typing import Any

logger = logging.getLogger(__name__)

STD_INPUT_HANDLE = -10
STD_OUTPUT_HANDLE = -11

MOUSE_RESET_SEQUENCE = (
    "\x1b[?1000l"  # normal tracking off
    "\x1b[?1002l"  # button-event tracking off
    "\x1b[?1003l"  # any-event tracking off
    "\x1b[?1006l"  # SGR mouse mode off
    "\x1b[?1015l"  # urxvt mouse mode off
    "\x1b[?1049l"  # leave alternate screen
    "\x1b[0m"      # reset attributes
    "\x1b[?25h"    # show cursor
)

_RESET_LOCK = threading.Lock()
_CLEANUP_INSTALLED = False
_KERNEL32: Any = None


def _is_windows() -> bool:
    return os.name == "nt"


def _kernel32() -> Any:
    global _KERNEL32
    if not _is_windows():
        return None
    if _KERNEL32 is None:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GetStdHandle.restype = wintypes.HANDLE
        kernel32.GetStdHandle.argtypes = [wintypes.DWORD]
        kernel32.GetConsoleMode.restype = wintypes.BOOL
        kernel32.GetConsoleMode.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(wintypes.DWORD),
        ]
        kernel32.FlushConsoleInputBuffer.restype = wintypes.BOOL
        kernel32.FlushConsoleInputBuffer.argtypes = [wintypes.HANDLE]
        _KERNEL32 = kernel32
    return _KERNEL32


def flush_console_input() -> bool:
    """Discard pending keyboard/mouse bytes before OpenCode takes the console."""

    kernel32 = _kernel32()
    if kernel32 is None:
        return False
    try:
        handle = kernel32.GetStdHandle(STD_INPUT_HANDLE)
        mode = wintypes.DWORD()
        if not handle or not kernel32.GetConsoleMode(
            handle, ctypes.byref(mode)
        ):
            return False
        return bool(kernel32.FlushConsoleInputBuffer(handle))
    except (OSError, TypeError, ValueError):
        logger.debug("Не удалось очистить буфер ввода консоли", exc_info=True)
        return False


def _is_console_stream(stream: Any) -> bool:
    try:
        return bool(stream is not None and stream.isatty())
    except (AttributeError, OSError, ValueError):
        return False


def _write_reset(stream: Any) -> bool:
    if not _is_console_stream(stream):
        return False
    try:
        stream.write(MOUSE_RESET_SEQUENCE)
        stream.flush()
        return True
    except (AttributeError, OSError, TypeError, ValueError):
        logger.debug("Не удалось записать сброс терминала", exc_info=True)
        return False


def reset_terminal() -> None:
    """Disable leftover mouse/alternate-screen modes in a real console."""

    if not _is_windows():
        return
    with _RESET_LOCK:
        seen: set[int] = set()
        for stream in (sys.stdout, sys.stderr):
            try:
                descriptor = stream.fileno()
            except (AttributeError, OSError, ValueError):
                descriptor = id(stream)
            if descriptor in seen:
                continue
            seen.add(descriptor)
            _write_reset(stream)


def prepare_terminal() -> None:
    """Clean a previous aborted OpenCode session before a new launch."""

    if not _is_windows():
        return
    with _RESET_LOCK:
        flush_console_input()
        for stream in (sys.stdout, sys.stderr):
            if _write_reset(stream):
                break


def install_exit_cleanup() -> None:
    """Best-effort reset even when the caller forgets an explicit finally."""

    global _CLEANUP_INSTALLED
    if not _is_windows() or _CLEANUP_INSTALLED:
        return
    atexit.register(reset_terminal)
    _CLEANUP_INSTALLED = True
