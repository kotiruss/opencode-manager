from __future__ import annotations


def _read_line_key() -> str:
    line = input()
    if not line:
        raise EOFError
    return line.strip()[:1]


def get_key() -> str:
    """Один символ без эха. Спецклавиши (стрелки, F1…) проглатываются."""
    try:
        import msvcrt
    except ImportError:
        return _read_line_key()

    try:
        char = msvcrt.getwch()
    except OSError:
        return _read_line_key()

    if char == "\x03":
        raise KeyboardInterrupt
    if char in ("\x00", "\xe0"):
        msvcrt.getwch()
        return ""
    return char


def read_line(prompt: str = "") -> str:
    return input(prompt)
