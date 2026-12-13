---
name: OPM Auditor Review
description: Review changes to the OPM command auditor, permission plugin, launcher, process lifecycle, path validation, and secret redaction. Use before editing auditor*, plugins/opm-permission-auditor.js, launcher.py, processes.py, or permission rules.
---

# OPM Auditor Review

## Когда использовать

Перед изменением кода, который затрагивает:

- `src/opencode_manager/auditor*.py`;
- `src/opencode_manager/plugins/opm-permission-auditor.js`;
- `launcher.py`, `processes.py`, `interrupts.py`;
- `config/paths.py`, `services/validator.py`;
- правила разрешений, redaction, таймауты и лимиты чтения файлов.

## Карта модулей

- `auditor.py` — запрос к OpenRouter, разбор вердикта, кэш, redaction.
- `auditor_cli.py` — CLI-обвязка аудитора.
- `auditor_context.py` — сбор контекста: файлы, архивы, PDF, изображения,
  ограничения размеров.
- `auditor_window.py` — Textual/tkinter UI, решения, таймер авто-отказа.
- `plugins/opm-permission-auditor.js` — перехват permission-запросов OpenCode,
  передача полного текста команды в bridge.
- `launcher.py` — запуск OpenCode, версия, окружение, managed overlay.
- `processes.py` — процессы, pipe, завершение, таймауты.
- `config/paths.py` — пути, нормализация, защищённые каталоги.

Точные детали и инварианты — в `README.md`, разделы «OPM command auditor»,
«Review UI», «Extra context», «OpenRouter credentials», «Script inspection»,
«Permission behavior and limits».

## Инварианты, которые нельзя ломать

1. **Порядок разрешений.** Последнее совпавшее правило побеждает. Широкий
   `allow` стоит первым, `deny` — последним. Не добавлять `allow` после
   защитного `deny`.
2. **Fail-closed.** Нет анализа, ошибка OpenRouter, таймаут или reasoning-only
   ответ — это не авто-разрешение. Запрос остаётся человеку.
3. **Авто-разрешение.** Только при точном вердикте `Риск: НИЗКИЙ` без ошибки
   анализа. Средний, высокий и неизвестный риск — ручное решение.
4. **Авто-отказ.** По таймеру отправляется `reject` и короткое сообщение
   агенту: команда не выполнена, автоматическая проверка сочла её
   небезопасной.
5. **Секреты.** Не читать и не отправлять `.env`, `global.env`, ключи,
   `service.json`, credential stores. Redaction — best-effort, но отключать её
   нельзя. В логи не попадают ключи и тело запроса с секретами.
6. **Полный текст команды.** Плагин передаёт сырой `command` из tool call,
   а не только ресурсы сканера; иначе heredoc/stdin-тела теряются.
7. **Лимиты.** Контекст: 6 файлов, 48 KiB на файл, 96 KiB всего. Авто-чтение:
   6 файлов, 32 KiB на файл, 64 KiB всего. Текст — до 18 000 символов.
   Клиентские лимиты не доверять, пересчитывать на стороне bridge.
8. **Stale results.** Номер поколения анализа не даёт старому ответу
   перезаписать новый.
9. **Окружение UI.** Строгий allowlist переменных; API-ключи и Dotenvx-ключи
   не передаются в окно ревью.
10. **Тесты.** Не ходить в живой OpenRouter; мокать сеть и время.

## Рабочий процесс

1. Прочитать `README.md` и затронутые модули.
2. Запустить baseline: `pytest -q` и `ruff check .`.
3. Сформулировать, какой инвариант может сломаться.
4. Внести минимальную правку.
5. Добавить регрессионный тест, который падает без правки.
6. Запустить `scripts/verify.ps1`.
7. Проверить, что не ослаблены deny/ask-правила, redaction, таймауты и
   fail-closed поведение.
8. При триггере из `AGENTS.md` — отдать дифф и вывод тестов `deep-reviewer`.

## Типичные ошибки

- Принять ответ модели с одним reasoning за готовый вердикт.
- Считать `allow` безопасным, потому что он «узкий», но поставить его после
  `deny`.
- Логировать `command` вместе с параметрами, содержащими токены.
- Доверять клиентским лимитам файлов и размеров.
- Забыть про symlink/reparse point при проверке пути.
- Сравнивать пути без нормализации регистра и 8.3-имён.
- Ослабить тест вместо исправления поведения.
- Добавить сетевой вызов в unit-тест.

## Отчёт

Указать: затронутые инварианты, файлы, baseline, команды, результат тестов,
риски и нужен ли независимый review.
