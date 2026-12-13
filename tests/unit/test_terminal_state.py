from __future__ import annotations

from types import SimpleNamespace

from opencode_manager import terminal_state


class FakeStream:
    def __init__(self, tty: bool = True) -> None:
        self.tty = tty
        self.value = ""
        self.flushed = False

    def isatty(self) -> bool:
        return self.tty

    def write(self, text: str) -> None:
        self.value += text

    def flush(self) -> None:
        self.flushed = True

    def fileno(self) -> int:
        return id(self)


class FakeKernel:
    def __init__(self, console: bool = True) -> None:
        self.console = console
        self.flushed = 0

    def GetStdHandle(self, which):
        return 123

    def GetConsoleMode(self, handle, mode) -> int:
        return 1 if self.console else 0

    def FlushConsoleInputBuffer(self, handle) -> int:
        self.flushed += 1
        return 1


def test_reset_terminal_writes_mouse_and_screen_reset(monkeypatch) -> None:
    out = FakeStream()
    err = FakeStream(tty=False)
    monkeypatch.setattr(terminal_state, "_is_windows", lambda: True)
    monkeypatch.setattr(
        terminal_state,
        "sys",
        SimpleNamespace(stdout=out, stderr=err),
    )

    terminal_state.reset_terminal()

    for code in ("?1000l", "?1002l", "?1003l", "?1006l", "?1049l", "?25h"):
        assert code in out.value
    assert out.flushed
    assert err.value == ""


def test_reset_terminal_ignores_redirected_output(monkeypatch) -> None:
    out = FakeStream(tty=False)
    monkeypatch.setattr(terminal_state, "_is_windows", lambda: True)
    monkeypatch.setattr(
        terminal_state,
        "sys",
        SimpleNamespace(stdout=out, stderr=FakeStream(tty=False)),
    )

    terminal_state.reset_terminal()

    assert out.value == ""


def test_terminal_helpers_are_noop_off_windows(monkeypatch) -> None:
    monkeypatch.setattr(terminal_state, "_is_windows", lambda: False)
    out = FakeStream()
    monkeypatch.setattr(
        terminal_state,
        "sys",
        SimpleNamespace(stdout=out, stderr=FakeStream()),
    )

    terminal_state.prepare_terminal()
    terminal_state.reset_terminal()

    assert out.value == ""
    assert terminal_state.flush_console_input() is False


def test_prepare_terminal_flushes_input_before_writing_reset(
    monkeypatch,
) -> None:
    events: list[str] = []
    out = FakeStream()
    monkeypatch.setattr(terminal_state, "_is_windows", lambda: True)
    monkeypatch.setattr(
        terminal_state,
        "sys",
        SimpleNamespace(stdout=out, stderr=FakeStream()),
    )
    monkeypatch.setattr(
        terminal_state,
        "flush_console_input",
        lambda: events.append("flush") or True,
    )
    original_write = out.write

    def write(text: str) -> None:
        events.append("write")
        original_write(text)

    out.write = write

    terminal_state.prepare_terminal()

    assert events[:2] == ["flush", "write"]
    assert "?1000l" in out.value


def test_flush_console_input_uses_the_input_handle(monkeypatch) -> None:
    kernel = FakeKernel()
    monkeypatch.setattr(terminal_state, "_is_windows", lambda: True)
    monkeypatch.setattr(terminal_state, "_KERNEL32", kernel)

    assert terminal_state.flush_console_input() is True
    assert kernel.flushed == 1


def test_flush_console_input_skips_non_console_stdin(monkeypatch) -> None:
    kernel = FakeKernel(console=False)
    monkeypatch.setattr(terminal_state, "_is_windows", lambda: True)
    monkeypatch.setattr(terminal_state, "_KERNEL32", kernel)

    assert terminal_state.flush_console_input() is False
    assert kernel.flushed == 0


def test_install_exit_cleanup_registers_once(monkeypatch) -> None:
    calls: list[object] = []
    monkeypatch.setattr(terminal_state, "_is_windows", lambda: True)
    monkeypatch.setattr(terminal_state, "_CLEANUP_INSTALLED", False)
    monkeypatch.setattr(
        terminal_state.atexit, "register", lambda callback: calls.append(callback)
    )

    terminal_state.install_exit_cleanup()
    terminal_state.install_exit_cleanup()

    assert calls == [terminal_state.reset_terminal]
