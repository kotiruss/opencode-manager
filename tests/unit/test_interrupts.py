from __future__ import annotations

import pytest

from opencode_manager import interrupts


class _FakeSignal:
    SIGINT = 2
    SIG_IGN = 1

    def __init__(self) -> None:
        self.calls: list[tuple[int, object]] = []

    def signal(self, signum: int, handler: object) -> None:
        self.calls.append((signum, handler))


@pytest.fixture(autouse=True)
def _reset_state(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(interrupts, "_installed", False)
    monkeypatch.setattr(interrupts, "_handler", None)


def test_console_handler_swallows_ctrl_c_only() -> None:
    assert interrupts._console_ctrl_handler(interrupts.CTRL_C_EVENT) == 1
    assert interrupts._console_ctrl_handler(1) == 0


def test_ignore_ctrl_c_is_idempotent(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeSignal()
    monkeypatch.setattr(interrupts, "signal", fake)
    monkeypatch.setattr(interrupts, "_install_windows_handler", lambda: True)

    interrupts.ignore_ctrl_c()
    interrupts.ignore_ctrl_c()

    assert fake.calls == [(fake.SIGINT, fake.SIG_IGN)]
    assert interrupts._installed


def test_ignore_ctrl_c_works_when_windows_handler_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _FakeSignal()
    monkeypatch.setattr(interrupts, "signal", fake)

    def failing_handler() -> bool:
        raise OSError("no console")

    monkeypatch.setattr(interrupts, "_install_windows_handler", failing_handler)

    interrupts.ignore_ctrl_c()

    assert fake.calls == [(fake.SIGINT, fake.SIG_IGN)]
    assert interrupts._installed
