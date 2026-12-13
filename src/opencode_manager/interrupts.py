"""Отключение Ctrl+C: он не должен завершать ни менеджер, ни opencode."""

from __future__ import annotations

import ctypes
import logging
import os
import signal
from collections.abc import Callable

logger = logging.getLogger(__name__)

CTRL_C_EVENT = 0
WINDOWS_CTRL_C_HANDLED = 1
WINDOWS_CTRL_C_DEFAULT = 0

_installed = False
_handler: Callable[[int], int] | None = None


def _console_ctrl_handler(event: int) -> int:
    """Консольный обработчик Windows: TRUE отменяет стандартное действие."""
    if event == CTRL_C_EVENT:
        return WINDOWS_CTRL_C_HANDLED
    return WINDOWS_CTRL_C_DEFAULT


def _install_windows_handler() -> bool:
    """Регистрирует обработчик, который проглатывает CTRL_C_EVENT."""
    global _handler

    if os.name != "nt":
        return False
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    handler_type = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_uint)
    handler = handler_type(_console_ctrl_handler)
    kernel32.SetConsoleCtrlHandler.restype = ctypes.c_int
    kernel32.SetConsoleCtrlHandler.argtypes = [handler_type, ctypes.c_int]
    if not kernel32.SetConsoleCtrlHandler(handler, 1):
        raise ctypes.WinError(ctypes.get_last_error())
    # Ссылку нужно хранить: иначе сборщик мусора освободит callback.
    _handler = handler
    return True


def _install_sigint_ignore() -> None:
    try:
        signal.signal(signal.SIGINT, signal.SIG_IGN)
    except (OSError, ValueError):
        logger.exception("Не удалось перевести SIGINT в режим игнорирования")


def ignore_ctrl_c() -> None:
    """Навсегда игнорирует Ctrl+C в текущем процессе (идемпотентно)."""
    global _installed

    if _installed:
        return
    try:
        _install_windows_handler()
    except OSError:
        logger.exception("Не удалось отключить Ctrl+C через SetConsoleCtrlHandler")
    _install_sigint_ignore()
    _installed = True
