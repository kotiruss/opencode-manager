from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from .auditor import (
    AuditorRuntime,
    AuditorSetupError,
    remove_global_plugin,
)
from .harness_timer import start_after_launch
from .processes import ProcessTree
from .terminal_state import (
    install_exit_cleanup,
    prepare_terminal,
    reset_terminal,
)

logger = logging.getLogger(__name__)

OPENCODE_COMMAND = "opencode"
WINDOWS_EXECUTABLE_SUFFIXES = (".exe", ".cmd", ".bat")
NPM_DIR_NAME = "npm"
WINDOWS_SHELL = "cmd.exe"
FALLBACK_SUFFIXES = (".cmd", ".bat")
NPM_PACKAGE_DIR = Path("node_modules") / "opencode-ai" / "bin" / "opencode.exe"
SHIM_EXE_RE = re.compile(r'"?%[~]?dp0%?\\(?P<relative>[^"\r\n]+?\.exe)"?', re.I)
NON_TARGET_EXECUTABLES = {"node.exe", "cmd.exe"}
CMD_UNSAFE_CHARS = frozenset("&|<>^%")
OPENCODE_CLI_CONFIG_CONTENT_ENV = "OPENCODE_CLI_CONFIG_CONTENT"
SAFE_APP_EXIT = "ctrl+d,<leader>q"
WINDOWS_CREATE_NEW_PROCESS_GROUP = 0x00000200
AUDITOR_MINIMUM_OPENCODE_VERSION = (2, 4, 5)
OPENCODE_VERSION_RE = re.compile(r"(?<!\d)(\d+)\.(\d+)\.(\d+)(?:[-+][0-9A-Za-z.-]+)?")
OPM_REQUIRED_POLICIES = (
    {
        "action": "experimental.tool.auto",
        "resource": "shell:*",
        "effect": "deny",
    },
    {
        "action": "experimental.permission.save",
        "resource": "*",
        "effect": "deny",
    },
)


class OpencodeNotFoundError(Exception):
    pass


class LaunchError(Exception):
    pass


def _expand(raw: str) -> Path:
    cleaned = raw.strip().strip('"').strip("'")
    return Path(os.path.expandvars(os.path.expanduser(cleaned)))


def _shim_executable(path: Path) -> Path | None:
    if path.suffix.lower() not in FALLBACK_SUFFIXES:
        return None
    same_dir = path.with_suffix(".exe")
    if same_dir.is_file():
        return same_dir
    npm_target = path.parent / NPM_PACKAGE_DIR
    if npm_target.is_file():
        return npm_target
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None
    for match in SHIM_EXE_RE.finditer(text):
        relative = match.group("relative").strip().strip('"')
        candidate = path.parent / relative
        if candidate.name.lower() in NON_TARGET_EXECUTABLES:
            continue
        if candidate.is_file():
            return candidate
    return None


def _candidate_binary(path: Path) -> Path | None:
    if path.is_file():
        return _shim_executable(path) or path
    if path.is_dir():
        for suffix in WINDOWS_EXECUTABLE_SUFFIXES:
            candidate = path / f"{OPENCODE_COMMAND}{suffix}"
            if candidate.is_file():
                return _shim_executable(candidate) or candidate
        plain = path / OPENCODE_COMMAND
        if plain.is_file():
            return _shim_executable(plain) or plain
    return None


def resolve_opencode_binary(
    explicit: str | None = None,
    *,
    env: Mapping[str, str] | None = None,
) -> str:
    environment = os.environ if env is None else env
    for raw in (explicit, environment.get("OPENCODE_BIN")):
        if not raw:
            continue
        path = _expand(raw)
        candidate = _candidate_binary(path)
        if candidate is None:
            raise OpencodeNotFoundError(f"opencode не найден по пути: {path}")
        return str(candidate)

    found = shutil.which(OPENCODE_COMMAND, path=environment.get("PATH") or None)
    if found:
        found_path = Path(found)
        return str(_shim_executable(found_path) or found_path)

    appdata = environment.get("APPDATA")
    if appdata:
        candidate = _candidate_binary(Path(appdata) / NPM_DIR_NAME)
        if candidate is not None:
            return str(candidate)

    raise OpencodeNotFoundError(
        "Команда opencode не найдена. Установите opencode и проверьте PATH "
        "или задайте OPENCODE_BIN / --opencode."
    )


