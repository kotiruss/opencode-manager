"""Optional PI Harness intermission, started after a successful launch.

``scripts/pi-harness-timer.json`` decides: only an explicit ``"enabled": true``
turns the full-screen countdown on. Off by default, and a missing, unreadable or
garbage config means "off" — the same rule ``scripts/pi-harness-timer.py``
follows when it is started by hand.

The countdown is a separate detached process: OPM must not wait for it and must
not die with it, so it is spawned about a second after opencode was launched
successfully. Nothing that looks like a credential is forwarded to it.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import threading
from collections.abc import Mapping
from pathlib import Path

from .config.paths import PROJECT_ROOT

logger = logging.getLogger(__name__)

CONFIG_NAME = "pi-harness-timer.json"
SCRIPT_NAME = "pi-harness-timer.py"
DEFAULT_SCRIPT_DIR = PROJECT_ROOT / "scripts"
DEFAULT_DELAY = 1.0

# DETACHED_PROCESS: no console window, and the countdown survives OPM's exit.
# CREATE_NEW_PROCESS_GROUP: Ctrl+C aimed at OPM's process group must not close it.
DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200

# OPM never hands credentials to a child process it starts.
SECRET_ENV_NAMES = frozenset({"OPENCODE_CLI_CONFIG_CONTENT"})
SECRET_ENV_MARKERS = (
    "API_KEY",
    "DOTENV_PRIVATE_KEY",
    "OPM_AUDITOR_",
    "OPM_GEMINI_",
    "PASSWORD",
    "SECRET",
    "TOKEN",
)


def config_path(script_dir: Path | None = None) -> Path:
    base = DEFAULT_SCRIPT_DIR if script_dir is None else Path(script_dir)
    return base / CONFIG_NAME


def script_path(script_dir: Path | None = None) -> Path:
    base = DEFAULT_SCRIPT_DIR if script_dir is None else Path(script_dir)
    return base / SCRIPT_NAME


def is_enabled(path: Path | None = None) -> bool:
    """True only for an explicit ``"enabled": true``. Never raises."""

    config_file = config_path() if path is None else Path(path)
    try:
        with config_file.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as exc:
        logger.info("PI Harness: config is not readable (%r) - off", exc)
        return False
    if not isinstance(data, dict):
        logger.info("PI Harness: config is not an object - off")
        return False
    return data.get("enabled") is True


def child_environment(
    environment: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """OPM's environment without anything that looks like a credential."""

    source = dict(os.environ if environment is None else environment)
    for name in list(source):
        upper = name.upper()
        if upper in SECRET_ENV_NAMES or any(
            marker in upper for marker in SECRET_ENV_MARKERS
        ):
            del source[name]
    return source


def _spawn(script: Path) -> None:
    creationflags = 0
    if os.name == "nt":
        creationflags = DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    try:
        subprocess.Popen(  # noqa: S603 - fixed command, own script, no shell
            [sys.executable, str(script)],
            cwd=str(script.parent),
            env=child_environment(),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            creationflags=creationflags,
        )
    except OSError:
        logger.warning("PI Harness: timer was not started", exc_info=True)


def start_after_launch(
    delay: float = DEFAULT_DELAY,
    script_dir: Path | None = None,
) -> threading.Timer | None:
    """Show the intermission ``delay`` seconds from now; None when it is off.

    Returns the timer so a caller (or a test) can cancel it; failures are logged
    and swallowed — a missing animation must never disturb an already running
    opencode.
    """

    if not is_enabled(config_path(script_dir)):
        return None
    script = script_path(script_dir)
    if not script.is_file():
        logger.warning("PI Harness: enabled, but the script is missing: %s", script)
        return None
    timer = threading.Timer(max(0.0, float(delay)), _spawn, args=(script,))
    timer.daemon = True
    timer.start()
    logger.info("PI Harness: intermission in %.1f s (%s)", delay, script)
    return timer
