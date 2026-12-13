"""Google AI Studio (Gemini API) fallback judge for OPM.

This module is deliberately separate from the OpenRouter auditor. It receives
Gemini API keys and Gemini model names only; an OpenRouter key is never read or
sent here. It rotates keys on HTTP 429/503 and moves to the next model when
every key for the current model is cooling down.
"""

from __future__ import annotations

import json
import logging
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

logger = logging.getLogger(__name__)

GEMINI_ENDPOINT = (
    "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
)
DEFAULT_GEMINI_MODELS = ("gemini-3.5-flash-lite", "gemini-3.1-flash-lite")
DEFAULT_GEMINI_TIMEOUT_SECONDS = 30
DEFAULT_GEMINI_RETRY_SECONDS = 30
DEFAULT_GEMINI_QUEUE_THRESHOLD = 3
DEFAULT_GEMINI_MAX_TOKENS = 1600
KEY_BACKOFF_BASE_SECONDS = 10.0
KEY_BACKOFF_MAX_SECONDS = 60.0
MODEL_BACKOFF_BASE_SECONDS = 15.0
MODEL_BACKOFF_MAX_SECONDS = 120.0
ROTATE_KEY_STATUSES = frozenset({401, 403, 429, 503})
ROTATE_MODEL_STATUSES = frozenset({404})


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Never forward the Gemini key to a redirect target."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


@dataclass(frozen=True)
class GeminiAnswer:
    analysis: str
    error: str
    model: str
    usage: dict[str, Any] | None = None


@dataclass
class _Attempt:
    text: str
    error: str
    status: int | None
    retry_after: float | None
    usage: dict[str, Any] | None


def _retry_after_seconds(headers: Any) -> float | None:
    if headers is None:
        return None
    try:
        value = headers.get("Retry-After")
    except AttributeError:
        return None
    if value is None:
        return None
    try:
        seconds = float(str(value).strip())
    except (TypeError, ValueError):
        return None
    return min(max(seconds, 1.0), 600.0)


