from __future__ import annotations

import atexit
import os
import sys

ANSI_RESET = "\033[0m"
ANSI_RED = "\033[31m"
ANSI_GREEN = "\033[32m"
ANSI_YELLOW = "\033[33m"
ANSI_CYAN = "\033[36m"
ANSI_BOLD = "\033[1m"
CLEAR_SCREEN = "\033[2J\033[H"
EXIT_ALTERNATE_SCREEN = "\033[?1049l"
SHOW_CURSOR = "\033[?25h"
UTF8_CODEPAGE = 65001


def _supports_ansi() -> bool:
    if not sys.stdout.isatty():
        return False
    if os.name != "nt":
        return True
    term = os.environ.get("TERM", "").lower()
    if term == "dumb":
        return False
    return bool(
        os.environ.get("WT_SESSION")
        or term
        or os.environ.get("TERM_PROGRAM")
        or os.environ.get("ANSICON")
    )


class Console:
    def __init__(self, no_color: bool = False) -> None:
        self.use_color = not no_color and _supports_ansi()
        self._old_output_cp: int | None = None
        self._old_input_cp: int | None = None
        self._setup_codepage()

    def _setup_codepage(self) -> None:
        if os.name != "nt":
            return
        try:
            import ctypes

            kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
            output_cp = int(kernel32.GetConsoleOutputCP())
            input_cp = int(kernel32.GetConsoleCP())
            if output_cp:
                self._old_output_cp = output_cp
                kernel32.SetConsoleOutputCP(UTF8_CODEPAGE)
            if input_cp:
                self._old_input_cp = input_cp
                kernel32.SetConsoleCP(UTF8_CODEPAGE)
            if self._old_output_cp is not None or self._old_input_cp is not None:
                atexit.register(self._restore_codepage)
        except Exception:
            pass

    def _restore_codepage(self) -> None:
        if os.name != "nt":
            return
        try:
            import ctypes

            kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
            if self._old_output_cp is not None:
                kernel32.SetConsoleOutputCP(self._old_output_cp)
            if self._old_input_cp is not None:
                kernel32.SetConsoleCP(self._old_input_cp)
        except Exception:
            pass

    def ensure_codepage(self) -> None:
        if os.name != "nt":
            return
        try:
            import ctypes

            kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
            kernel32.SetConsoleOutputCP(UTF8_CODEPAGE)
            kernel32.SetConsoleCP(UTF8_CODEPAGE)
        except Exception:
            pass

    def _style(self, text: str, code: str) -> str:
        if not self.use_color:
            return text
        return f"{code}{text}{ANSI_RESET}"

    def clear(self) -> None:
        if not sys.stdout.isatty():
            return
        if os.name == "nt" and not os.environ.get("TERM"):
            os.system("cls")
            return
        sys.stdout.write(CLEAR_SCREEN)
        sys.stdout.flush()

    def reset_terminal(self) -> None:
        try:
            if not _supports_ansi():
                return
            sys.stdout.write(f"{EXIT_ALTERNATE_SCREEN}{SHOW_CURSOR}{ANSI_RESET}")
            sys.stdout.flush()
        except (OSError, ValueError):
            pass

    def header(self, text: str) -> None:
        print(self._style(text, ANSI_BOLD))

    def info(self, text: str) -> None:
        print(text)

    def success(self, text: str) -> None:
        print(self._style(text, ANSI_GREEN))

    def warning(self, text: str) -> None:
        print(self._style(f"[!] {text}", ANSI_YELLOW))

    def error(self, text: str) -> None:
        print(self._style(f"[ОШИБКА] {text}", ANSI_RED), file=sys.stderr)

    def accent(self, text: str) -> str:
        return self._style(text, ANSI_CYAN)
