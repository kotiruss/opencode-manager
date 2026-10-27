# PROJECT.md

## Стек

- Язык: Python 3.11 (Windows)
- Тип: CLI-утилита
- Зависимости runtime: только стандартная библиотека
- Хранилище: JSON в `data/state/projects.json`
- Логи: `data/logs/app.log`
- Внешний процесс: `opencode` CLI через `subprocess`

## Структура

```text
src/opencode_manager/
  __init__.py
  __main__.py          argparse, команды list/add/edit/remove/launch/menu
  cli/                 меню, ввод с клавиатуры, консольный вывод
  config/              пути к данным, настройка логирования
  services/            ProjectService, валидация
  storage/             атомарный JSON-store
  launcher.py          поиск и запуск opencode
bin/opm.cmd            глобальная команда (после добавления bin в PATH)
start.bat              запуск без изменения PATH
install.ps1            добавление bin в пользовательский PATH
tests/unit/            модульные тесты
tests/integration/     тесты CLI через subprocess-заглушку
```

## Команды

- Запуск: `start.bat` или `bin\opm.cmd`; после установки PATH — `opm`
- Тесты: `python -m pytest`
- Линт: `python -m ruff check src tests`
- Формат: `python -m black --check src tests`
- Установка dev-зависимостей: `python -m pip install -e ".[dev]"`

## Внешние интеграции

- `opencode` CLI: интерактивный TUI запускается в каталоге выбранного проекта.
- Путь к бинарнику: `--opencode`, `OPENCODE_BIN`, затем `PATH` и `%APPDATA%\npm`.
- Терминал Zed: менеджер работает в текущем PTY, после выхода из `opencode`
  возвращается в своё меню.