def _gemini_body(messages: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    system_parts: list[str] = []
    user_parts: list[str] = []
    for message in messages:
        content = str(message.get("content", ""))
        if not content:
            continue
        if str(message.get("role", "")) == "system":
            system_parts.append(content)
        else:
            user_parts.append(content)
    body: dict[str, Any] = {
        "contents": [
            {
                "role": "user",
                "parts": [{"text": "\n\n".join(user_parts)}],
            }
        ],
        "generationConfig": {
            "temperature": 0.1,
            "maxOutputTokens": DEFAULT_GEMINI_MAX_TOKENS,
            "thinkingConfig": {"thinkingLevel": "LOW"},
        },
    }
    if system_parts:
        body["systemInstruction"] = {
            "parts": [{"text": "\n\n".join(system_parts)}]
        }
    return body


def _extract_text(data: Mapping[str, Any]) -> str:
    candidates = data.get("candidates")
    if not isinstance(candidates, list) or not candidates:
        feedback = data.get("promptFeedback")
        if isinstance(feedback, Mapping) and feedback.get("blockReason"):
            return ""
        return ""
    first = candidates[0] if isinstance(candidates[0], Mapping) else {}
    content = first.get("content")
    if not isinstance(content, Mapping):
        return ""
    parts = content.get("parts")
    if not isinstance(parts, list):
        return ""
    texts: list[str] = []
    for part in parts:
        if not isinstance(part, Mapping):
            continue
        if part.get("thought"):
            continue
        text = part.get("text")
        if isinstance(text, str) and text.strip():
            texts.append(text.strip())
    return "\n".join(texts).strip()


def _extract_usage(data: Mapping[str, Any]) -> dict[str, Any] | None:
    usage = data.get("usageMetadata")
    if not isinstance(usage, Mapping):
        return None

    def _number(name: str) -> int | None:
        value = usage.get(name)
        try:
            return int(value) if value is not None else None
        except (TypeError, ValueError):
            return None

    return {
        "cost": None,
        "prompt_tokens": _number("promptTokenCount"),
        "completion_tokens": _number("candidatesTokenCount"),
        "total_tokens": _number("totalTokenCount"),
    }


class GeminiJudge:
    """Rotate Gemini keys and models until a verdict is produced."""

    def __init__(
        self,
        api_keys: Sequence[str],
        models: Sequence[str] = DEFAULT_GEMINI_MODELS,
        *,
        timeout_seconds: int = DEFAULT_GEMINI_TIMEOUT_SECONDS,
        retry_seconds: int = DEFAULT_GEMINI_RETRY_SECONDS,
    ) -> None:
        self.api_keys = tuple(
            key.strip() for key in api_keys if key and key.strip()
        )[:20]
        self.models = tuple(
            model.strip() for model in models if model and model.strip()
        )[:5]
        self.timeout_seconds = max(5, min(int(timeout_seconds), 120))
        self.retry_seconds = max(0, min(int(retry_seconds), 180))
        self._lock = threading.RLock()
        self._key_index = 0
        self._model_index = 0
        self._key_penalties: dict[tuple[str, int], float] = {}
        self._key_backoff: dict[tuple[str, int], float] = {}
        self._model_penalties: dict[str, float] = {}
        self._model_backoff: dict[str, float] = {}

    @property
    def enabled(self) -> bool:
        return bool(self.api_keys and self.models and self.retry_seconds >= 0)

    def analyze(self, messages: Sequence[Mapping[str, Any]]) -> GeminiAnswer:
        """Ask the ready Gemini model/key pair and rotate on 429/503."""

        if not self.api_keys:
            return GeminiAnswer("", "Ключи Gemini API не настроены.", "")
        if not self.models:
            return GeminiAnswer("", "Модели Gemini не настроены.", "")

        deadline = time.monotonic() + self.retry_seconds
        last_error = "Gemini не вернул ответ."
        while True:
            now = time.monotonic()
            with self._lock:
                ordered_models = self._ordered_models()
                ready_models = [
                    model
                    for model in ordered_models
                    if self._model_penalties.get(model, 0.0) <= now
                ]
            if not ready_models:
                wait = self._earliest_model_wait()
            else:
                for model in ready_models:
                    with self._lock:
                        key_order = self._ordered_keys()
                        ready_keys = [
                            index
                            for index in key_order
                            if self._key_penalties.get((model, index), 0.0)
                            <= time.monotonic()
                        ]
                    if not ready_keys:
                        self._record_model_limit(model)
                        continue
                    for key_index in ready_keys:
                        attempt = self._attempt(model, key_index, messages)
                        if attempt.text:
                            self._record_success(model, key_index)
                            return GeminiAnswer(
                                attempt.text, "", model, attempt.usage
                            )
                        last_error = attempt.error or last_error
                        if attempt.status in ROTATE_KEY_STATUSES:
                            penalty = self._record_key_limit(
                                model, key_index, attempt.retry_after
                            )
                            logger.warning(
                                "Gemini-аудит: модель %s, ключ #%d "
                                "ограничен (HTTP %s), пауза %.1f с",
                                model,
                                key_index + 1,
                                attempt.status,
                                penalty,
                            )
                            continue
                        if attempt.status in ROTATE_MODEL_STATUSES:
                            self._record_model_limit(model)
                            break
                        return GeminiAnswer(
                            "", attempt.error or last_error, model, attempt.usage
                        )
                    else:
                        self._record_model_limit(model)
                        continue
                    break
                wait = self._earliest_wait()

            remaining = deadline - time.monotonic()
            if self.retry_seconds <= 0 or remaining <= 1.0:
                return GeminiAnswer("", last_error, "")
            pause = min(max(wait, 1.0), remaining)
            logger.warning(
                "Gemini-аудит: все ключи/модели ограничены, "
                "повтор через %.1f с",
                pause,
            )
            time.sleep(pause)

    def _ordered_models(self) -> list[str]:
        if not self.models:
            return []
        start = self._model_index % len(self.models)
        return [
            self.models[(start + offset) % len(self.models)]
            for offset in range(len(self.models))
        ]

    def _ordered_keys(self) -> list[int]:
        if not self.api_keys:
            return []
        start = self._key_index % len(self.api_keys)
        return [
            (start + offset) % len(self.api_keys)
            for offset in range(len(self.api_keys))
        ]

    def _earliest_model_wait(self) -> float:
        now = time.monotonic()
        waits = [
            self._model_penalties.get(model, 0.0) - now
            for model in self.models
        ]
        positive = [wait for wait in waits if wait > 0]
        return min(positive) if positive else 1.0

    def _earliest_wait(self) -> float:
        now = time.monotonic()
        waits = [
            self._model_penalties.get(model, 0.0) - now
            for model in self.models
        ]
        waits.extend(
            penalty - now for penalty in self._key_penalties.values()
        )
        positive = [wait for wait in waits if wait > 0]
        return min(positive) if positive else 1.0

    def _record_key_limit(
        self, model: str, key_index: int, retry_after: float | None
    ) -> float:
        with self._lock:
            now = time.monotonic()
            identity = (model, key_index)
            if retry_after is not None and retry_after > 0:
                penalty = min(
                    max(retry_after, 1.0), KEY_BACKOFF_MAX_SECONDS
                )
            else:
                previous = self._key_backoff.get(identity, 0.0)
                penalty = (
                    KEY_BACKOFF_BASE_SECONDS
                    if previous <= 0
                    else min(previous * 2, KEY_BACKOFF_MAX_SECONDS)
                )
            self._key_backoff[identity] = penalty
            self._key_penalties[identity] = max(
                self._key_penalties.get(identity, 0.0), now + penalty
            )
            return penalty

    def _record_model_limit(self, model: str) -> float:
        with self._lock:
            now = time.monotonic()
            previous = self._model_backoff.get(model, 0.0)
            penalty = (
                MODEL_BACKOFF_BASE_SECONDS
                if previous <= 0
                else min(previous * 2, MODEL_BACKOFF_MAX_SECONDS)
            )
            self._model_backoff[model] = penalty
            self._model_penalties[model] = max(
                self._model_penalties.get(model, 0.0), now + penalty
            )
            return penalty

    def _record_success(self, model: str, key_index: int) -> None:
        with self._lock:
            self._key_index = key_index
            self._model_index = self.models.index(model)
            identity = (model, key_index)
            self._key_penalties.pop(identity, None)
            self._key_backoff.pop(identity, None)
            self._model_penalties.pop(model, None)
            self._model_backoff.pop(model, None)

    def _attempt(
        self, model: str, key_index: int, messages: Sequence[Mapping[str, Any]]
    ) -> _Attempt:
        key = self.api_keys[key_index]
        body = json.dumps(
            _gemini_body(messages), ensure_ascii=False
        ).encode("utf-8")
        request = urllib.request.Request(
            GEMINI_ENDPOINT.format(model=quote(model, safe="")),
            data=body,
            headers={
                "Content-Type": "application/json",
                "x-goog-api-key": key,
            },
            method="POST",
        )
        started = time.monotonic()
        try:
            opener = urllib.request.build_opener(
                urllib.request.ProxyHandler({}), _NoRedirectHandler()
            )
            with opener.open(request, timeout=self.timeout_seconds) as response:
                status = response.status
                raw = response.read(2 * 1024 * 1024)
            data = json.loads(raw.decode("utf-8"))
            text = _extract_text(data)
            usage = _extract_usage(data)
            elapsed = time.monotonic() - started
            if not text:
                return _Attempt(
                    "",
                    "Gemini вернул пустой анализ.",
                    status,
                    None,
                    usage,
                )
            logger.info(
                "Gemini-аудит: модель %s, ключ #%d, ответ за %.1f с",
                model,
                key_index + 1,
                elapsed,
            )
            return _Attempt(text, "", status, None, usage)
        except urllib.error.HTTPError as exc:
            return _Attempt(
                "",
                f"Gemini вернул HTTP {exc.code}.",
                exc.code,
                _retry_after_seconds(getattr(exc, "headers", None)),
                None,
            )
        except urllib.error.URLError as exc:
            reason = getattr(exc, "reason", None)
            name = type(reason).__name__ if reason else "network error"
            return _Attempt(
                "", f"Не удалось связаться с Gemini ({name}).", None, None, None
            )
        except TimeoutError:
            return _Attempt(
                "", "Истекло время ожидания ответа Gemini.", None, None, None
            )
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
            return _Attempt(
                "",
                f"Не удалось обработать ответ Gemini ({type(exc).__name__}).",
                None,
                None,
                None,
            )
