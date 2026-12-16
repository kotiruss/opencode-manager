"""Console interface: clean boxed frames, aligned columns, no flicker.

Deliberately terminal-only: a launcher that people start ten times a day should open
instantly and look tidy. Nothing here draws a window, so there is no half-styled GUI to
look at - the frames scale with the terminal width and the colours degrade to plain
text when the output is not a TTY.
"""

from __future__ import annotations

import os
import shutil
import sys

RESET = '\033[0m'
STYLES = {
    'dim': '\033[2m',
    'bold': '\033[1m',
    'cyan': '\033[36m',
    'green': '\033[32m',
    'yellow': '\033[33m',
    'red': '\033[31m',
    'blue': '\033[34m',
}

STATE: dict[str, bool] = {'color': True}


def configure_stdio() -> None:
    """Force UTF-8 for redirected output so Cyrillic never depends on the console code page.

    Interactive Windows consoles use the Unicode console API and keep their own encoding;
    pipes and files otherwise fall back to the system locale (cp1251, cp866, cp437) and
    can raise UnicodeEncodeError on this launcher's Russian messages.
    """
    for stream in (sys.stdout, sys.stderr):
        try:
            if hasattr(stream, 'reconfigure') and not stream.isatty():
                stream.reconfigure(encoding='utf-8', errors='replace')
        except (OSError, ValueError):
            pass


def use_color(enabled: bool) -> None:
    STATE['color'] = bool(enabled)


def supports_color() -> bool:
    if os.environ.get('NO_COLOR'):
        return False
    if not sys.stdout.isatty():
        return False
    if os.name == 'nt':
        _enable_vt()
    return True


def _enable_vt() -> None:
    """Turn on ANSI escape handling in the Windows console (best effort)."""
    try:
        import ctypes

        handle = ctypes.windll.kernel32.GetStdHandle(-11)
        mode = ctypes.c_uint32()
        if ctypes.windll.kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            ctypes.windll.kernel32.SetConsoleMode(handle, mode.value | 0x0004)
    except Exception:  # pragma: no cover - platform detail
        pass


def paint(text: str, style: str) -> str:
    if not STATE['color'] or style not in STYLES:
        return text
    return f'{STYLES[style]}{text}{RESET}'


def width() -> int:
    try:
        columns = shutil.get_terminal_size((100, 24)).columns
    except OSError:  # pragma: no cover
        columns = 100
    return max(64, min(columns, 110))


def clear() -> None:
    if sys.stdout.isatty() and not os.environ.get('LAUNCHER_NO_CLEAR'):
        print('\033[2J\033[H', end='')


def box(lines: list[str], title: str = '', footer: str = '') -> str:
    """Frame a block of text.

    Any styling is applied by the caller before the text gets here; the visible length
    is computed with escape sequences stripped, so coloured rows stay aligned.
    """
    inner = width() - 4
    out: list[str] = []
    top = '╭' + '─' * (width() - 2) + '╮'
    if title:
        caption = f' {title} '
        top = '╭─' + caption + '─' * max(0, width() - 4 - _visible_len(caption)) + '╮'
    out.append(paint(top, 'dim'))
    for line in lines:
        out.append(paint('│', 'dim') + ' ' + _pad(line, inner) + ' ' + paint('│', 'dim'))
    if footer:
        out.append(paint('├' + '─' * (width() - 2) + '┤', 'dim'))
        out.append(paint('│', 'dim') + ' ' + _pad(footer, inner) + ' ' + paint('│', 'dim'))
    out.append(paint('╰' + '─' * (width() - 2) + '╯', 'dim'))
    return '\n'.join(out)


def _visible_len(text: str) -> int:
    length = 0
    skipping = False
    for char in text:
        if char == '\033':
            skipping = True
            continue
        if skipping:
            if char == 'm':
                skipping = False
            continue
        length += 1
    return length


def _pad(text: str, target: int) -> str:
    length = _visible_len(text)
    if length > target:
        plain = text
        while _visible_len(plain) > target - 1:
            plain = plain[:-1]
        if not STATE['color']:
            return plain + '…'
        return plain + '…' + RESET
    return text + ' ' * (target - length)


def table(rows: list[list[str]], header: list[str] | None = None) -> list[str]:
    """Left-aligned columns with a single space between them."""
    all_rows = ([header] if header else []) + rows
    widths: list[int] = []
    for row in all_rows:
        for index, cell in enumerate(row):
            if index >= len(widths):
                widths.append(0)
            widths[index] = max(widths[index], _visible_len(cell))
    lines: list[str] = []
    for row in all_rows:
        cells = []
        for index, cell in enumerate(row):
            cells.append(cell + ' ' * (widths[index] - _visible_len(cell)))
        line = '  '.join(cells).rstrip()
        if header and row is header:
            line = paint(line, 'bold')
        lines.append(line)
    if header:
        lines.insert(1, paint('  '.join('─' * w for w in widths), 'dim'))
    return lines


def confirm(question: str, default: bool = False, assume_yes: bool = False) -> bool:
    if assume_yes:
        print(paint(f'{question} [да] (--yes)', 'dim'))
        return True
    suffix = 'Y/n' if default else 'y/N'
    try:
        answer = input(paint(f'  {question} [{suffix}]: ', 'cyan')).strip().lower()
    except (EOFError, KeyboardInterrupt):
        print()
        return False
    if not answer:
        return default
    return answer in ('y', 'yes', 'д', 'да', '1', 'true')


def ask(question: str, default: str = '') -> str:
    suffix = f' [{default}]' if default else ''
    try:
        answer = input(paint(f'  {question}{suffix}: ', 'cyan')).strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return default
    return answer or default


def menu(title: str, items: list[str], footer: str = '') -> int | None:
    """Print a numbered menu and return the chosen index (0-based) or None to exit."""
    lines = [f'{paint(str(i + 1).rjust(2), "cyan")}. {item}' for i, item in enumerate(items)]
    print(box(lines, title=title, footer=footer))
    while True:
        try:
            raw = input(paint('  выбор (Enter — выход): ', 'cyan')).strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return None
        if not raw:
            return None
        if raw.isdigit() and 1 <= int(raw) <= len(items):
            return int(raw) - 1
        print(paint('  нет такого пункта', 'yellow'))


def title_line(project: str, version: str, mode: str) -> str:
    left = paint(project, 'bold')
    right = f'{paint("версия", "dim")} {paint(version, "green")}   {paint(mode, "dim")}'
    gap = max(2, width() - 4 - _visible_len(left) - _visible_len(right))
    return left + ' ' * gap + right