def build_command(binary: str, extra_args: Sequence[str] = ()) -> list[str]:
    return [binary, *extra_args]


def safe_cli_config_content(
    existing: str | None, *, enable_auditor: bool = True
) -> str:
    """Добавляет временные настройки выхода и, при аудиторе, approval-политики.

    Остальные настройки пользователя сохраняются. OPM managed policies
    дописываются последними, чтобы требовать новое подтверждение для каждого
    shell tool call и игнорировать ранее сохранённые shell approvals. Когда
    аудитор отключён, эти политики не добавляются: иначе OpenCode требовал бы
    решение, которое некому принять.
    """

    config: dict[str, object] = {}
    if existing:
        try:
            parsed = json.loads(existing)
        except json.JSONDecodeError:
            logger.warning(
                "%s содержит некорректный JSON; применяется только "
                "безопасная настройка Ctrl+C",
                OPENCODE_CLI_CONFIG_CONTENT_ENV,
            )
        else:
            if isinstance(parsed, dict):
                config = parsed
            else:
                logger.warning(
                    "%s должен содержать JSON-объект; применяется только "
                    "безопасная настройка Ctrl+C",
                    OPENCODE_CLI_CONFIG_CONTENT_ENV,
                )

    keybinds = config.get("keybinds")
    if not isinstance(keybinds, dict):
        keybinds = {}
    # Старое написание (app_exit) тоже убираем: opencode не должен получить
    # Ctrl+C ни из одного варианта конфига.
    keybinds.pop("app_exit", None)
    keybinds["app.exit"] = SAFE_APP_EXIT
    config["keybinds"] = keybinds

    # Fresh shell permission decisions are required by OpenCode itself. The
    # permission.save policy uses resource "*" because this managed action
    # controls saving approvals, not the shell resource being approved. The
    # tool.auto policy is scoped to shell:*. Together they skip saved grants,
    # hide "Allow always", and mark each shell request metadata.required so
    # --auto cannot approve it silently. Append after existing policies.
    if enable_auditor:
        policies = config.get("policies")
        if not isinstance(policies, list):
            policies = []
        policies = [item for item in policies if isinstance(item, dict)]
        policies.extend(dict(rule) for rule in OPM_REQUIRED_POLICIES)
        config["policies"] = policies
    return json.dumps(config, ensure_ascii=False)



