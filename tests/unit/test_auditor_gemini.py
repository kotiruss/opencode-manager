from __future__ import annotations

import threading
from pathlib import Path

import pytest

from opencode_manager import auditor
from opencode_manager.auditor_gemini import (
    GeminiAnswer,
    GeminiJudge,
    _Attempt,
    _extract_text,
    _gemini_body,
)


@pytest.fixture(autouse=True)
def _clear_gemini_models_override(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "OPM_GEMINI_MODELS_OVERRIDE",
        "OPM_GEMINI_PRIMARY_OVERRIDE",
        "OPM_AUDITOR_ALERT_SOUND_OVERRIDE",
    ):
        monkeypatch.delenv(name, raising=False)


def test_gemini_rotates_to_the_next_key_on_429() -> None:
    judge = GeminiJudge(("key-one", "key-two"), ("gemini-3.5-flash",), retry_seconds=0)
    calls: list[tuple[str, int]] = []

    def fake_attempt(model, key_index, messages):
        calls.append((model, key_index))
        if key_index == 0:
            return _Attempt("", "rate limited", 429, None, None)
        return _Attempt(
            "Риск: НИЗКИЙ — только чтение.",
            "",
            200,
            None,
            {"cost": None, "prompt_tokens": 1, "completion_tokens": 2,
             "total_tokens": 3},
        )

    judge._attempt = fake_attempt  # type: ignore[method-assign]
    answer = judge.analyze([{"role": "user", "content": "git status"}])

    assert answer.analysis.startswith("Риск: НИЗКИЙ")
    assert calls == [("gemini-3.5-flash", 0), ("gemini-3.5-flash", 1)]
    assert judge._key_penalties[("gemini-3.5-flash", 0)] > 0

    calls.clear()
    answer = judge.analyze([{"role": "user", "content": "git status"}])
    assert answer.analysis
    assert calls == [("gemini-3.5-flash", 1)]


def test_gemini_rotates_models_only_after_all_keys_fail() -> None:
    judge = GeminiJudge(
        ("key-one", "key-two"),
        ("gemini-3.5-flash", "gemini-3.1-flash-lite"),
        retry_seconds=0,
    )
    calls: list[tuple[str, int]] = []

    def fake_attempt(model, key_index, messages):
        calls.append((model, key_index))
        if model == "gemini-3.5-flash":
            return _Attempt("", "rate limited", 429, None, None)
        return _Attempt("Риск: НИЗКИЙ — только чтение.", "", 200, None, None)

    judge._attempt = fake_attempt  # type: ignore[method-assign]
    answer = judge.analyze([{"role": "user", "content": "git status"}])

    assert answer.model == "gemini-3.1-flash-lite"
    assert calls == [
        ("gemini-3.5-flash", 0),
        ("gemini-3.5-flash", 1),
        ("gemini-3.1-flash-lite", 0),
    ]
    assert judge._model_penalties["gemini-3.5-flash"] > 0


def test_gemini_reports_a_non_retryable_error_without_rotating() -> None:
    judge = GeminiJudge(("key-one", "key-two"), ("gemini-3.5-flash",), retry_seconds=0)
    calls: list[tuple[str, int]] = []

    def fake_attempt(model, key_index, messages):
        calls.append((model, key_index))
        return _Attempt("", "Gemini вернул HTTP 400.", 400, None, None)

    judge._attempt = fake_attempt  # type: ignore[method-assign]
    answer = judge.analyze([{"role": "user", "content": "git status"}])

    assert answer.analysis == ""
    assert "400" in answer.error
    assert calls == [("gemini-3.5-flash", 0)]


def test_gemini_body_uses_low_thinking_and_system_instruction() -> None:
    body = _gemini_body(
        [
            {"role": "system", "content": "system prompt"},
            {"role": "user", "content": "command"},
        ]
    )

    assert body["systemInstruction"]["parts"][0]["text"] == "system prompt"
    assert body["contents"][0]["parts"][0]["text"] == "command"
    assert body["generationConfig"]["thinkingConfig"]["thinkingLevel"] == "LOW"


def test_gemini_extract_text_ignores_thought_parts() -> None:
    data = {
        "candidates": [
            {
                "content": {
                    "parts": [
                        {"text": "thinking", "thought": True},
                        {"text": "Риск: НИЗКИЙ"},
                    ]
                }
            }
        ]
    }
    assert _extract_text(data) == "Риск: НИЗКИЙ"


