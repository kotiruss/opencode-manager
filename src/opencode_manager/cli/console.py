from __future__ import annotations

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
        self._setup_codepage()

    @staticmethod
    def _setup_codepage() -> None:
        if os.name != "nt":
            return
        try:
            import ctypes

            ctypes.windll.kernel32.SetConsoleOutputCP(65001)  # type: ignore[attr-defined]
            ctypes.windll.kernel32.SetConsoleCP(65001)  # type: ignore[attr-defined]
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
