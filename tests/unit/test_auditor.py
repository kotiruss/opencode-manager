from __future__ import annotations

import json
import logging
import os
import threading
import time
import urllib.request
from pathlib import Path

import pytest

from opencode_manager import auditor


@pytest.fixture(autouse=True)
def _silence_alert_sound(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep unit tests quiet; alert tests override this stub."""

    monkeypatch.setattr(auditor, "play_alert_sound", lambda: True)


@pytest.fixture(autouse=True)
def _clear_model_override(monkeypatch: pytest.MonkeyPatch) -> None:
    """The launcher-only model override must not leak between tests."""

    monkeypatch.delenv("OPM_AUDITOR_MODEL_OVERRIDE", raising=False)


def test_settings_load_allowlisted_values_from_flat_shared_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    env_path = tmp_path / "Dont Read It Please" / "global.env"
    env_path.parent.mkdir()
    env_path.write_text(
        '# ПРОЕКТ "neiro-friend"\n'
        "OPENROUTER_API_KEY=encrypted:OTHER_PROJECT_CIPHERTEXT\n"
        '# ПРОЕКТ "opencode manager"\n'
        "OPENROUTER_API_KEY=encrypted:OPM_CIPHERTEXT\n"
        "OPM_AUDITOR_MODEL=deepseek/deepseek-v4.1-flash\n"
        "OPM_AUDITOR_TIMEOUT_SEC=65\n"
        "OPM_AUDITOR_REASONING=high\n"
        "UNRELATED_SETTING=must-not-be-parsed\n",
        encoding="utf-8",
    )
    keys_path = env_path.with_name("global.env.keys")
    keys_path.write_text("test key file placeholder", encoding="utf-8")
    monkeypatch.setenv("OPENROUTER_API_KEY", "ambient-environment-key-must-not-win")
    monkeypatch.setenv("OPM_AUDITOR_ENABLED", "0")

    observed: dict[str, object] = {}

    def fake_dotenv_values(*, stream, strict, key_files):
        content = stream.read()
        observed["content"] = content
        observed["strict"] = strict
        observed["key_files"] = key_files
        values = {}
        for line in content.splitlines():
            name, _value = line.split("=", 1)
            if name == "OPENROUTER_API_KEY":
                values[name] = "decrypted-opm-only-test-key"
            elif name == "OPM_AUDITOR_MODEL":
                values[name] = "deepseek/deepseek-v4.1-flash"
            elif name == "OPM_AUDITOR_TIMEOUT_SEC":
                values[name] = "65"
            elif name == "OPM_AUDITOR_REASONING":
                values[name] = "high"
        return values

    settings = auditor.load_auditor_settings(
        global_env_path=env_path,
        keys_path=keys_path,
        dotenv_values_func=fake_dotenv_values,
    )

    assert settings.enabled is True
    assert settings.api_key == "decrypted-opm-only-test-key"
    assert settings.model == "deepseek/deepseek-v4.1-flash"
    assert settings.timeout_seconds == 65
    assert settings.reasoning == "high"
    assert settings.auto_allow_low is True
    assert settings.auto_reject_seconds == 20.0
    assert settings.cooldown_seconds == 3.0
    assert settings.benchmark_every == 25
    assert settings.rate_limit_retry_seconds == 60
    assert settings.alert_sound is True
    assert settings.key_error == ""
    assert observed["strict"] is False
    assert observed["key_files"] == [str(keys_path)]
    assert "OPM_CIPHERTEXT" in str(observed["content"])
    assert "OTHER_PROJECT_CIPHERTEXT" in str(observed["content"])
    assert "UNRELATED_SETTING" not in str(observed["content"])
    assert os.environ["OPENROUTER_API_KEY"] == "ambient-environment-key-must-not-win"
    assert "decrypted-opm-only-test-key" not in repr(settings)


def test_settings_can_disable_low_risk_auto_approval(tmp_path: Path) -> None:
    env_path = tmp_path / "global.env"
    env_path.write_text(
        "OPENROUTER_API_KEY=encrypted:KEY\n"
        "OPM_AUDITOR_AUTO_ALLOW_LOW=off\n"
        "OPM_AUDITOR_AUTO_REJECT_SEC=7\n"
        "OPM_AUDITOR_ALERT_SOUND=off\n",
        encoding="utf-8",
    )
    keys_path = tmp_path / "global.env.keys"
    keys_path.write_text("placeholder", encoding="utf-8")

    def fake_dotenv_values(*, stream, strict, key_files):
        values = {}
        for line in stream.read().splitlines():
            name, value = line.split("=", 1)
            values[name] = "decrypted-key" if name == "OPENROUTER_API_KEY" else value
        return values

    settings = auditor.load_auditor_settings(
        global_env_path=env_path,
        keys_path=keys_path,
        dotenv_values_func=fake_dotenv_values,
    )

    assert settings.api_key == "decrypted-key"
    assert settings.auto_allow_low is False
    assert settings.auto_reject_seconds == 7.0
    assert settings.alert_sound is False


def test_smart_cooldown_setting_is_parsed_and_clamped(tmp_path: Path) -> None:
    env_path = tmp_path / "global.env"
    env_path.write_text(
        "OPENROUTER_API_KEY=encrypted:KEY\n"
        "OPM_AUDITOR_COOLDOWN_SEC=6.5\n"
        "OPM_AUDITOR_BENCHMARK_EVERY=7\n"
        "OPM_AUDITOR_RATE_LIMIT_RETRY_SEC=45\n",
        encoding="utf-8",
    )
    keys_path = tmp_path / "global.env.keys"
    keys_path.write_text("placeholder", encoding="utf-8")

    def fake_dotenv_values(*, stream, strict, key_files):
        values = {}
        for line in stream.read().splitlines():
            name, value = line.split("=", 1)
            values[name] = "decrypted-key" if name == "OPENROUTER_API_KEY" else value
        return values

    settings = auditor.load_auditor_settings(
        global_env_path=env_path,
        keys_path=keys_path,
        dotenv_values_func=fake_dotenv_values,
    )
    assert settings.cooldown_seconds == 6.5
    assert settings.benchmark_every == 7
    assert settings.rate_limit_retry_seconds == 45

    env_path.write_text(
        "OPENROUTER_API_KEY=encrypted:KEY\n"
        "OPM_AUDITOR_COOLDOWN_SEC=600\n"
        "OPM_AUDITOR_BENCHMARK_EVERY=99999\n"
        "OPM_AUDITOR_RATE_LIMIT_RETRY_SEC=9999\n",
        encoding="utf-8",
    )
    settings = auditor.load_auditor_settings(
        global_env_path=env_path,
        keys_path=keys_path,
        dotenv_values_func=fake_dotenv_values,
    )
    assert settings.cooldown_seconds == 60.0
    assert settings.benchmark_every == 10_000
    assert settings.rate_limit_retry_seconds == 300


def test_settings_do_not_fall_back_to_environment_or_local_dotenv(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    projects_root = tmp_path / "Projects"
    project_root = projects_root / "opencode manager"
    project_root.mkdir(parents=True)
    (project_root / ".env").write_text(
        "OPENROUTER_API_KEY=local-dotenv-must-not-be-read\n", encoding="utf-8"
    )
    env_path = tmp_path / "global.env"
    env_path.write_text(
        '# ПРОЕКТ "opencode manager"\nOTHER_SETTING=not-an-api-key\n',
        encoding="utf-8",
    )
    keys_path = tmp_path / "global.env.keys"
    keys_path.write_text("placeholder", encoding="utf-8")
    monkeypatch.setenv("OPENROUTER_API_KEY", "ambient-key-must-not-be-used")

    def forbidden_parser(**_kwargs):
        raise AssertionError(
            "Dotenvx must not be called when no allowlisted key exists"
        )

    settings = auditor.load_auditor_settings(
        global_env_path=env_path,
        keys_path=keys_path,
        dotenv_values_func=forbidden_parser,
    )

    assert settings.api_key == ""
    assert settings.key_error
    assert settings.enabled is True


def test_settings_read_key_regardless_of_section_layout(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    env_path = tmp_path / "global.env"
    env_path.write_text(
        "OPENROUTER_API_KEY=encrypted:GLOBAL_CIPHERTEXT\n"
        "OPM_AUDITOR_MODEL=global/model\n"
        '# ПРОЕКТ "neiro-friend"\n'
        "OPENROUTER_API_KEY=encrypted:OTHER_PROJECT_CIPHERTEXT\n",
        encoding="utf-8",
    )
    keys_path = tmp_path / "global.env.keys"
    keys_path.write_text("test key file placeholder", encoding="utf-8")
    monkeypatch.setenv("OPENROUTER_API_KEY", "ambient-key-must-not-win")

    observed: dict[str, object] = {}

    def fake_dotenv_values(*, stream, strict, key_files):
        content = stream.read()
        observed["content"] = content
        observed["key_files"] = key_files
        values = {}
        for line in content.splitlines():
            name, _value = line.split("=", 1)
            if name == "OPENROUTER_API_KEY":
                values[name] = "decrypted-global-key"
            elif name == "OPM_AUDITOR_MODEL":
                values[name] = "global/model"
        return values

    settings = auditor.load_auditor_settings(
        global_env_path=env_path,
        keys_path=keys_path,
        dotenv_values_func=fake_dotenv_values,
    )

    assert settings.api_key == "decrypted-global-key"
    assert settings.model == "global/model"
    assert settings.key_error == ""
    assert observed["key_files"] == [str(keys_path)]
    assert "GLOBAL_CIPHERTEXT" in str(observed["content"])
    assert "OTHER_PROJECT_CIPHERTEXT" in str(observed["content"])
    assert "ambient-key-must-not-win" not in settings.api_key


def test_process_model_override_wins_over_global_env(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    env_path = tmp_path / "global.env"
    env_path.write_text(
        "OPENROUTER_API_KEY=encrypted:GLOBAL_CIPHERTEXT\n"
        "OPM_AUDITOR_MODEL=global/model\n",
        encoding="utf-8",
    )
    keys_path = tmp_path / "global.env.keys"
    keys_path.write_text("test key file placeholder", encoding="utf-8")

    def fake_dotenv_values(*, stream, strict, key_files):
        return {
            "OPENROUTER_API_KEY": "decrypted-global-key",
            "OPM_AUDITOR_MODEL": "global/model",
        }

    monkeypatch.setenv(
        "OPM_AUDITOR_MODEL_OVERRIDE", "particle-ai/particle-1:free"
    )
    settings = auditor.load_auditor_settings(
        global_env_path=env_path,
        keys_path=keys_path,
        dotenv_values_func=fake_dotenv_values,
    )
    assert settings.model == "particle-ai/particle-1:free"

    monkeypatch.setenv("OPM_AUDITOR_MODEL_OVERRIDE", "")
    settings = auditor.load_auditor_settings(
        global_env_path=env_path,
        keys_path=keys_path,
        dotenv_values_func=fake_dotenv_values,
    )
    assert settings.model == "global/model"


def test_missing_global_env_file_is_reported(
    tmp_path: Path,
) -> None:
    settings = auditor.load_auditor_settings(
        global_env_path=tmp_path / "missing.env",
        keys_path=tmp_path / "global.env.keys",
        projects_env_path=tmp_path / "missing_projects.env",
        dotenv_values_func=lambda **_kwargs: pytest.fail("must not decrypt"),
    )

    assert settings.api_key == ""
    assert "global.env" in settings.key_error


def test_missing_global_env_uses_plain_projects_env_without_dotenvx(
    tmp_path: Path,
) -> None:
    projects_env = tmp_path / "projects.env"
    projects_env.write_text(
        "OPENROUTER_API_KEY=plain-fallback-key\n"
        "OPM_AUDITOR_MODEL=fallback/model:free\n"
        "UNRELATED_SETTING=must-not-be-used\n",
        encoding="utf-8",
    )
    settings = auditor.load_auditor_settings(
        global_env_path=tmp_path / "missing.env",
        keys_path=tmp_path / "missing.keys",
        projects_env_path=projects_env,
        dotenv_values_func=lambda **_kwargs: pytest.fail(
            "dotenvx must not be called for the plain fallback"
        ),
    )

    assert settings.api_key == "plain-fallback-key"
    assert settings.model == "fallback/model:free"
    assert settings.key_error == ""


def test_encrypted_global_env_falls_back_when_key_is_missing(
    tmp_path: Path,
) -> None:
    env_path = tmp_path / "global.env"
    env_path.write_text(
        "OPENROUTER_API_KEY=encrypted:CIPHERTEXT\n", encoding="utf-8"
    )
    projects_env = tmp_path / "projects.env"
    projects_env.write_text(
        "OPENROUTER_API_KEY=temporary-key\n", encoding="utf-8"
    )
    settings = auditor.load_auditor_settings(
        global_env_path=env_path,
        keys_path=tmp_path / "missing.keys",
        projects_env_path=projects_env,
        dotenv_values_func=lambda **_kwargs: pytest.fail(
            "dotenvx must not be called without a key file"
        ),
    )

    assert settings.api_key == "temporary-key"
    assert settings.key_error == ""


def test_global_env_value_wins_over_projects_env(
    tmp_path: Path,
) -> None:
    env_path = tmp_path / "global.env"
    env_path.write_text(
        "OPENROUTER_API_KEY=encrypted:CIPHERTEXT\n", encoding="utf-8"
    )
    keys_path = tmp_path / "global.env.keys"
    keys_path.write_text("placeholder", encoding="utf-8")
    projects_env = tmp_path / "projects.env"
    projects_env.write_text(
        "OPENROUTER_API_KEY=fallback-key\n", encoding="utf-8"
    )
    settings = auditor.load_auditor_settings(
        global_env_path=env_path,
        keys_path=keys_path,
        projects_env_path=projects_env,
        dotenv_values_func=lambda **_kwargs: {
            "OPENROUTER_API_KEY": "global-key"
        },
    )

    assert settings.api_key == "global-key"


def test_missing_dotenvx_key_file_is_reported_without_reading_secret(
    tmp_path: Path,
) -> None:
    env_path = tmp_path / "global.env"
    env_path.write_text(
        '# ПРОЕКТ "opencode manager"\nOPENROUTER_API_KEY=encrypted:ciphertext\n',
        encoding="utf-8",
    )
    settings = auditor.load_auditor_settings(
        global_env_path=env_path,
        keys_path=tmp_path / "missing.keys",
        projects_env_path=tmp_path / "missing_projects.env",
        dotenv_values_func=lambda **_kwargs: pytest.fail(
            "must not decrypt without key file"
        ),
    )
    assert settings.api_key == ""
    assert "global.env.keys" in settings.key_error


def test_settings_default_to_nemotron_and_free_fallbacks(
    tmp_path: Path,
) -> None:
    env_path = tmp_path / "global.env"
    env_path.write_text("OPENROUTER_API_KEY=encrypted:KEY\n", encoding="utf-8")
    keys_path = tmp_path / "global.env.keys"
    keys_path.write_text("placeholder", encoding="utf-8")

    def fake_dotenv_values(*, stream, strict, key_files):
        return {"OPENROUTER_API_KEY": "test-key"}

    settings = auditor.load_auditor_settings(
        global_env_path=env_path,
        keys_path=keys_path,
        dotenv_values_func=fake_dotenv_values,
    )

    assert settings.model == "nvidia/nemotron-3.5-super-vl:free"
    assert settings.reasoning == "low"
    assert settings.fallback_models == auditor.DEFAULT_FALLBACK_MODELS


def test_settings_parse_custom_fallbacks_and_allow_disabling_them(
    tmp_path: Path,
) -> None:
    env_path = tmp_path / "global.env"
    keys_path = tmp_path / "global.env.keys"
    keys_path.write_text("placeholder", encoding="utf-8")

    def fake_dotenv_values(*, stream, strict, key_files):
        values = {}
        for line in stream.read().splitlines():
            name, value = line.split("=", 1)
            values[name] = "test-key" if name == "OPENROUTER_API_KEY" else value
        return values

    env_path.write_text(
        "OPENROUTER_API_KEY=encrypted:KEY\n"
        "OPM_AUDITOR_FALLBACK_MODELS=a:free, b:free\n",
        encoding="utf-8",
    )
    settings = auditor.load_auditor_settings(
        global_env_path=env_path,
        keys_path=keys_path,
        dotenv_values_func=fake_dotenv_values,
    )
    assert settings.fallback_models == ("a:free", "b:free")

    env_path.write_text(
        "OPENROUTER_API_KEY=encrypted:KEY\n"
        "OPM_AUDITOR_FALLBACK_MODELS=off\n",
        encoding="utf-8",
    )
    settings = auditor.load_auditor_settings(
        global_env_path=env_path,
        keys_path=keys_path,
        dotenv_values_func=fake_dotenv_values,
    )
    assert settings.fallback_models == ()


def test_model_chain_keeps_order_and_deduplicates() -> None:
    settings = auditor.AuditorSettings(
        model="a:free", fallback_models=("b:free", "a:free", "c:free")
    )
    assert auditor._model_chain(settings) == ["a:free", "b:free", "c:free"]


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (429, True),
        (503, True),
        (404, True),
        (401, False),
        (400, False),
    ],
)
def test_should_try_next_model(status: int, expected: bool) -> None:
    assert auditor._should_try_next_model(status) is expected


@pytest.mark.parametrize(
    ("command", "base", "expected"),
    [
        ("Get-ChildItem", "low", "low"),
        ("python -m pytest", "low", "low"),
        ("Invoke-Expression $payload", "low", "medium"),
        ("powershell -EncodedCommand QUJD", "minimal", "medium"),
        ("reg add HKLM\\Software\\Test", "low", "medium"),
        ("Invoke-WebRequest https://example.com", "low", "medium"),
        ("Invoke-Expression $payload", "high", "high"),
        ("Invoke-Expression $payload", "", ""),
    ],
)
def test_reasoning_escalates_only_for_complex_commands(
    command: str, base: str, expected: str
) -> None:
    assert (
        auditor._escalate_reasoning({"resources": [command]}, base) == expected
    )


def test_analysis_falls_back_to_the_next_free_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = auditor.AuditorSettings(
        api_key="test-key",
        model="primary:free",
        fallback_models=("fallback:free",),
    )
    calls: list[str] = []

    def fake_attempt(settings, *, model, **kwargs):
        calls.append(model)
        if model == "primary:free":
            return "", "OpenRouter вернул HTTP 429.", True
        return "Риск: НИЗКИЙ — только чтение.", "", False

    monkeypatch.setattr(auditor, "_openrouter_attempt", fake_attempt)
    analysis, error = auditor.analyze_with_openrouter(
        {"resources": ["git status"]}, settings
    )

    assert analysis.startswith("Риск: НИЗКИЙ")
    assert error == ""
    assert calls == ["primary:free", "fallback:free"]
    assert auditor.take_last_openrouter_model() == "fallback:free"


def test_script_paths_are_extracted_without_command_prefixes() -> None:
    assert auditor._script_path_candidates("python script.py") == ["script.py"]
    assert auditor._script_path_candidates("powershell -File .\\cleanup.ps1") == [
        ".\\cleanup.ps1"
    ]
    assert auditor._script_path_candidates('node "tools\\build script.js"') == [
        "tools\\build script.js"
    ]
    assert auditor._script_path_candidates('python -c "print(1)"') == []


def test_command_and_script_redaction_covers_secret_flags_and_known_tokens() -> None:
    text = (
        'curl --api-key sk-or-v1-abcdefghijklmnopqrst '
        '-H "Authorization: Bearer example-bearer-token" '
        'https://user:password@example.com/api'
    )
    redacted = auditor.redact_sensitive_text(text)
    assert "sk-or-v1-abcdefghijklmnopqrst" not in redacted
    assert "example-bearer-token" not in redacted
    assert "user:password@" not in redacted
    assert "[REDACTED]" in redacted or "[REDACTED_TOKEN]" in redacted


def test_exact_opm_api_key_is_redacted_from_commands_scripts_and_hashes(
    tmp_path: Path,
) -> None:
    import hashlib

    secret = "my-special-opm-api-key-value"
    script = tmp_path / "tool.py"
    original = f'API_VALUE = "{secret}"\nprint("ok")\n'
    script.write_text(original, encoding="utf-8")

    inspected = auditor.inspect_local_scripts(
        ["python tool.py"], str(tmp_path), known_secrets=(secret,)
    )
    safe_source = inspected[0]["content"]

    assert secret not in safe_source
    assert "[OPM CREDENTIAL REDACTED]" in safe_source
    assert inspected[0]["sha256"] != hashlib.sha256(
        original.encode("utf-8")
    ).hexdigest()
    prompt = auditor._analysis_prompt(
        {
            "resources": [f"Write-Output {secret}"],
            "directory": str(tmp_path),
            "scripts": inspected,
        },
        known_secrets=(secret,),
    )
    assert secret not in prompt[1]["content"]
    assert "[OPM CREDENTIAL REDACTED]" in prompt[1]["content"]


def test_quoted_inline_command_still_finds_referenced_script_path() -> None:
    paths = auditor._script_path_candidates(
        r'powershell -Command "Get-Content .\cleanup.ps1 | Out-String"'
    )
    assert r".\cleanup.ps1" in paths


def test_local_script_is_inspected_and_obvious_secrets_are_redacted(
    tmp_path: Path,
) -> None:
    script = tmp_path / "cleanup.py"
    script.write_text(
        'import os\nAPI_KEY = "example-secret-value"\nprint("cleanup")\n',
        encoding="utf-8",
    )

    inspected = auditor.inspect_local_scripts(["python cleanup.py"], str(tmp_path))

    assert len(inspected) == 1
    assert inspected[0]["status"] == "inspected"
    assert inspected[0]["hash_scope"] == "full_redacted_content"
    assert "example-secret-value" not in inspected[0]["content"]
    assert "[REDACTED]" in inspected[0]["content"]


def test_local_javascript_import_is_resolved_relative_to_script(
    tmp_path: Path,
) -> None:
    script_dir = tmp_path / "tools"
    script_dir.mkdir()
    entry = script_dir / "entry.js"
    helper = script_dir / "helper.js"
    entry.write_text('import { run } from "./helper.js";\nrun();\n', encoding="utf-8")
    helper.write_text('export function run() { return "ok"; }\n', encoding="utf-8")

    inspected = auditor.inspect_local_scripts(["node tools/entry.js"], str(tmp_path))

    assert [Path(item["path"]) for item in inspected] == [
        Path("tools/entry.js"),
        Path("tools/helper.js"),
    ]
    assert all(item["status"] == "inspected" for item in inspected)


def test_external_script_is_inspected_without_following_imports(
    tmp_path: Path,
) -> None:
    outside = tmp_path.parent / "opm_outside_script.py"
    helper = tmp_path.parent / "opm_outside_helper.py"
    outside.write_text(
        "import opm_outside_helper\nraise SystemExit(99)\n", encoding="utf-8"
    )
    helper.write_text("HELPER = 1\n", encoding="utf-8")
    try:
        inspected = auditor.inspect_local_scripts(
            [f"python {outside}"], str(tmp_path)
        )
        assert len(inspected) == 1
        assert inspected[0]["status"] == "inspected_external"
        assert "SystemExit(99)" in inspected[0]["content"]
        assert Path(inspected[0]["path"]) == outside.resolve()
    finally:
        outside.unlink(missing_ok=True)
        helper.unlink(missing_ok=True)


def test_external_sensitive_script_is_denied(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    outside = tmp_path.parent / "opm_external_secret.py"
    outside.write_text("SECRET = 'value'\n", encoding="utf-8")
    monkeypatch.setattr(auditor, "is_sensitive_path", lambda path: True)
    try:
        inspected = auditor.inspect_local_scripts(
            [f"python {outside}"], str(tmp_path)
        )
        assert inspected[0]["status"] == "denied_sensitive_file"
        assert inspected[0]["content"] == ""
    finally:
        outside.unlink(missing_ok=True)


def test_dynamic_execution_markers_are_included_in_ai_input() -> None:
    messages = auditor._analysis_prompt(
        {"resources": ["powershell -EncodedCommand QUJD"], "scripts": []}
    )
    payload = json.loads(messages[1]["content"].split("\n", 1)[1])
    assert "-EncodedCommand" in payload["dynamic_or_remote_execution_markers"]


def test_openrouter_key_is_only_in_authorization_header(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secret = "sk-or-v1-test-value-that-must-not-enter-body"
    captured: dict[str, object] = {}

    class FakeResponse:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self, _limit: int) -> bytes:
            return json.dumps(
                {"choices": [{"message": {"content": "Анализ завершён."}}]}
            ).encode("utf-8")

    class FakeOpener:
        def open(self, request, timeout):
            captured["request"] = request
            captured["timeout"] = timeout
            return FakeResponse()

    def fake_build_opener(*handlers):
        captured["handlers"] = handlers
        return FakeOpener()

    monkeypatch.setattr(auditor.urllib.request, "build_opener", fake_build_opener)
    settings = auditor.AuditorSettings(api_key=secret, timeout_seconds=23)
    analysis, error = auditor.analyze_with_openrouter(
        {
            "action": "shell",
            "resources": [f"Write-Output {secret}"],
            "scripts": [],
        },
        settings,
    )

    request = captured["request"]
    assert isinstance(request, urllib.request.Request)
    assert request.get_header("Authorization") == f"Bearer {secret}"
    assert secret not in request.data.decode("utf-8")
    assert secret not in analysis
    assert error == ""
    assert captured["timeout"] == 23
    handlers = captured["handlers"]
    assert any(
        isinstance(item, urllib.request.ProxyHandler) and not item.proxies
        for item in handlers
    )
    redirect = next(
        item for item in handlers if isinstance(item, auditor._NoRedirectHandler)
    )
    assert (
        redirect.redirect_request(
            request, None, 302, "Found", {}, "https://evil.example/"
        )
        is None
    )


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("", ""),
        ("   ", ""),
        ("off", ""),
        ("0", ""),
        ("disabled", ""),
        ("on", "enabled"),
        ("auto", "enabled"),
        ("high", "high"),
        ("HIGH", "high"),
        ("effort:medium", "medium"),
        ("max_tokens:2048", "max_tokens:2048"),
        ("tokens:512", "max_tokens:512"),
        ("2048", "max_tokens:2048"),
        ("0", ""),
        ("100001", ""),
        ("max_tokens:abc", ""),
        ("nonsense", ""),
        ("effort:extreme", ""),
    ],
)
def test_reasoning_setting_is_normalised(raw: str, expected: str) -> None:
    assert auditor.normalise_reasoning(raw) == expected


def test_reasoning_is_sent_to_openrouter(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, object] = {}

    class FakeResponse:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self, _limit: int) -> bytes:
            return json.dumps(
                {"choices": [{"message": {"content": "ok"}}]}
            ).encode("utf-8")

    class FakeOpener:
        def open(self, request, timeout):
            captured["body"] = json.loads(request.data.decode("utf-8"))
            return FakeResponse()

    monkeypatch.setattr(
        auditor.urllib.request,
        "build_opener",
        lambda *handlers: FakeOpener(),
    )

    analysis, error = auditor.analyze_with_openrouter(
        {"action": "shell", "resources": ["git status"], "scripts": []},
        auditor.AuditorSettings(api_key="key", reasoning="high"),
    )

    assert (analysis, error) == ("ok", "")
    body = captured["body"]
    assert body["reasoning"] == {"effort": "high"}
    assert body["max_tokens"] == auditor.REASONING_MAX_TOKENS


def test_reasoning_token_budget_extends_total_budget() -> None:
    assert auditor._reasoning_request("max_tokens:2048") == {"max_tokens": 2048}
    assert auditor._completion_budget("max_tokens:2048") == (
        2048 + auditor.DEFAULT_AUDITOR_MAX_TOKENS
    )
    assert auditor._completion_budget("enabled") == auditor.REASONING_MAX_TOKENS
    assert auditor._completion_budget("") == auditor.DEFAULT_AUDITOR_MAX_TOKENS


def test_off_reasoning_sends_no_reasoning_field(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}

    class FakeResponse:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self, _limit: int) -> bytes:
            return json.dumps(
                {"choices": [{"message": {"content": "ok"}}]}
            ).encode("utf-8")

    class FakeOpener:
        def open(self, request, timeout):
            captured["body"] = json.loads(request.data.decode("utf-8"))
            return FakeResponse()

    monkeypatch.setattr(
        auditor.urllib.request,
        "build_opener",
        lambda *handlers: FakeOpener(),
    )

    auditor.analyze_with_openrouter(
        {"action": "shell", "resources": ["git status"], "scripts": []},
        auditor.AuditorSettings(api_key="key"),
    )

    body = captured["body"]
    assert "reasoning" not in body
    assert body["max_tokens"] == auditor.DEFAULT_AUDITOR_MAX_TOKENS


def test_reasoning_only_response_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeResponse:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self, _limit: int) -> bytes:
            return json.dumps(
                {
                    "choices": [
                        {
                            "message": {
                                "reasoning": "step one, step two",
                            }
                        }
                    ]
                }
            ).encode("utf-8")

    class FakeOpener:
        def open(self, request, timeout):
            return FakeResponse()

    monkeypatch.setattr(
        auditor.urllib.request,
        "build_opener",
        lambda *handlers: FakeOpener(),
    )

    analysis, error = auditor.analyze_with_openrouter(
        {"action": "shell", "resources": ["git status"], "scripts": []},
        auditor.AuditorSettings(api_key="key", reasoning="enabled"),
    )

    assert error == ""
    assert "step one" in analysis


def test_bridge_caps_permission_resources_before_ui_and_analysis(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        auditor.AuditorBridge,
        "_analyse_request",
        lambda self, key, generation: None,
    )
    bridge = auditor.AuditorBridge(
        auditor.AuditorSettings(), on_request=lambda: None
    )
    try:
        bridge.add_request(
            {
                "id": "request-1",
                "sessionID": "session-1",
                "action": "shell",
                "resources": ["X" * (auditor.MAX_PERMISSION_RESOURCE_CHARS + 10)],
                "directory": str(tmp_path),
            }
        )
        request = bridge.snapshot()["requests"][0]
        assert len(request["resources"][0]) == auditor.MAX_PERMISSION_RESOURCE_CHARS
        assert "RESOURCE LIMIT" in request["resources"][-1]
    finally:
        bridge.close()


def test_bridge_reviews_full_command_instead_of_scanner_resources(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        auditor.AuditorBridge,
        "_analyse_request",
        lambda self, key, generation: None,
    )
    (tmp_path / "notes.txt").write_text("heredoc body note", encoding="utf-8")
    full_command = "python - <<'PY'\nprint('hello')\nPY\ncat notes.txt"
    bridge = auditor.AuditorBridge(
        auditor.AuditorSettings(), on_request=lambda: None
    )
    try:
        bridge.add_request(
            {
                "id": "request-1",
                "sessionID": "session-1",
                "action": "shell",
                "resources": ["python -"],
                "command": full_command,
                "directory": str(tmp_path),
            }
        )
        request = bridge.snapshot()["requests"][0]
        assert request["resources"] == [full_command]
        assert "print('hello')" in request["resources"][0]
        assert any(
            item["path"] == "notes.txt" for item in request["referenced_files"]
        )
        user = auditor._analysis_prompt(request)[1]["content"]
        assert "print('hello')" in user
    finally:
        bridge.close()


def test_bridge_truncates_oversized_full_command(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        auditor.AuditorBridge,
        "_analyse_request",
        lambda self, key, generation: None,
    )
    bridge = auditor.AuditorBridge(
        auditor.AuditorSettings(), on_request=lambda: None
    )
    try:
        bridge.add_request(
            {
                "id": "request-1",
                "sessionID": "session-1",
                "action": "shell",
                "resources": ["python -"],
                "command": "A" * (auditor.MAX_PERMISSION_COMMAND_CHARS + 10),
                "directory": str(tmp_path),
            }
        )
        request = bridge.snapshot()["requests"][0]
        assert len(request["resources"][0]) == auditor.MAX_PERMISSION_COMMAND_CHARS
        assert "COMMAND LIMIT" in request["resources"][-1]
    finally:
        bridge.close()


def _wait_for(predicate, timeout: float = 3.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return False


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Риск: НИЗКИЙ — только чтение", "low"),
        ("1. **Риск: низкий** — команда читает файлы", "low"),
        ("«Риск — НИЗКИЙ»", "low"),
        ("- Риск: низкий — только чтение", "low"),
        ("2) **Риск: НИЗКИЙ** — чтение", "low"),
        ("Команда печатает «Риск: НИЗКИЙ» и завершается.", ""),
        ("Риск: СРЕДНИЙ — меняет файлы", "medium"),
        ("Риск: ВЫСОКИЙ — удаляет каталог", "high"),
        ("Риск: НЕИЗВЕСТЕН — нет данных", "unknown"),
        ("Risk: LOW — read-only", "low"),
        ("Risk: MEDIUM — writes a file", "medium"),
        ("Risk: HIGH — deletes data", "high"),
        ("Risk: UNKNOWN — no data", "unknown"),
        ("Вердикта нет", ""),
        ("", ""),
    ],
)
def test_extract_risk_level_handles_model_formatting(
    text: str, expected: str
) -> None:
    assert auditor.extract_risk_level(text) == expected


def _add_shell_request(bridge: auditor.AuditorBridge, tmp_path: Path) -> str:
    bridge.add_request(
        {
            "id": "request-1",
            "sessionID": "session-1",
            "action": "shell",
            "resources": ["git status"],
            "directory": str(tmp_path),
        }
    )
    return "session-1:request-1"


def test_low_risk_analysis_is_approved_once_automatically(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        auditor,
        "analyze_with_openrouter",
        lambda request, settings: (
            "Риск: НИЗКИЙ — команда только читает файлы.\n"
            "Показывает состояние репозитория. Только чтение.",
            "",
        ),
    )
    bridge = auditor.AuditorBridge(
        auditor.AuditorSettings(api_key="key"), on_request=lambda: None
    )
    try:
        key = _add_shell_request(bridge, tmp_path)
        assert _wait_for(
            lambda: (bridge.get_plugin_decision(key) or {}).get("decision") == "once"
        )
        request = bridge.snapshot()["requests"][0]
        assert request["status"] == "decision_sent"
        assert request["decision"] == "once"
        assert request["auto_decision"] == "low_risk"

        bridge.mark_replied(
            {"sessionID": "session-1", "requestID": "request-1", "reply": "once"}
        )
        assert bridge.snapshot()["requests"][0]["status"] == "approved_once"
    finally:
        bridge.close()


@pytest.mark.parametrize(
    "analysis",
    [
        "Риск: СРЕДНИЙ — команда что-то меняет.",
        "Риск: ВЫСОКИЙ — команда удаляет каталог.",
        "Риск: НЕИЗВЕСТЕН — недостаточно данных.",
        auditor.REASONING_ONLY_PREFIX
        + ", только рассуждение:\n\nРиск: НИЗКИЙ — предположение.",
    ],
)
def test_non_low_or_incomplete_analysis_waits_for_the_user(
    analysis: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        auditor,
        "analyze_with_openrouter",
        lambda request, settings: (analysis, ""),
    )
    bridge = auditor.AuditorBridge(
        auditor.AuditorSettings(api_key="key"), on_request=lambda: None
    )
    try:
        key = _add_shell_request(bridge, tmp_path)
        assert _wait_for(
            lambda: bridge.snapshot()["requests"][0]["status"] == "waiting"
        )
        assert bridge.get_plugin_decision(key)["decision"] == ""
        request = bridge.snapshot()["requests"][0]
        assert request["decision"] == ""
        assert request["auto_decision"] == ""
    finally:
        bridge.close()


def test_auto_allow_low_can_be_disabled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        auditor,
        "analyze_with_openrouter",
        lambda request, settings: ("Риск: НИЗКИЙ — только чтение", ""),
    )
    bridge = auditor.AuditorBridge(
        auditor.AuditorSettings(api_key="key", auto_allow_low=False),
        on_request=lambda: None,
    )
    try:
        key = _add_shell_request(bridge, tmp_path)
        assert _wait_for(
            lambda: bridge.snapshot()["requests"][0]["status"] == "waiting"
        )
        assert bridge.get_plugin_decision(key)["decision"] == ""
    finally:
        bridge.close()


def test_non_low_analysis_is_auto_rejected_after_the_timeout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        auditor,
        "analyze_with_openrouter",
        lambda request, settings: ("Риск: СРЕДНИЙ — команда меняет файлы", ""),
    )
    bridge = auditor.AuditorBridge(
        auditor.AuditorSettings(api_key="key", auto_reject_seconds=0.2),
        on_request=lambda: None,
    )
    try:
        key = _add_shell_request(bridge, tmp_path)
        assert _wait_for(
            lambda: (bridge.get_plugin_decision(key) or {}).get("decision")
            == "reject"
        )
        decision = bridge.get_plugin_decision(key)
        assert decision["message"] == auditor.AUTO_REJECT_MESSAGE
        request = bridge.snapshot()["requests"][0]
        assert request["status"] == "decision_sent"
        assert request["decision"] == "reject"
        assert request["auto_decision"] == "non_low_risk_timeout"
    finally:
        bridge.close()


def test_non_low_analysis_plays_alert_sound(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[bool] = []
    monkeypatch.setattr(
        auditor,
        "analyze_with_openrouter",
        lambda request, settings: ("Риск: СРЕДНИЙ — команда меняет файлы", ""),
    )
    monkeypatch.setattr(
        auditor, "play_alert_sound", lambda: calls.append(True) or True
    )
    bridge = auditor.AuditorBridge(
        auditor.AuditorSettings(api_key="key", auto_reject_seconds=0.2),
        on_request=lambda: None,
    )
    try:
        _add_shell_request(bridge, tmp_path)
        assert _wait_for(lambda: bool(calls))
        assert len(calls) == 1
        assert bridge.snapshot()["requests"][0]["alert_sent"] is True
    finally:
        bridge.close()


def test_low_analysis_does_not_play_alert_sound(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[bool] = []
    monkeypatch.setattr(
        auditor,
        "analyze_with_openrouter",
        lambda request, settings: ("Риск: НИЗКИЙ — только чтение", ""),
    )
    monkeypatch.setattr(
        auditor, "play_alert_sound", lambda: calls.append(True) or True
    )
    bridge = auditor.AuditorBridge(
        auditor.AuditorSettings(api_key="key", auto_allow_low=False),
        on_request=lambda: None,
    )
    try:
        key = _add_shell_request(bridge, tmp_path)
        assert _wait_for(
            lambda: bridge.snapshot()["requests"][0]["status"] == "waiting"
        )
        time.sleep(0.15)
        assert calls == []
        assert bridge.get_plugin_decision(key)["decision"] == ""
    finally:
        bridge.close()


def test_alert_sound_can_be_disabled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[bool] = []
    monkeypatch.setattr(
        auditor,
        "analyze_with_openrouter",
        lambda request, settings: ("Риск: ВЫСОКИЙ — команда удаляет каталог", ""),
    )
    monkeypatch.setattr(
        auditor, "play_alert_sound", lambda: calls.append(True) or True
    )
    bridge = auditor.AuditorBridge(
        auditor.AuditorSettings(api_key="key", alert_sound=False),
        on_request=lambda: None,
    )
    try:
        _add_shell_request(bridge, tmp_path)
        assert _wait_for(
            lambda: bridge.snapshot()["requests"][0]["status"] == "waiting"
        )
        time.sleep(0.15)
        assert calls == []
        assert "alert_sent" not in bridge.snapshot()["requests"][0]
    finally:
        bridge.close()


@pytest.mark.parametrize(
    ("analysis", "error"),
    [
        ("", "OpenRouter вернул пустой анализ."),
        ("Риск: НЕИЗВЕСТЕН — недостаточно данных.", ""),
        (
            auditor.REASONING_ONLY_PREFIX
            + ", только рассуждение:\n\nРиск: НИЗКИЙ — предположение.",
            "",
        ),
    ],
)
def test_unverified_analysis_is_auto_rejected_after_the_timeout(
    analysis: str,
    error: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        auditor,
        "analyze_with_openrouter",
        lambda request, settings: (analysis, error),
    )
    bridge = auditor.AuditorBridge(
        auditor.AuditorSettings(api_key="key", auto_reject_seconds=0.2),
        on_request=lambda: None,
    )
    try:
        key = _add_shell_request(bridge, tmp_path)
        assert _wait_for(
            lambda: (bridge.get_plugin_decision(key) or {}).get("decision")
            == "reject"
        )
        assert bridge.get_plugin_decision(key)["message"] == (
            auditor.AUTO_REJECT_MESSAGE
        )
    finally:
        bridge.close()


def test_low_analysis_does_not_get_the_auto_reject_timer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        auditor,
        "analyze_with_openrouter",
        lambda request, settings: ("Риск: НИЗКИЙ — только чтение", ""),
    )
    bridge = auditor.AuditorBridge(
        auditor.AuditorSettings(
            api_key="key", auto_allow_low=False, auto_reject_seconds=0.15
        ),
        on_request=lambda: None,
    )
    try:
        key = _add_shell_request(bridge, tmp_path)
        assert _wait_for(
            lambda: bridge.snapshot()["requests"][0]["status"] == "waiting"
        )
        time.sleep(0.3)
        assert bridge.snapshot()["requests"][0]["status"] == "waiting"
        assert bridge.get_plugin_decision(key)["decision"] == ""
    finally:
        bridge.close()


def test_manual_decision_wins_over_the_auto_reject_timer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        auditor,
        "analyze_with_openrouter",
        lambda request, settings: ("Риск: ВЫСОКИЙ — команда удаляет каталог", ""),
    )
    bridge = auditor.AuditorBridge(
        auditor.AuditorSettings(api_key="key", auto_reject_seconds=0.25),
        on_request=lambda: None,
    )
    try:
        key = _add_shell_request(bridge, tmp_path)
        assert _wait_for(
            lambda: bridge.snapshot()["requests"][0]["status"] == "waiting"
        )
        assert bridge.set_decision(key, "once")
        time.sleep(0.4)
        assert bridge.get_plugin_decision(key)["decision"] == "once"
        assert bridge.snapshot()["requests"][0]["auto_decision"] == ""
    finally:
        bridge.close()


def test_auto_reject_timer_can_be_disabled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        auditor,
        "analyze_with_openrouter",
        lambda request, settings: ("Риск: СРЕДНИЙ — команда меняет файлы", ""),
    )
    bridge = auditor.AuditorBridge(
        auditor.AuditorSettings(api_key="key", auto_reject_seconds=0),
        on_request=lambda: None,
    )
    try:
        key = _add_shell_request(bridge, tmp_path)
        assert _wait_for(
            lambda: bridge.snapshot()["requests"][0]["status"] == "waiting"
        )
        time.sleep(0.2)
        assert bridge.snapshot()["requests"][0]["status"] == "waiting"
        assert bridge.get_plugin_decision(key)["decision"] == ""
        assert "auto_reject_at" not in bridge.snapshot()["requests"][0]
    finally:
        bridge.close()


def test_auto_allow_does_not_override_a_manual_decision(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    started = threading.Event()
    release = threading.Event()

    def fake_analyze(request, settings):
        started.set()
        release.wait(3)
        return ("Риск: НИЗКИЙ — только чтение", "")

    monkeypatch.setattr(auditor, "analyze_with_openrouter", fake_analyze)
    bridge = auditor.AuditorBridge(
        auditor.AuditorSettings(api_key="key"), on_request=lambda: None
    )
    try:
        key = _add_shell_request(bridge, tmp_path)
        assert started.wait(3)
        assert bridge.set_decision(key, "reject")
        release.set()
        assert _wait_for(
            lambda: bool(bridge.snapshot()["requests"][0]["analysis"])
        )
        request = bridge.snapshot()["requests"][0]
        assert request["status"] == "decision_sent"
        assert request["decision"] == "reject"
        assert request["auto_decision"] == ""
    finally:
        release.set()
        bridge.close()


def test_inspect_referenced_files_reads_any_mentioned_format(
    tmp_path: Path,
) -> None:
    (tmp_path / "notes.txt").write_text("hello note", encoding="utf-8")
    (tmp_path / "data.json").write_text('{"a": 1}', encoding="utf-8")
    (tmp_path / "app.py").write_text("print(1)", encoding="utf-8")
    (tmp_path / ".env").write_text("SECRET=must-not-leak", encoding="utf-8")
    (tmp_path / "picture.png").write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + b"\x00\x00\x00\rIHDR"
        + (100).to_bytes(4, "big")
        + (50).to_bytes(4, "big")
    )

    (tmp_path / "out.txt").write_text("generated", encoding="utf-8")

    files = auditor.inspect_referenced_files(
        [
            "cat notes.txt",
            "python app.py --config data.json --output=out.txt",
            "view picture.png",
            "cat .env",
            "curl https://example.com/remote.txt",
        ],
        str(tmp_path),
        skip_paths=["app.py"],
    )

    by_path = {str(item["path"]): item for item in files}
    assert "hello note" in by_path["notes.txt"]["content"]
    assert '"a": 1' in by_path["data.json"]["content"]
    assert by_path["picture.png"]["format"] == "image"
    assert by_path[".env"]["status"] == "denied_sensitive_file"
    assert by_path[".env"]["content"] == ""
    assert "must-not-leak" not in json.dumps(files)
    assert "app.py" not in by_path
    assert "out.txt" not in by_path
    assert not any("example.com" in path for path in by_path)


def test_inspect_referenced_files_skips_virtualenv_and_executables(
    tmp_path: Path,
) -> None:
    venv_scripts = tmp_path / ".venv" / "Scripts"
    venv_scripts.mkdir(parents=True)
    (venv_scripts / "python.exe").write_bytes(b"MZ" + b"\x00" * 64)
    (tmp_path / "tool.exe").write_bytes(b"MZ" + b"\x00" * 64)
    (tmp_path / "notes.txt").write_text("safe note", encoding="utf-8")

    files = auditor.inspect_referenced_files(
        [
            r".venv\Scripts\python.exe -m pytest",
            "tool.exe --help",
            "cat notes.txt",
        ],
        str(tmp_path),
    )

    paths = {str(item["path"]) for item in files}
    assert "notes.txt" in paths
    assert not any(path.endswith("python.exe") for path in paths)
    assert "tool.exe" not in paths


def test_rate_limiter_waits_for_the_sliding_window(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = {"now": 0.0}
    sleeps: list[float] = []

    monkeypatch.setattr(auditor.time, "monotonic", lambda: clock["now"])

    def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)
        clock["now"] += seconds

    monkeypatch.setattr(auditor.time, "sleep", fake_sleep)
    limiter = auditor._RequestRateLimiter()

    assert limiter.acquire(2) == 0.0
    assert limiter.acquire(2) == 0.0
    waited = limiter.acquire(2)

    assert waited >= 60.0
    assert sleeps
    assert clock["now"] >= 60.0


def test_rate_limiter_can_be_disabled() -> None:
    limiter = auditor._RequestRateLimiter()
    assert limiter.acquire(0) == 0.0


def test_slow_answer_does_not_add_a_second_cooldown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = {"now": 0.0}
    monkeypatch.setattr(auditor.time, "monotonic", lambda: clock["now"])
    limiter = auditor._RequestRateLimiter()

    assert limiter.acquire(18) == 0.0
    clock["now"] = 20.0
    limiter.record_success("slow:free", 20.0, 3.0)

    assert limiter.acquire(18) == 0.0


def test_fast_answer_waits_only_for_the_remaining_cooldown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = {"now": 0.0}
    sleeps: list[float] = []

    monkeypatch.setattr(auditor.time, "monotonic", lambda: clock["now"])

    def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)
        clock["now"] += seconds

    monkeypatch.setattr(auditor.time, "sleep", fake_sleep)
    limiter = auditor._RequestRateLimiter()

    assert limiter.acquire(18) == 0.0
    clock["now"] = 1.0
    limiter.record_success("fast:free", 1.0, 3.0)
    waited = limiter.acquire(18)

    assert 1.9 <= waited <= 2.1
    assert sleeps


def test_rate_limited_model_backs_off_and_recovers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = {"now": 0.0}
    monkeypatch.setattr(auditor.time, "monotonic", lambda: clock["now"])
    limiter = auditor._RequestRateLimiter()
    monkeypatch.setattr(auditor, "_openrouter_rate_limiter", limiter)

    assert limiter.record_rate_limit("primary:free", 12.0) == 12.0
    assert limiter.penalised_until("primary:free") == 12.0
    assert auditor._cooling_models(["primary:free", "backup:free"]) == [
        "backup:free"
    ]

    clock["now"] = 13.0
    assert auditor._cooling_models(["primary:free", "backup:free"]) == [
        "primary:free",
        "backup:free",
    ]
    assert limiter.record_rate_limit("primary:free") == 24.0

    limiter.record_success("primary:free", 1.0, 3.0)
    assert limiter.penalised_until("primary:free") == 0.0


def test_all_cooling_models_keep_the_configured_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = {"now": 0.0}
    monkeypatch.setattr(auditor.time, "monotonic", lambda: clock["now"])
    limiter = auditor._RequestRateLimiter()
    monkeypatch.setattr(auditor, "_openrouter_rate_limiter", limiter)

    limiter.record_rate_limit("only:free", 30.0)

    assert auditor._cooling_models(["only:free"]) == ["only:free"]


def test_rate_limit_retry_waits_and_then_returns_the_answer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = {"now": 0.0}
    sleeps: list[float] = []
    calls: list[str] = []

    monkeypatch.setattr(auditor.time, "monotonic", lambda: clock["now"])

    def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)
        clock["now"] += seconds

    monkeypatch.setattr(auditor.time, "sleep", fake_sleep)
    limiter = auditor._RequestRateLimiter()
    monkeypatch.setattr(auditor, "_openrouter_rate_limiter", limiter)
    limiter.record_rate_limit("primary:free", 5.0)

    def fake_attempt(settings, *, model, **kwargs):
        calls.append(model)
        if len(calls) == 1:
            auditor._attempt_local.value = {
                "status": 429,
                "duration_seconds": 0.1,
                "waited_seconds": 0.0,
            }
            return "", "OpenRouter вернул HTTP 429.", True
        auditor._attempt_local.value = {
            "status": 200,
            "duration_seconds": 1.0,
            "waited_seconds": 0.0,
        }
        return "Риск: НИЗКИЙ — только чтение.", "", False

    monkeypatch.setattr(auditor, "_openrouter_attempt", fake_attempt)
    settings = auditor.AuditorSettings(
        api_key="key",
        model="primary:free",
        fallback_models=(),
        rate_limit_retry_seconds=30,
    )
    analysis, error = auditor.analyze_with_openrouter(
        {"resources": ["git status"]}, settings
    )

    assert analysis.startswith("Риск: НИЗКИЙ")
    assert error == ""
    assert calls == ["primary:free", "primary:free"]
    assert sleeps == [5.0]


def test_rate_limit_retry_can_be_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    def fake_attempt(settings, *, model, **kwargs):
        calls.append(model)
        auditor._attempt_local.value = {
            "status": 429,
            "duration_seconds": 0.1,
            "waited_seconds": 0.0,
        }
        return "", "OpenRouter вернул HTTP 429.", True

    monkeypatch.setattr(auditor, "_openrouter_attempt", fake_attempt)
    settings = auditor.AuditorSettings(
        api_key="key",
        model="primary:free",
        fallback_models=(),
        rate_limit_retry_seconds=0,
    )
    analysis, error = auditor.analyze_with_openrouter(
        {"resources": ["git status"]}, settings
    )

    assert analysis == ""
    assert "429" in error
    assert calls == ["primary:free"]


def test_preferred_model_is_moved_to_the_front_without_losing_fallbacks() -> None:
    settings = auditor.AuditorSettings(
        model="a:free", fallback_models=("b:free", "c:free")
    )
    reordered = auditor._settings_with_preferred_model(settings, "c:free")

    assert auditor._model_chain(reordered) == ["c:free", "a:free", "b:free"]
    assert auditor._settings_with_preferred_model(settings, "stale:free") is settings


def test_benchmark_candidates_keep_the_favourite_and_rotate_rivals() -> None:
    settings = auditor.AuditorSettings(
        model="a:free", fallback_models=("b:free", "c:free")
    )
    assert auditor._benchmark_candidates(settings, "b:free", 0) == [
        "b:free",
        "a:free",
        "c:free",
    ]

    wider = auditor.AuditorSettings(
        model="a:free",
        fallback_models=("b:free", "c:free", "d:free", "e:free"),
    )
    first = auditor._benchmark_candidates(wider, "a:free", 0)
    second = auditor._benchmark_candidates(wider, "a:free", 1)
    assert first[0] == second[0] == "a:free"
    assert len(first) == len(second) == 3


def test_benchmark_winner_is_the_fastest_usable_verdict() -> None:
    results = [
        {
            "model": "slow:free",
            "latency_seconds": 9.0,
            "analysis": "Риск: НИЗКИЙ",
            "risk": "low",
            "error": "",
        },
        {
            "model": "fast:free",
            "latency_seconds": 1.0,
            "analysis": "Риск: НИЗКИЙ",
            "risk": "low",
            "error": "",
        },
        {
            "model": "broken:free",
            "latency_seconds": 0.2,
            "analysis": "",
            "risk": "",
            "error": "HTTP 500",
        },
    ]

    assert auditor.AuditorBridge._benchmark_winner(results) == "fast:free"


def test_analysis_uses_the_benchmark_winner_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []
    analysed = threading.Event()

    def fake_analyze(request, settings):
        calls.append(settings.model)
        analysed.set()
        return "Риск: НИЗКИЙ — только чтение.", ""

    monkeypatch.setattr(auditor, "analyze_with_openrouter", fake_analyze)
    bridge = auditor.AuditorBridge(
        auditor.AuditorSettings(
            api_key="secret-key-value",
            model="primary:free",
            fallback_models=("winner:free",),
            benchmark_every=0,
        ),
        on_request=lambda: None,
    )
    bridge._benchmark_store = auditor.BenchmarkStore(
        tmp_path / "benchmarks.json"
    )
    bridge._benchmark_store.record_benchmark(
        {
            "winner": "winner:free",
            "results": [
                {
                    "model": "winner:free",
                    "latency_seconds": 1.0,
                    "risk": "low",
                }
            ],
        }
    )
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
        assert analysed.wait(3)
        assert _wait_for(
            lambda: bridge.snapshot()["requests"][0]["status"]
            == "decision_sent"
        )
        assert calls == ["winner:free"]
    finally:
        bridge.close()


def test_benchmark_records_winner_risk_agreement_and_costs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bridge = auditor.AuditorBridge(
        auditor.AuditorSettings(
            api_key="secret-key-value",
            model="a:free",
            fallback_models=("b:free",),
            benchmark_every=0,
        ),
        on_request=lambda: None,
    )
    bridge._benchmark_store = auditor.BenchmarkStore(
        tmp_path / "benchmarks.json"
    )
    bridge._cost_ledger = auditor.CostLedger(tmp_path / "costs.json")

    def fake_attempt(settings, *, model, **kwargs):
        if model == "a:free":
            auditor._attempt_local.value = {
                "status": 200,
                "duration_seconds": 5.0,
                "waited_seconds": 0.0,
            }
        else:
            auditor._attempt_local.value = {
                "status": 200,
                "duration_seconds": 1.0,
                "waited_seconds": 0.0,
            }
        auditor._usage_local.value = {
            "cost": 0.0,
            "prompt_tokens": 10,
            "completion_tokens": 5,
            "total_tokens": 15,
        }
        risk = "Риск: НИЗКИЙ — только чтение."
        if model == "b:free":
            risk = "Риск: СРЕДНИЙ — меняет файлы."
        return risk, "", False

    monkeypatch.setattr(auditor, "_openrouter_attempt", fake_attempt)
    try:
        bridge._run_model_benchmark(
            ["a:free", "b:free"],
            {
                "key": "session:1",
                "session_id": "session",
                "action": "shell",
                "resources": ["git status"],
            },
            bridge.settings,
            [{"role": "user", "content": "same prompt"}],
            1,
        )
        snapshot = bridge._benchmark_store.snapshot()
        assert snapshot["preferred_model"] == "b:free"
        entry = snapshot["entries"][0]
        assert entry["winner"] == "b:free"
        assert entry["winner_latency_seconds"] == 1.0
        assert entry["risk_disagreement"] is True
        assert entry["max_risk"] == "medium"
        assert entry["command"] == "git status"
        costs = bridge._cost_ledger.snapshot()
        assert len(costs["entries"]) == 2
        assert all(item["benchmark"] is True for item in costs["entries"])
    finally:
        bridge.close()


def test_benchmark_starts_after_the_configured_number_of_analyses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bridge = auditor.AuditorBridge(
        auditor.AuditorSettings(
            api_key="secret-key-value",
            model="a:free",
            fallback_models=("b:free",),
            benchmark_every=2,
        ),
        on_request=lambda: None,
    )
    bridge._benchmark_store = auditor.BenchmarkStore(
        tmp_path / "benchmarks.json"
    )
    started: list[tuple] = []

    def fake_run(*args):
        started.append(args)
        bridge._benchmark_inflight.clear()

    monkeypatch.setattr(bridge, "_run_model_benchmark", fake_run)
    try:
        request = {
            "key": "session:1",
            "session_id": "session",
            "action": "shell",
            "resources": ["git status"],
        }
        messages = [{"role": "user", "content": "same prompt"}]
        bridge._maybe_start_benchmark(
            request, bridge.settings, messages, 1
        )
        assert bridge._benchmark_inflight.is_set() is False
        assert started == []

        bridge._maybe_start_benchmark(
            request, bridge.settings, messages, 1
        )
        assert _wait_for(lambda: len(started) == 1)
        assert started[0][0] == ["a:free", "b:free"]
    finally:
        bridge.close()


def test_analysis_prompt_includes_referenced_and_user_context() -> None:
    request = {
        "resources": ["cat notes.txt"],
        "directory": r"C:\project",
        "referenced_files": [
            {
                "path": "notes.txt",
                "status": "inspected",
                "size_bytes": 20,
                "truncated": False,
                "format": "utf-8",
                "binary": False,
                "content": "token=abcdef\nhello",
            }
        ],
        "context": {
            "note": "run the tests",
            "files": [
                {
                    "path": "spec.md",
                    "size_bytes": 4,
                    "truncated": False,
                    "format": "utf-8",
                    "binary": False,
                    "content": "spec",
                }
            ],
        },
    }

    messages = auditor._analysis_prompt(request, ("abcdef",))
    system = messages[0]["content"]
    user = messages[1]["content"]

    assert "referenced_files" in user
    assert "hello" in user
    assert "abcdef" not in user
    assert "user_provided_context" in user
    assert "run the tests" in user
    assert "spec" in user
    assert "недоверенные" in system


def test_analysis_prompt_requests_short_verdict() -> None:
    messages = auditor._analysis_prompt({"resources": ["dir"], "scripts": []})
    system = messages[0]["content"]

    assert "3–4 строки" in system
    assert "Не разбирай команду по этапам" in system
    assert "Назначение команды" not in system
    assert "Что делает каждый этап" not in system


def test_analysis_prompt_requires_medium_for_destructive_actions() -> None:
    messages = auditor._analysis_prompt({"resources": ["dir"], "scripts": []})
    system = messages[0]["content"]

    assert "НИЗКИЙ — только чтение, вывод, проверка или поиск" in system
    assert "Чтение .env" in system
    assert "минимум СРЕДНИЙ" in system
    assert "безвозвратном удалении" in system


def test_analysis_prompt_allows_backup_archives_and_project_tests() -> None:
    messages = auditor._analysis_prompt({"resources": ["dir"], "scripts": []})
    system = messages[0]["content"]

    assert "YY_MMDD_HHMM.zip" in system
    assert "backup/" in system
    assert "pytest" in system
    assert "test.bat" in system
    assert "приоритетнее" in system
    assert "tmp_path" in system
    assert "теоретическая возможность" in system
    assert "даже если" in system


def test_analysis_prompt_rates_outside_project_access_as_medium() -> None:
    messages = auditor._analysis_prompt({"resources": ["dir"], "scripts": []})
    system = messages[0]["content"]

    assert "Границы проекта" in system
    assert "вне проекта" in system
    assert "минимум СРЕДНИЙ" in system
    assert "D:\\Dont Read It Please" in system
    assert "ВЫСОКИЙ" in system
    assert "temp" in system


def test_add_context_reruns_analysis_with_sanitized_files(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict] = []
    analysed = threading.Event()

    def fake_analyze(request, settings):
        calls.append(request)
        analysed.set()
        return ("analysis", "")

    (tmp_path / "notes.txt").write_text("hello note", encoding="utf-8")
    monkeypatch.setattr(auditor, "analyze_with_openrouter", fake_analyze)
    bridge = auditor.AuditorBridge(
        auditor.AuditorSettings(api_key="secret-key-value"),
        on_request=lambda: None,
    )
    try:
        bridge.add_request(
            {
                "id": "request-1",
                "sessionID": "session-1",
                "action": "shell",
                "resources": ["cat notes.txt"],
                "directory": str(tmp_path),
            }
        )
        assert analysed.wait(3)
        analysed.clear()

        result = bridge.add_context(
            "session-1:request-1",
            "please check",
            [
                {
                    "path": "spec.md",
                    "content": "token=abcdef\nbody",
                    "size_bytes": 20,
                    "format": "utf-8",
                    "binary": False,
                }
            ],
        )

        assert result["accepted"] is True
        assert analysed.wait(3)
        latest = calls[-1]
        assert latest["context"]["note"] == "please check"
        assert "body" in latest["context"]["files"][0]["content"]
        assert "abcdef" not in latest["context"]["files"][0]["content"]
        assert _wait_for(
            lambda: bridge.snapshot()["requests"][0]["status"] == "waiting"
        )
        request = bridge.snapshot()["requests"][0]
        assert request["status"] == "waiting"
        assert request["context"]["note"] == "please check"
        assert "abcdef" not in json.dumps(request["context"])
        snapshot_context = request["context"]["files"][0]
        assert "content" not in snapshot_context
        assert "body" in snapshot_context["preview"]
        snapshot_referenced = request["referenced_files"][0]
        assert snapshot_referenced["path"] == "notes.txt"
        assert "content" not in snapshot_referenced
        assert "hello note" in snapshot_referenced["preview"]
    finally:
        bridge.close()


def test_add_context_is_rejected_after_a_decision(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        auditor,
        "analyze_with_openrouter",
        lambda request, settings: ("analysis", ""),
    )
    bridge = auditor.AuditorBridge(
        auditor.AuditorSettings(), on_request=lambda: None
    )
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
        key = "session-1:request-1"
        assert _wait_for(
            lambda: bridge.snapshot()["requests"][0]["status"] == "waiting"
        )
        assert bridge.set_decision(key, "reject")

        result = bridge.add_context(key, "late", [])

        assert result["accepted"] is False
        assert result["reason"] == "not_pending"
    finally:
        bridge.close()


def test_stale_analysis_generation_cannot_overwrite_newer_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict] = []

    def fake_analyze(request, settings):
        calls.append(request)
        return ("stale", "")

    monkeypatch.setattr(auditor, "analyze_with_openrouter", fake_analyze)
    bridge = auditor.AuditorBridge(
        auditor.AuditorSettings(), on_request=lambda: None
    )
    try:
        key = "session-1:request-1"
        with bridge._lock:
            bridge._requests[key] = {
                "key": key,
                "id": "request-1",
                "session_id": "session-1",
                "action": "shell",
                "resources": ["git status"],
                "directory": "",
                "scripts": [],
                "referenced_files": [],
                "context": {"note": "", "files": []},
                "analysis_generation": 5,
                "status": "waiting",
                "decision": "",
                "analysis": "current",
                "analysis_error": "",
                "created_at": time.time(),
                "updated_at": time.time(),
            }

        bridge._analyse_request(key, 4)

        assert calls == []
        assert bridge._requests[key]["analysis"] == "current"
    finally:
        bridge.close()


def test_gui_readiness_fails_when_window_process_exits() -> None:
    class ExitedProcess:
        def poll(self):
            return 1

    bridge = auditor.AuditorBridge(
        auditor.AuditorSettings(), on_request=lambda: None
    )
    try:
        assert bridge.wait_gui_ready(ExitedProcess(), timeout=0.2) is False
    finally:
        bridge.close()


def test_plugin_uses_actual_permission_event_fields_and_strips_bridge_token() -> None:
    plugin = (
        Path(__file__).parents[2]
        / "src"
        / "opencode_manager"
        / "plugins"
        / "opm-permission-auditor.js"
    ).read_text(encoding="utf-8")
    assert "const action = request.action" in plugin
    assert (
        "const resources = Array.isArray(request.resources) ? request.resources : []"
        in plugin
    )
    assert "command = await fullCommandFor(ctx, request, resources)" in plugin
    assert "await ctx.session.context({ sessionID: request.sessionID })" in plugin
    assert "commandFromInput(state.input)" in plugin
    assert "payload.command = command" in plugin
    assert "reply.message = result.message" in plugin
    assert "MAX_COMMAND_CHARS" in plugin
    assert 'event.type === "permission.asked"' in plugin
    assert 'event.type === "permission.v2.asked"' in plugin
    assert 'event.type === "permission.replied"' in plugin
    assert 'event.type === "permission.v2.replied"' in plugin
    assert 'types: ["permission.v2.asked", "permission.v2.replied"]' not in plugin
    assert 'decision: result.decision' in plugin
    assert 'resources.slice(0, 4)' in plugin
    assert 'metadata: request.metadata' not in plugin
    assert 'normalized.startsWith("OPM_AUDITOR_")' in plugin
    assert "OPENROUTER_API_KEY" in plugin


class _FakeBridge:
    port = 32123
    gui_token = "gui-capability"
    shutdown_requested = False

    def gui_connected(self) -> bool:
        return False


class _FakeProcess:
    def poll(self):
        return None


def _bare_runtime(bridge: object) -> auditor.AuditorRuntime:
    runtime = object.__new__(auditor.AuditorRuntime)
    runtime.bridge = bridge
    runtime.window_process = None
    runtime._window_kind = ""
    runtime._last_window_attempt = -auditor.WINDOW_RETRY_SECONDS
    runtime._handoff_files = []
    runtime._window_lock = auditor.threading.Lock()
    return runtime


def test_auditor_window_reopen_backoff_grows_when_gui_stays_disconnected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = {"now": 0.0}
    opened: list[float] = []
    monkeypatch.setattr(auditor.time, "monotonic", lambda: clock["now"])

    runtime = _bare_runtime(_FakeBridge())
    runtime._window_failures = 0
    runtime._last_window_attempt = -auditor.WINDOW_RETRY_SECONDS

    def fake_open(bridge) -> bool:
        opened.append(clock["now"])
        return True

    monkeypatch.setattr(runtime, "_open_terminal_tab", fake_open)

    for moment in (0.0, 1.0, 7.0, 8.0, 9.0, 23.0, 24.0, 25.0):
        clock["now"] = moment
        runtime._ensure_window()

    assert opened == [0.0, 8.0, 24.0]
    assert runtime._window_failures == 3


def test_gui_process_receives_only_runtime_environment_not_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}

    def fake_popen(command, *, cwd, env, **kwargs):
        captured["command"] = command
        captured["cwd"] = cwd
        captured["env"] = env
        captured["kwargs"] = kwargs
        return _FakeProcess()

    monkeypatch.setattr(auditor, "find_windows_terminal", lambda *args: None)
    monkeypatch.setattr(auditor.sys, "executable", r"C:\opm\.venv\Scripts\python.exe")
    monkeypatch.setattr(auditor.subprocess, "Popen", fake_popen)
    monkeypatch.setenv("PATH", r"C:\Windows\System32")
    monkeypatch.setenv("TEMP", r"C:\Temp")
    monkeypatch.setenv("OPENROUTER_API_KEY", "must-not-reach-gui")
    monkeypatch.setenv("DOTENV_PRIVATE_KEY", "must-not-reach-gui")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "must-not-reach-gui")
    monkeypatch.setenv("GITHUB_TOKEN", "must-not-reach-gui")

    runtime = _bare_runtime(_FakeBridge())
    runtime._ensure_window()

    expected = {
        name: value
        for name, value in os.environ.items()
        if name.upper() in auditor.WINDOW_ENV_ALLOWLIST
    }
    expected[auditor.ENV_PORT] = "32123"
    expected[auditor.ENV_GUI_TOKEN] = "gui-capability"

    child_env = captured["env"]
    assert isinstance(child_env, dict)
    assert child_env == expected
    assert child_env["PATH"] == r"C:\Windows\System32"
    assert child_env["TEMP"] == r"C:\Temp"
    for credential in (
        "OPENROUTER_API_KEY",
        "DOTENV_PRIVATE_KEY",
        "ANTHROPIC_API_KEY",
        "GITHUB_TOKEN",
    ):
        assert credential not in child_env


def test_auditor_opens_a_new_tab_in_the_current_windows_terminal(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}
    terminal = r"C:\Users\User\AppData\Local\Microsoft\WindowsApps\wt.exe"
    cli_path = tmp_path / "auditor_cli.py"
    cli_path.write_text("", encoding="utf-8")
    handoff = tmp_path / "handoff.json"

    def fake_popen(command, *, cwd, env, **kwargs):
        captured["command"] = command
        captured["cwd"] = cwd
        captured["env"] = env
        captured["kwargs"] = kwargs
        return _FakeProcess()

    monkeypatch.setattr(auditor, "find_windows_terminal", lambda *args: terminal)
    monkeypatch.setattr(auditor, "AUDITOR_CLI_PATH", cli_path)
    monkeypatch.setattr(
        auditor, "_write_handoff_file", lambda port, token: handoff
    )
    monkeypatch.setattr(auditor.sys, "executable", r"C:\opm\.venv\Scripts\python.exe")
    monkeypatch.setattr(auditor.subprocess, "Popen", fake_popen)
    monkeypatch.setenv("OPENROUTER_API_KEY", "must-not-reach-wt")

    runtime = _bare_runtime(_FakeBridge())
    runtime._ensure_window()

    command = captured["command"]
    assert isinstance(command, list)
    assert command[0] == terminal
    assert command[1:3] == ["-w", "0"]
    assert "new-tab" in command
    assert "--title" in command
    assert auditor.AUDITOR_TAB_TITLE in command
    assert "--suppressApplicationTitle" in command
    assert "-d" in command
    assert str(cli_path) in command
    assert "--handoff" in command
    assert str(handoff) in command
    assert command[command.index("--handoff") + 1] == str(handoff)
    expected_env = {
        name: value
        for name, value in os.environ.items()
        if name.upper() in auditor.WINDOW_ENV_ALLOWLIST
    }
    child_env = captured["env"]
    assert isinstance(child_env, dict)
    assert child_env == expected_env
    assert auditor.ENV_GUI_TOKEN not in child_env
    assert "OPENROUTER_API_KEY" not in child_env
    assert runtime._window_kind == "terminal"


def test_handoff_file_contains_only_loopback_capability(tmp_path: Path) -> None:
    path = auditor._write_handoff_file(32123, "gui-capability")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        assert data == {"port": 32123, "token": "gui-capability"}
    finally:
        path.unlink(missing_ok=True)


def test_gui_heartbeat_is_required_for_a_live_tab() -> None:
    bridge = auditor.AuditorBridge(
        auditor.AuditorSettings(), on_request=lambda: None
    )
    try:
        assert bridge.gui_connected() is False
        bridge.touch_gui()
        assert bridge.gui_connected() is True
        with bridge._lock:
            bridge._last_gui_heartbeat -= (
                auditor.GUI_HEARTBEAT_GRACE_SECONDS + 1
            )
        assert bridge.gui_connected() is False
    finally:
        bridge.close()


def test_analysis_prompt_is_compact_and_drops_bookkeeping_fields() -> None:
    messages = auditor._analysis_prompt(
        {
            "resources": ["dir"],
            "directory": ".",
            "scripts": [
                {
                    "path": "a.py",
                    "status": "inspected",
                    "sha256": "deadbeef",
                    "hash_scope": "full_redacted_content",
                    "size_bytes": 3,
                    "content": "x\n",
                }
            ],
        }
    )

    prefix, encoded = messages[1]["content"].split("\n", 1)
    payload = json.loads(encoded)

    assert prefix == "Проанализируй только эти данные:"
    assert "\n" not in encoded
    assert "sha256" not in encoded
    assert "hash_scope" not in encoded
    assert "referenced_files" not in payload
    assert "user_provided_context" not in payload
    assert "dynamic_or_remote_execution_markers" not in payload
    assert payload["scripts"][0]["source"] == "x\n"


def test_identical_requests_reuse_the_cached_analysis(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[dict] = []

    def fake_analyze(request, settings):
        calls.append(request)
        return ("Риск: НИЗКИЙ — только чтение", "")

    monkeypatch.setattr(auditor, "analyze_with_openrouter", fake_analyze)
    bridge = auditor.AuditorBridge(
        auditor.AuditorSettings(api_key="key"), on_request=lambda: None
    )
    try:
        for index, command in enumerate(("git status", "git status", "git diff")):
            bridge.add_request(
                {
                    "id": f"request-{index}",
                    "sessionID": "session-1",
                    "action": "shell",
                    "resources": [command],
                    "directory": str(tmp_path),
                }
            )
            assert _wait_for(
                lambda index=index: bool(
                    bridge.snapshot()["requests"][index]["analysis"]
                )
            )

        assert [item["resources"] for item in calls] == [
            ["git status"],
            ["git diff"],
        ]
    finally:
        bridge.close()


def test_openrouter_usage_is_requested_and_logged(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    captured: dict[str, object] = {}

    class FakeResponse:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self, _limit: int) -> bytes:
            return json.dumps(
                {
                    "choices": [{"message": {"content": "ok"}}],
                    "usage": {
                        "prompt_tokens": 120,
                        "completion_tokens": 30,
                        "total_tokens": 150,
                        "cost": 0.0001,
                    },
                }
            ).encode("utf-8")

    class FakeOpener:
        def open(self, request, timeout):
            captured["body"] = json.loads(request.data.decode("utf-8"))
            return FakeResponse()

    monkeypatch.setattr(
        auditor.urllib.request,
        "build_opener",
        lambda *handlers: FakeOpener(),
    )

    with caplog.at_level(logging.INFO, logger=auditor.logger.name):
        analysis, error = auditor.analyze_with_openrouter(
            {"action": "shell", "resources": ["git status"], "scripts": []},
            auditor.AuditorSettings(api_key="key"),
        )

    assert (analysis, error) == ("ok", "")
    assert captured["body"]["usage"] == {"include": True}
    assert "prompt_tokens=120" in caplog.text
    assert "completion_tokens=30" in caplog.text
    assert "total_tokens=150" in caplog.text


def test_remove_global_plugin_only_removes_managed_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plugin_dir = tmp_path / "plugins"
    plugin_dir.mkdir()
    target = plugin_dir / auditor.PLUGIN_FILE_NAME
    target.write_text(
        f"// {auditor.PLUGIN_MARKER}\n", encoding="utf-8"
    )
    unrelated = plugin_dir / "other.js"
    unrelated.write_text("// user plugin\n", encoding="utf-8")
    monkeypatch.setattr(
        auditor, "resolve_opencode_config_dir", lambda environment=None: tmp_path
    )

    assert auditor.remove_global_plugin() is True
    assert not target.exists()
    assert unrelated.exists()

    target.write_text("// user file with the same name\n", encoding="utf-8")
    assert auditor.remove_global_plugin() is False
    assert target.exists()


@pytest.mark.parametrize(
    "exc",
    [
        ConnectionResetError(),
        ConnectionAbortedError(),
        BrokenPipeError(),
        TimeoutError(),
    ],
)
def test_bridge_client_disconnects_are_recognised(exc: BaseException) -> None:
    assert auditor._is_client_disconnect(exc) is True


def test_bridge_unexpected_errors_are_not_disconnects() -> None:
    assert auditor._is_client_disconnect(RuntimeError("boom")) is False
    assert auditor._is_client_disconnect(None) is False


def test_bridge_server_suppresses_disconnect_traceback(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    server = object.__new__(auditor._BridgeHTTPServer)
    delegated: list[tuple[object, object]] = []

    def fake_handle_error(self, request, client_address):
        delegated.append((request, client_address))

    monkeypatch.setattr(
        auditor.ThreadingHTTPServer, "handle_error", fake_handle_error
    )

    reset = ConnectionResetError()
    monkeypatch.setattr(
        auditor.sys,
        "exc_info",
        lambda: (ConnectionResetError, reset, None),
    )
    with caplog.at_level(logging.DEBUG, logger=auditor.logger.name):
        server.handle_error("request", ("127.0.0.1", 1))

    assert delegated == []
    assert "Bridge client disconnected: ConnectionResetError" in caplog.text

    failure = RuntimeError("boom")
    monkeypatch.setattr(
        auditor.sys,
        "exc_info",
        lambda: (RuntimeError, failure, None),
    )
    server.handle_error("request", ("127.0.0.1", 2))

    assert delegated == [("request", ("127.0.0.1", 2))]