def test_settings_load_separate_gemini_keys_and_models(tmp_path: Path) -> None:
    env_path = tmp_path / "global.env"
    env_path.write_text(
        "OPENROUTER_API_KEY=encrypted:OPENROUTER\n"
        "GEMINI_API_KEY_2=gemini-key-two\n"
        "GEMINI_API_KEY=gemini-key-one\n"
        "OPM_GEMINI_MODELS=gemini-3.5-flash,gemini-3.1-flash-lite\n"
        "OPM_GEMINI_QUEUE_THRESHOLD=2\n"
        "OPM_GEMINI_TIMEOUT_SEC=12\n"
        "OPM_GEMINI_RETRY_SEC=7\n",
        encoding="utf-8",
    )
    keys_path = tmp_path / "global.env.keys"
    keys_path.write_text("placeholder", encoding="utf-8")

    def fake_dotenv_values(*, stream, strict, key_files):
        values = {}
        for line in stream.read().splitlines():
            name, value = line.split("=", 1)
            values[name] = (
                "openrouter-key" if name == "OPENROUTER_API_KEY" else value
            )
        return values

    settings = auditor.load_auditor_settings(
        global_env_path=env_path,
        keys_path=keys_path,
        dotenv_values_func=fake_dotenv_values,
    )

    assert settings.api_key == "openrouter-key"
    assert settings.gemini_api_keys == ("gemini-key-one", "gemini-key-two")
    assert settings.gemini_models == (
        "gemini-3.5-flash",
        "gemini-3.1-flash-lite",
    )
    assert settings.gemini_queue_threshold == 2
    assert settings.gemini_timeout_seconds == 12
    assert settings.gemini_retry_seconds == 7
    assert "openrouter-key" not in settings.gemini_api_keys
    assert "gemini-key-one" not in (settings.api_key,)
    secrets = settings.known_secrets()
    assert "openrouter-key" in secrets
    assert "gemini-key-one" in secrets


def test_gemini_models_override_wins_over_global_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env_path = tmp_path / "global.env"
    env_path.write_text(
        "OPENROUTER_API_KEY=encrypted:OPENROUTER\n"
        "GEMINI_API_KEY_1=gemini-key-one\n"
        "OPM_GEMINI_MODELS=global-primary,global-fallback\n",
        encoding="utf-8",
    )
    keys_path = tmp_path / "global.env.keys"
    keys_path.write_text("placeholder", encoding="utf-8")

    def fake_dotenv_values(*, stream, strict, key_files):
        values = {}
        for line in stream.read().splitlines():
            name, value = line.split("=", 1)
            values[name] = (
                "openrouter-key" if name == "OPENROUTER_API_KEY" else value
            )
        return values

    monkeypatch.setenv(
        "OPM_GEMINI_MODELS_OVERRIDE",
        "gemini-3.5-flash-lite,gemini-3.1-flash-lite",
    )
    settings = auditor.load_auditor_settings(
        global_env_path=env_path,
        keys_path=keys_path,
        dotenv_values_func=fake_dotenv_values,
    )
    assert settings.gemini_models == (
        "gemini-3.5-flash-lite",
        "gemini-3.1-flash-lite",
    )
    assert settings.gemini_api_keys == ("gemini-key-one",)

    monkeypatch.setenv("OPM_GEMINI_MODELS_OVERRIDE", "")
    settings = auditor.load_auditor_settings(
        global_env_path=env_path,
        keys_path=keys_path,
        dotenv_values_func=fake_dotenv_values,
    )
    assert settings.gemini_models == ("global-primary", "global-fallback")


def test_numbered_gemini_key_names_are_loaded(
    tmp_path: Path,
) -> None:
    env_path = tmp_path / "global.env"
    env_path.write_text(
        "OPENROUTER_API_KEY=encrypted:OPENROUTER\n"
        "GEMINI_API_KEY_2=gemini-key-two\n"
        "GEMINI_API_KEY_1=gemini-key-one\n",
        encoding="utf-8",
    )
    keys_path = tmp_path / "global.env.keys"
    keys_path.write_text("placeholder", encoding="utf-8")

    def fake_dotenv_values(*, stream, strict, key_files):
        return {
            name: ("openrouter-key" if name == "OPENROUTER_API_KEY" else value)
            for name, value in (
                line.split("=", 1) for line in stream.read().splitlines()
            )
        }

    settings = auditor.load_auditor_settings(
        global_env_path=env_path,
        keys_path=keys_path,
        dotenv_values_func=fake_dotenv_values,
    )
    assert settings.gemini_api_keys == ("gemini-key-one", "gemini-key-two")