def read_opencode_version(
    binary: str,
    *,
    env: Mapping[str, str],
    cwd: Path,
) -> tuple[int, int, int]:
    """Read the OpenCode version without starting a session. Fail closed."""
    try:
        version_command = [binary, "--version"]
        if os.name == "nt" and Path(binary).suffix.lower() in FALLBACK_SUFFIXES:
            version_command = [WINDOWS_SHELL, "/d", "/c", *version_command]
        completed = subprocess.run(
            version_command,
            cwd=str(cwd),
            env=dict(env),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise LaunchError(
            "Не удалось проверить версию OpenCode; запуск аудитора отменён "
            f"({type(exc).__name__})."
        ) from None

    output = f"{completed.stdout or ''}\n{completed.stderr or ''}"
    match = OPENCODE_VERSION_RE.search(output)
    if completed.returncode != 0 or match is None:
        raise LaunchError(
            "Не удалось определить версию OpenCode. Для безопасного ASK "
            "аудитор требует OpenCode 2.4.5 или новее."
        )
    return tuple(int(part) for part in match.groups())


def _require_supported_opencode_version(
    binary: str,
    *,
    env: Mapping[str, str],
    cwd: Path,
) -> tuple[int, int, int]:
    version = read_opencode_version(binary, env=env, cwd=cwd)
    if version < AUDITOR_MINIMUM_OPENCODE_VERSION:
        actual = ".".join(str(part) for part in version)
        required = ".".join(str(part) for part in AUDITOR_MINIMUM_OPENCODE_VERSION)
        raise LaunchError(
            f"Для обязательного подтверждения shell-команд нужен OpenCode "
            f"{required} или новее; обнаружена версия {actual}. "
            "Старая версия может автоматически подтверждать ASK."
        )
    return version


def _check_cmd_args(command: list[str]) -> None:
    if Path(command[0]).suffix.lower() not in FALLBACK_SUFFIXES:
        return
    for arg in command[1:]:
        if any(char in CMD_UNSAFE_CHARS or ord(char) < 32 for char in arg):
            raise LaunchError(
                "Аргумент небезопасен для .cmd/.bat: "
                f"{arg!r}. Укажите путь к opencode.exe или уберите символы "
                "& | < > ^ % из аргументов."
            )


def _popen_options(os_name: str | None = None) -> dict[str, int]:
    if (os.name if os_name is None else os_name) != "nt":
        return {}
    # Новая группа процессов: Windows не доставляет ей Ctrl+C.
    return {"creationflags": WINDOWS_CREATE_NEW_PROCESS_GROUP}


def _spawn(
    command: list[str],
    cwd: Path,
    env: Mapping[str, str],
) -> tuple[subprocess.Popen[bytes], ProcessTree | None]:
    options = _popen_options()
    try:
        process = subprocess.Popen(command, cwd=str(cwd), env=dict(env), **options)
    except FileNotFoundError as exc:
        raise LaunchError(f"Не удалось запустить opencode: {exc}") from exc
    except OSError as exc:
        suffix = Path(command[0]).suffix.lower()
        if os.name == "nt" and suffix in FALLBACK_SUFFIXES:
            fallback = [WINDOWS_SHELL, "/d", "/c", *command]
            try:
                process = subprocess.Popen(
                    fallback, cwd=str(cwd), env=dict(env), **options
                )
            except OSError as fallback_exc:
                raise LaunchError(
                    f"Не удалось запустить opencode: {fallback_exc}"
                ) from fallback_exc
        else:
            raise LaunchError(f"Не удалось запустить opencode: {exc}") from exc
    return process, ProcessTree.attach(process)


def _notify_started(on_start: Callable[[], None] | None) -> None:
    """Вызывает on_start уже после успешного запуска процесса.

    Ошибка в обработчике (например, запись статистики) не должна влиять на
    уже запущенный opencode, поэтому только логируется.
    """
    if on_start is None:
        return
    try:
        on_start()
    except Exception:
        logger.exception("Ошибка в обработчике после запуска opencode")


def _run(
    command: list[str],
    cwd: Path,
    env: Mapping[str, str],
    on_start: Callable[[], None] | None = None,
    auditor: AuditorRuntime | None = None,
) -> int:
    install_exit_cleanup()
    prepare_terminal()
    try:
        process, tree = _spawn(command, cwd, env)
    except BaseException:
        reset_terminal()
        raise
    with process:
        try:
            if (
                auditor is not None
                and auditor.enabled
                and not auditor.wait_plugin_ready(process)
            ):
                process.kill()
                raise LaunchError(
                    "Плагин OPM-аудитора не подтвердил готовность. "
                    "OpenCode остановлен: запуск без перехвата ASK запрещён."
                )
            _notify_started(on_start)
            return process.wait()
        except BaseException:
            process.kill()
            raise
        finally:
            # opencode запускает фоновый Bun-сервер; закрываем всё дерево,
            # чтобы после выхода не оставалось висящих процессов.
            try:
                if tree is not None:
                    tree.close()
            finally:
                # TerminateJobObject is abrupt: OpenCode cannot disable its
                # mouse tracking, so restore the console before returning.
                reset_terminal()


def launch_opencode(
    project_path: Path,
    *,
    project_name: str | None = None,
    binary: str | None = None,
    extra_args: Sequence[str] = (),
    env: Mapping[str, str] | None = None,
    on_start: Callable[[], None] | None = None,
    enable_auditor: bool | None = None,
) -> int:
    if not project_path.is_dir():
        raise LaunchError(f"Папка проекта не найдена: {project_path}")
    environment = dict(os.environ if env is None else env)
    use_auditor = False if enable_auditor is None else enable_auditor
    # OPM never forwards credentials/private keys from its own environment to OpenCode.
    for secret_name in list(environment):
        normalized_name = secret_name.upper()
        if (
            normalized_name in {"OPENROUTER_API_KEY", "DOTENV_PRIVATE_KEY"}
            or normalized_name.startswith("DOTENV_PRIVATE_KEY_")
            or normalized_name.startswith("OPM_AUDITOR_")
            or normalized_name.startswith("OPM_GEMINI_")
        ):
            environment.pop(secret_name, None)
    environment[OPENCODE_CLI_CONFIG_CONTENT_ENV] = safe_cli_config_content(
        environment.get(OPENCODE_CLI_CONFIG_CONTENT_ENV),
        enable_auditor=use_auditor,
    )
    resolved = resolve_opencode_binary(binary, env=environment)
    command = build_command(resolved, extra_args)
    _check_cmd_args(command)

    # OPM's required-approval policies rely on OpenCode 2.4.5+, whose native
    # auto-approve path respects metadata.required. Never silently downgrade.
    if use_auditor:
        _require_supported_opencode_version(
            resolved, env=environment, cwd=project_path
        )
    else:
        try:
            remove_global_plugin(environment)
        except Exception:
            logger.warning(
                "Не удалось убрать плагин OPM при отключённом аудиторе",
                exc_info=True,
            )

    label = project_name or project_path.name
    print(f"Запуск opencode в проекте «{label}» ({project_path})", flush=True)
    logger.info("Запуск opencode: cwd=%s, extra_args=%d", project_path, len(extra_args))

    auditor: AuditorRuntime | None = None
    if use_auditor:
        try:
            auditor = AuditorRuntime(environment)
            environment.update(auditor.start())
            logger.info(
                "OPM auditor prepared: enabled=%s, model=%s, api_key_available=%s, "
                "reasoning=%s, auto_allow_low=%s, auto_reject_sec=%s, "
                "cooldown_sec=%s, benchmark_every=%s, rate_limit_retry_sec=%s, "
                "gemini_keys=%s, gemini_models=%s, gemini_queue_threshold=%s",
                auditor.enabled,
                auditor.settings.model,
                bool(auditor.settings.api_key),
                auditor.settings.reasoning or "off",
                auditor.settings.auto_allow_low,
                auditor.settings.auto_reject_seconds,
                auditor.settings.cooldown_seconds,
                auditor.settings.benchmark_every,
                auditor.settings.rate_limit_retry_seconds,
                len(auditor.settings.gemini_api_keys),
                len(auditor.settings.gemini_models),
                auditor.settings.gemini_queue_threshold,
            )
        except AuditorSetupError as exc:
            raise LaunchError(f"Не удалось подготовить аудит команд: {exc}") from exc

    try:
        # The optional PI Harness intermission is scheduled here, in the one funnel
        # every launch goes through. It is off unless scripts/pi-harness-timer.json
        # says "enabled": true, and it never raises, so a missing animation cannot
        # disturb an already running opencode.
        def started() -> None:
            start_after_launch()
            _notify_started(on_start)

        return _run(command, project_path, environment, started, auditor)
    finally:
        if auditor is not None:
            auditor.close()
