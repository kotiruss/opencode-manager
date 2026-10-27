# opencode manager

Windows CLI для запуска `opencode` в сохранённых проектах. Менеджер работает в
одной консоли: после выхода из `opencode` возвращается меню, где можно выбрать
другой проект без перезапуска терминала.

## Требования

- Windows
- Python 3.11+
- `opencode` в `PATH` (или путь через `OPENCODE_BIN` / `--opencode`)

## Быстрый старт

Без глобальной установки:

```bat
start.bat
```

Или напрямую:

```bat
bin\opm.cmd
```

Чтобы команда `opm` работала из любого каталога (в том числе из терминала Zed),
добавь `bin` в пользовательский `PATH`:

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1 -AddToPath
```

После этого открой новый терминал и выполни:

```text
opm
```

`install.ps1` меняет только пользовательский `PATH`, без прав администратора.

## Меню

```text
1-9   запустить opencode в проекте
A     добавить проект
E     изменить проект
D     удалить проект
[ ]   предыдущая / следующая страница
0     выход
```

После выхода из `opencode` снова открывается меню этого же процесса. Закрывать
терминал или запускать новую консоль не нужно.

## Форматы путей

Путь можно вводить в разных видах; лишние кавычки, пробелы и повторные
разделители нормализуются:

```text
D:\projects\demo
"D:\projects\demo"          кавычки из Explorer
D:\\projects\\demo          экранированные backslash
D:/projects/demo            forward slash
file:///D:/projects/demo    file URI
%USERPROFILE%\projects\demo
$env:USERPROFILE\projects\demo
~/projects/demo
\\server\share\demo         UNC
/mnt/d/projects/demo        путь WSL
.                           текущая папка
..                          родительская папка
```

`0` (в том числе `"0"`) отменяет ввод.

## Команды

```text
opm                         интерактивное меню
opm list [--json]           список сохранённых проектов
opm add PATH [--name NAME]  добавить проект
opm edit TARGET [--name NAME] [--path PATH]
opm remove TARGET [--yes]   удалить проект
opm launch TARGET [-- ARGS] запустить opencode без меню
opm menu                    открыть меню явно
```

`TARGET` — id, имя или путь сохранённого проекта. Для `launch` можно передать
путь к незарегистрированной папке. Аргументы после `--` передаются `opencode`:

```text
opm launch my-project -- -c
opm launch D:\projects\demo -- --model provider/model
```

Дополнительные аргументы для всех запусков можно задать глобально:

```text
opm --opencode-arg=-c
```

## Данные и логи

- Список проектов: `data\state\projects.json`
- Лог: `data\logs\app.log`

Оба каталога можно переопределить:

```text
opm --state-dir D:\opm-state --log-dir D:\opm-logs
```

Переменные окружения:

- `OPENCODE_MANAGER_STATE_DIR`
- `OPENCODE_MANAGER_LOG_DIR`
- `OPENCODE_BIN`

Пароли и API-ключи менеджер не хранит: авторизацией занимается сам `opencode`.

## Разработка

```bat
python -m pip install -e ".[dev]"
python -m pytest
python -m ruff check src tests
python -m black --check src tests
```