def test_gemini_primary_and_alert_sound_overrides(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env_path = tmp_path / "global.env"
    env_path.write_text(
        "OPENROUTER_API_KEY=encrypted:OPENROUTER\n"
        "GEMINI_API_KEY_1=gemini-key-one\n"
        "OPM_GEMINI_PRIMARY=0\n"
        "OPM_AUDITOR_ALERT_SOUND=1\n",
        encoding="utf-8",
    )
    keys_path = tmp_path / "global.env.keys"
    keys_path.write_text("placeholder", encoding="utf-8")

    def fake_dotenv_values(*, stream, strict, key_files):
        return {
            name: ("openrouter-key" if name == "OPENROUTER_API_KEY" else value)
            for name, value in (
                line.split("=", 1) for line in stream.read().splitlines()
            )
        }

    monkeypatch.setenv("OPM_GEMINI_PRIMARY_OVERRIDE", "1")
    monkeypatch.setenv("OPM_AUDITOR_ALERT_SOUND_OVERRIDE", "0")
    settings = auditor.load_auditor_settings(
        global_env_path=env_path,
        keys_path=keys_path,
        dotenv_values_func=fake_dotenv_values,
    )
    assert settings.gemini_primary is True
    assert settings.alert_sound is False

    monkeypatch.setenv("OPM_GEMINI_PRIMARY_OVERRIDE", "")
    monkeypatch.setenv("OPM_AUDITOR_ALERT_SOUND_OVERRIDE", "")
    settings = auditor.load_auditor_settings(
        global_env_path=env_path,
        keys_path=keys_path,
        dotenv_values_func=fake_dotenv_values,
    )
    assert settings.gemini_primary is False
    assert settings.alert_sound is True


def test_bridge_routes_overflow_requests_to_gemini(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    release_openrouter = threading.Event()
    openrouter_started = threading.Event()

    def slow_openrouter(request, settings):
        openrouter_started.set()
        release_openrouter.wait(3)
        return "Риск: НИЗКИЙ — только чтение.", ""

    class FakeGemini:
        def analyze(self, messages):
            return GeminiAnswer(
                "Риск: НИЗКИЙ — только чтение.",
                "",
                "gemini-3.5-flash",
                {
                    "cost": None,
                    "prompt_tokens": 10,
                    "completion_tokens": 5,
                    "total_tokens": 15,
                },
            )

    monkeypatch.setattr(auditor, "analyze_with_openrouter", slow_openrouter)
    bridge = auditor.AuditorBridge(
        auditor.AuditorSettings(
            api_key="openrouter-key",
            model="openrouter:free",
            fallback_models=(),
            gemini_api_keys=("gemini-key",),
            gemini_models=("gemini-3.5-flash",),
            gemini_queue_threshold=1,
            benchmark_every=0,
        ),
        on_request=lambda: None,
    )
    bridge._gemini_judge = FakeGemini()  # type: ignore[assignment]
    try:
        bridge.add_request(
            {
                "id": "request-1",
                "sessionID": "session-1",
                "action": "shell",
                "resources": ["git status"],
                "directory": str(tmp_path),
            }
        )
        assert openrouter_started.wait(2)
        bridge.add_request(
            {
                "id": "request-2",
                "sessionID": "session-1",
                "action": "shell",
                "resources": ["git diff"],
                "directory": str(tmp_path),
            }
        )
        assert bridge.snapshot()["requests"][1]["judge"] == "gemini"
        assert _wait_for(
            lambda: bridge.snapshot()["requests"][1]["status"]
            == "decision_sent"
        )
        request = bridge.snapshot()["requests"][1]
        assert request["analysis_provider"] == "gemini"
        assert request["cost"]["model"] == "gemini-3.5-flash"
    finally:
        release_openrouter.set()
        bridge.close()


def test_bridge_routes_first_request_to_gemini_when_primary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    openrouter_calls: list[str] = []

    def fake_openrouter(request, settings):
        openrouter_calls.append("called")
        return "Риск: НИЗКИЙ — только чтение.", ""

    class FakeGemini:
        def analyze(self, messages):
            return GeminiAnswer(
                "Риск: НИЗКИЙ — только чтение.",
                "",
                "gemini-3.5-flash-lite",
                {
                    "cost": None,
                    "prompt_tokens": 10,
                    "completion_tokens": 5,
                    "total_tokens": 15,
                },
            )

    monkeypatch.setattr(auditor, "analyze_with_openrouter", fake_openrouter)
    bridge = auditor.AuditorBridge(
        auditor.AuditorSettings(
            api_key="openrouter-key",
            model="openrouter:free",
            fallback_models=(),
            gemini_api_keys=("gemini-key",),
            gemini_models=("gemini-3.5-flash-lite",),
            gemini_queue_threshold=99,
            gemini_primary=True,
            benchmark_every=0,
        ),
        on_request=lambda: None,
    )
    bridge._gemini_judge = FakeGemini()  # type: ignore[assignment]
    try:
        bridge.add_request(
            {
                "id": "request-1",
                "sessionID": "session-1",
                "action": "shell",
                "resources": ["git status"],
                "directory": str(tmp_path),
            }
        )
        assert _wait_for(
            lambda: bridge.snapshot()["requests"][0]["status"]
            == "decision_sent"
        )
        request = bridge.snapshot()["requests"][0]
        assert request["analysis_provider"] == "gemini"
        assert request["cost"]["model"] == "gemini-3.5-flash-lite"
        assert openrouter_calls == []
    finally:
        bridge.close()


def _wait_for(predicate, timeout: float = 3.0) -> bool:
    import time

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return False
