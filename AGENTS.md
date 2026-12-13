# OPM agent workflow

## Pipeline and changelog

- `pipeline.md` is the interactive task queue. Read it before starting work.
- Before starting a task, change its status to `IN PROGRESS` and add the agent/session identifier next to it. This prevents another agent from starting the same task.
- While working, update the task entry if the scope or acceptance criteria changes.
- When a task is complete, remove it from the active queue and append a detailed entry to `changelog.md`: date, task ID, what changed, files, tests, and any follow-up.
- Never silently delete a completed task. The changelog is the permanent record.
- Keep task IDs stable (`OPM-001`, `OPM-002`, ...).

## Status values

- `TODO` — ready to start.
- `IN PROGRESS` — claimed by an agent; do not start it.
- `BLOCKED` — cannot continue; record the blocker and the next action.
- `DONE` — must be moved to `changelog.md` in the same turn.

## Security

- Never read `.env` or `.env.*`, `global.env`, `global.env.keys`, `service.json`, or any credential store.
- Never put decrypted credentials in logs, task entries, changelog entries, prompts, or commit messages.
- OpenRouter and Google AI Studio credentials are separate namespaces. Never pass one provider's key to the other provider.

---

# Правила проекта: opencode manager

Репозиторий: `https://github.com/kotiruss/opencode-manager` (private). GitHub — единственный хаб между хостом и ВМ.

## Ветки
- `main` — истина. Здесь работают агенты на хосте; в ВМ приходит через `git pull`.
- `vm` — ветка агента внутри ВМ. В `main` попадает только после ревью человеком.
- Свою ветку не переименовывать, чужие не удалять.

## Git
- Каждый законченный шаг: `git add -A && git commit -m "<шаг>"`.
- Ответ без чистого `git status` считается незавершённым.
- Перед началом работы: `git pull --ff-only origin main`.
- Разрешено: `git push origin <своя ветка>`.
- Запрещено: `--force`, `--force-with-lease`, удаление веток, `rebase`/`amend` опубликованных коммитов, `reset --hard`, правка `.git` вручную.
- В git не попадают: секреты, ключи, модели, датасеты, сборки, архивы, логи. Они перечислены в `.gitignore` проекта — при добавлении нового тяжёлого каталога дописать правило, а не коммитить.
- Клон проекта: `git clone --recurse-submodules <url>`. Подмодули — отдельные репозитории, их правки коммитятся и пушятся в них, а во внешнем репозитории обновляется указатель.

## Релизы и архивы
- Порядок строгий: **правка → тесты → коммит → релиз**. Релиз никогда не делается до правки.
- Один релиз = одна метка времени `ГГ_ММДД_ЧЧММ` (например `26_1207_2241`). Она используется везде: тег git, заголовок релиза, имя zip.
- Корень проектов: `D:\projects` на хосте, `C:\projects` в ВМ. Команда из каталога проекта:
  `powershell -ExecutionPolicy Bypass -File <корень>\_tools\release.ps1 -ProjectPath . -Title "<краткое название>" -Notes "<подробно>" -OutDir <корень>\_out`
- `-Title` — 3–6 слов, без `\ / : * ? " < > |`.
- `-Notes` — подробно: что сделано, зачем, какие файлы затронуты, что проверено. Для длинного текста `-NotesFile <путь к txt>`.
- Что делает скрипт:
  - `changelog.md` с заголовком `## ГГ_ММДД_ЧЧММ — <название>` — **только внутри zip**, в проект не кладётся;
  - архив `ГГ_ММДД_ЧЧММ - <название>.zip` в `<корень>\_out`;
  - тег `ГГ_ММДД_ЧЧММ`, пуш ветки и тега;
  - GitHub Release с заголовком `ГГ_ММДД_ЧЧММ - <название>`, описанием из `-Notes` и zip как артефактом.
- Релиз делается только на чистом дереве. Если `git status` не пуст — сначала коммит.
- Архивы в `<корень>\_out` агент не удаляет, не перезаписывает и не переименовывает.

## Вывод
- Русский, кратко, без вступлений.
- Удаление или перезапись файла: путь и причина до команды.
