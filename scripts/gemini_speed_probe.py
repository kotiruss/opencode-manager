"""Measure Gemini API latency with the real OPM auditor prompt.

This is a diagnostic, not part of the launcher. It uses OPM's approved
Dotenvx loader, keeps keys in memory, and prints only timings/model names.
"""

from __future__ import annotations

import argparse
import logging
import statistics
import time
from pathlib import Path

# The probe uses the repository it lives in, so the same default works on C: and D:.
_PROJECT_DIR = Path(__file__).resolve().parents[1]

from opencode_manager.auditor import (
    _analysis_prompt,
    _contextless_request,
    extract_risk_level,
    load_auditor_settings,
)
from opencode_manager.auditor_gemini import GeminiJudge
from opencode_manager.config.paths import PROJECT_ROOT


def build_messages(command: str) -> list[dict[str, str]]:
    request = {
        "action": "shell",
        "resources": [command],
        "directory": str(PROJECT_ROOT),
        "scripts": [],
        "referenced_files": [],
        "context": {"note": "", "files": []},
    }
    return _analysis_prompt(_contextless_request(request))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--retry-sec", type=int, default=10)
    parser.add_argument("--models", default="")
    parser.add_argument(
        "--command",
        default=f"Get-ChildItem -LiteralPath '{_PROJECT_DIR}' "
        "-File | Select-Object -First 5",
    )
    args = parser.parse_args()

    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    settings = load_auditor_settings()
    if not settings.gemini_api_keys:
        print("no Gemini keys configured")
        return 2
    models = tuple(
        item.strip() for item in args.models.split(",") if item.strip()
    ) or settings.gemini_models
    if not models:
        print("no Gemini models configured")
        return 2

    messages = build_messages(args.command)
    print(
        f"keys={len(settings.gemini_api_keys)} "
        f"models={','.join(models)} runs={args.runs}"
    )
    by_model: dict[str, list[float]] = {}
    for model in models:
        judge = GeminiJudge(
            settings.gemini_api_keys,
            (model,),
            timeout_seconds=settings.gemini_timeout_seconds,
            retry_seconds=max(0, args.retry_sec),
        )
        for run in range(1, args.runs + 1):
            started = time.monotonic()
            answer = judge.analyze(messages)
            elapsed = time.monotonic() - started
            risk = extract_risk_level(answer.analysis) if answer.analysis else "-"
            usage = answer.usage or {}
            print(
                f"model={model} run={run} sec={elapsed:.2f} "
                f"ok={'yes' if answer.analysis else 'no'} risk={risk} "
                f"prompt={usage.get('prompt_tokens')} "
                f"completion={usage.get('completion_tokens')} "
                f"error={answer.error or '-'}"
            )
            if answer.analysis:
                by_model.setdefault(model, []).append(elapsed)
            time.sleep(0.5)

    print("summary:")
    for model in models:
        values = by_model.get(model, [])
        if values:
            print(
                f"{model} n={len(values)} median={statistics.median(values):.2f}s "
                f"min={min(values):.2f}s max={max(values):.2f}s"
            )
        else:
            print(f"{model} no successful answers")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
