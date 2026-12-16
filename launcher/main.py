"""Entry point of the unified project launcher.

    python launcher/main.py                # interactive menu
    python launcher/main.py status
    python launcher/main.py check
    python launcher/main.py update [--yes]
    python launcher/main.py versions
    python launcher/main.py run [--version ID]
    python launcher/main.py restore ID
    python launcher/main.py pin ID | unpin
    python launcher/main.py rotate

Nothing is ever downloaded or applied without an explicit confirmation, except when
`--yes` is passed on purpose for automation.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import lconfig
import lpaths
import ui
import update
import versions
from github import Candidate, GitHubError
from llog import Log

EXIT_OK = 0
EXIT_CONFIG = 2
EXIT_UPDATE = 3
EXIT_RUN = 4


# ---------------------------------------------------------------------- helpers
def human_size(size: int) -> str:
    value = float(size)
    for unit in ('Б', 'КБ', 'МБ', 'ГБ'):
        if value < 1024 or unit == 'ГБ':
            return f'{value:.0f} {unit}' if unit == 'Б' else f'{value:.1f} {unit}'
        value /= 1024
    return f'{value:.1f} ГБ'


def short_date(value: str) -> str:
    text = str(value or '').replace('T', ' ').replace('Z', '')
    return text[:16] if text else '-'


def mode_of(config) -> str:
    return 'закреплено' if config.pinned_version else ('проверка вкл' if config.check_updates else 'проверка выкл')


def active_id(layout) -> str:
    return layout.read_active() or 'нет'


def header(layout, config, log_quiet: bool = False) -> None:
    print(ui.box(
        [
            ui.title_line(config.title, active_id(layout), f'режим: {mode_of(config)}'),
            ui.paint(f'repo  {config.repo}', 'dim'),
        ]
    ))
    print()


def print_versions(layout, config, state) -> list[dict]:
    rows = versions.installed(layout, state)
    active = layout.read_active()
    pinned = config.pinned_version
    table: list[list[str]] = []
    for row in rows:
        marks = []
        if row['id'] == active:
            marks.append(ui.paint('активна', 'green'))
        if row['id'] == pinned:
            marks.append(ui.paint('закреплена', 'yellow'))
        backup = 'есть' if layout.archive(row['id']).exists() else '-'
        table.append([
            row['id'],
            short_date(row.get('installed_at', '')),
            str(row.get('files', '')),
            human_size(int(row.get('size') or 0)),
            str(row.get('kind') or ''),
            backup,
            ' '.join(marks),
        ])
    if not table:
        print(ui.paint('  локальных версий нет', 'dim'))
        return rows
    for line in ui.table(table, header=['версия', 'установлена', 'файлов', 'размер', 'источник', 'бэкап', '']):
        print(line)
    print()
    return rows


def describe(candidate: Candidate) -> None:
    branch = str(candidate.extra.get('branch') or 'main')
    source = (
        candidate.asset_name
        or candidate.url
        or f'git pull --ff-only origin {branch}'
    )
    print(ui.box(
        [
            f'{ui.paint("новая версия", "bold")}  {candidate.id}   ({candidate.kind})',
            f'релиз/коммит  {candidate.title or "-"}',
            f'опубликован   {short_date(candidate.published_at)}',
            f'источник      {source}',
            f'размер        {human_size(candidate.size) if candidate.size else "—"}',
        ],
        title='доступно обновление',
    ))


# ---------------------------------------------------------------------- commands
def cmd_status(layout, config, log) -> int:
    header(layout, config)
    state = versions.load_state(layout)
    rows = versions.installed(layout, state)
    pinned = config.pinned_version
    print(ui.box([
        f'версия     {ui.paint(active_id(layout), "green")}',
        f'закреплено {pinned or "-"}',
        f'локально   {len(rows)} версий, лимит {config.max_versions_to_keep}',
        f'обновления {("включены" if config.check_updates else "выключены")}'
        f'{"" if not pinned else " (закреплено: не проверяются)"}',
        f'команда    {" ".join(config.run_command) if config.run_command else "не задана"}',
    ], title='статус'))
    return EXIT_OK


def cmd_check(layout, config, log) -> int:
    header(layout, config)
    try:
        candidate, reason = update.check(layout, config, log)
    except GitHubError as exc:
        print(ui.paint(f'  проверка не удалась: {exc}', 'red'))
        return EXIT_UPDATE
    if candidate is None:
        print(ui.paint(f'  новых версий нет ({reason})', 'green'))
        return EXIT_OK
    describe(candidate)
    return EXIT_OK


def offer_and_apply(layout, config, candidate, log, assume_yes: bool) -> int:
    describe(candidate)
    prompt = (
        'Применить обновление (git pull --ff-only)?'
        if str(candidate.extra.get('mode') or '') == 'git'
        else 'Скачать и применить обновление?'
    )
    if not ui.confirm(prompt, default=False, assume_yes=assume_yes):
        log.info('пользователь отказался от обновления - активная версия не изменена')
        print(ui.paint('  отменено, ничего не изменено', 'yellow'))
        return EXIT_OK
    try:
        update.apply(layout, config, candidate, log)
    except update.UpdateError as exc:
        print(ui.paint(f'  обновление не применено: {exc}', 'red'))
        return EXIT_UPDATE
    print(ui.paint(f'  готово: активна версия {active_id(layout)}', 'green'))
    return EXIT_OK


def cmd_update(layout, config, log, assume_yes: bool) -> int:
    header(layout, config)
    try:
        candidate, reason = update.check(layout, config, log)
    except GitHubError as exc:
        print(ui.paint(f'  проверка не удалась: {exc}', 'red'))
        return EXIT_UPDATE
    if candidate is None:
        print(ui.paint(f'  обновлять нечего ({reason})', 'green'))
        return EXIT_OK
    return offer_and_apply(layout, config, candidate, log, assume_yes)


def cmd_versions(layout, config, log) -> int:
    header(layout, config)
    print_versions(layout, config, versions.load_state(layout))
    return EXIT_OK


def cmd_run(layout, config, log, version_id: str | None, extra: list[str]) -> int:
    import runner

    target = version_id or active_id(layout)
    if target == 'нет':
        print(ui.paint('  нет активной версии: сначала примените обновление', 'red'))
        return EXIT_RUN
    try:
        return runner.run(layout, config, target, log, extra)
    except runner.RunError as exc:
        print(ui.paint(f'  запуск невозможен: {exc}', 'red'))
        return EXIT_RUN


def cmd_restore(layout, config, log, version_id: str) -> int:
    header(layout, config)
    try:
        update.restore(layout, version_id, log)
    except update.UpdateError as exc:
        print(ui.paint(f'  переключение не удалось: {exc}', 'red'))
        return EXIT_UPDATE
    print(ui.paint(f'  активна версия {version_id}', 'green'))
    return EXIT_OK


def cmd_pin(layout, config, log, version_id: str | None) -> int:
    if version_id is None:
        try:
            config.set('pinned_version', None)
        except lconfig.ConfigError as exc:  # pragma: no cover
            print(ui.paint(f'  {exc}', 'red'))
            return EXIT_CONFIG
        config.save()
        log.ok('закрепление снято: снова проверяются обновления')
        return EXIT_OK
    if not versions.version_exists(layout, version_id):
        print(ui.paint(f'  версии {version_id} нет локально', 'red'))
        return EXIT_CONFIG
    config.set('pinned_version', version_id)
    config.save()
    log.ok(f'закреплена версия {version_id}: проверка обновлений и автопереходы отключены')
    return EXIT_OK


def cmd_rotate(layout, config, log) -> int:
    state = versions.load_state(layout)
    protected = {item for item in (config.pinned_version,) if item}
    versions.rotate(layout, state, config.max_versions_to_keep, log, protected=protected)
    return EXIT_OK


def cmd_settings(layout, config, log) -> None:
    while True:
        print(ui.box([
            f'1. проверка обновлений:       {ui.paint("включена" if config.check_updates else "выключена", "green" if config.check_updates else "yellow")}',
            f'2. проверять при запуске:     {"да" if config.get("auto_check_on_start") else "нет"}',
            f'3. хранить версий:            {config.max_versions_to_keep}',
            f'4. закреплённая версия:       {config.pinned_version or "-"}',
            f'5. репозиторий:               {config.repo}',
            f'0. назад',
        ], title='настройки', footer=f'файл: {config.path}'))
        choice = ui.ask('пункт', '0')
        if choice in ('0', ''):
            return
        if choice == '1':
            config.set('check_updates', not bool(config.get('check_updates')))
            config.save()
            log.ok(f'check_updates = {config.get("check_updates")}')
        elif choice == '2':
            config.set('auto_check_on_start', not bool(config.get('auto_check_on_start')))
            config.save()
            log.ok(f'auto_check_on_start = {config.get("auto_check_on_start")}')
        elif choice == '3':
            raw = ui.ask('сколько последних версий хранить', str(config.max_versions_to_keep))
            try:
                value = max(1, int(raw))
            except ValueError:
                print(ui.paint('  нужно число', 'yellow'))
                continue
            config.set('max_versions_to_keep', value)
            config.save()
            log.ok(f'max_versions_to_keep = {value} (ротация при следующем обновлении)')


def version_actions(layout, config, log, version_id: str) -> None:
    while True:
        choice = ui.menu(f'версия {version_id}', [
            'запустить (без переключения)',
            'сделать активной',
            'закрепить эту версию (запускать только её)',
            'бэкап в versions/archives',
            'назад',
        ])
        if choice is None or choice == 4:
            return
        if choice == 0:
            cmd_run(layout, config, log, version_id, [])
        elif choice == 1:
            cmd_restore(layout, config, log, version_id)
        elif choice == 2:
            cmd_pin(layout, config, log, version_id)
        elif choice == 3:
            versions.backup(layout, version_id, log)


def cmd_menu(layout, config, log, assume_yes: bool) -> int:
    while True:
        ui.clear()
        header(layout, config)
        choice = ui.menu('меню', [
            'запустить активную версию',
            'версии: выбрать, запустить, закрепить',
            'проверить обновления',
            'настройки (в т.ч. «не предлагать обновления»)',
            'выход',
        ], footer=f'журнал: {layout.log_file}')
        if choice is None or choice == 4:
            return EXIT_OK
        if choice == 0:
            cmd_run(layout, config, log, None, [])
        elif choice == 1:
            ui.clear()
            header(layout, config)
            rows = print_versions(layout, config, versions.load_state(layout))
            if rows:
                raw = ui.ask('версия (Enter — назад)', '')
                if raw:
                    known = {row['id'] for row in rows}
                    if raw in known:
                        version_actions(layout, config, log, raw)
                    else:
                        print(ui.paint('  нет такой версии', 'yellow'))
        elif choice == 2:
            cmd_update(layout, config, log, assume_yes)
        elif choice == 3:
            cmd_settings(layout, config, log)


# ---------------------------------------------------------------------- startup
def startup_check(layout, config, log, assume_yes: bool) -> None:
    """Offer an update on start - but never apply it without confirmation."""
    if config.pinned_version or not config.check_updates or not config.get('auto_check_on_start'):
        return
    try:
        candidate, _reason = update.check(layout, config, log)
    except GitHubError as exc:
        log.warn(f'проверка обновлений не удалась: {exc}')
        return
    if candidate is None:
        return
    offer_and_apply(layout, config, candidate, log, assume_yes)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog='launcher', description='Унифицированный лаунчер проекта')
    parser.add_argument('--no-color', action='store_true', help='без цвета')
    parser.add_argument('--no-clear', action='store_true', help='не очищать экран')
    parser.add_argument('--log-level', default='info', choices=['debug', 'info', 'warn', 'error'])
    parser.add_argument('--root', default=None,
                        help='каталог проекта; по умолчанию берётся LAUNCHER_PROJECT_ROOT '
                             'или родитель каталога launcher/')
    sub = parser.add_subparsers(dest='command')

    sub.add_parser('menu', help='интерактивное меню (по умолчанию)')
    sub.add_parser('status', help='показать состояние')
    sub.add_parser('check', help='проверить обновления, ничего не менять')
    sub.add_parser('versions', help='список локальных версий')
    sub.add_parser('rotate', help='применить ротацию версий')
    sub.add_parser('unpin', help='снять закрепление')

    upd = sub.add_parser('update', help='проверить и применить обновление')
    upd.add_argument('--yes', action='store_true', help='без подтверждения (для автоматизации)')

    run = sub.add_parser('run', help='запустить версию')
    run.add_argument('--version', default=None, help='идентификатор версии (по умолчанию активная)')
    run.add_argument('rest', nargs=argparse.REMAINDER, help='аргументы запускаемого проекта')

    restore = sub.add_parser('restore', help='сделать версию активной')
    restore.add_argument('version')

    pin = sub.add_parser('pin', help='закрепить версию')
    pin.add_argument('version', nargs='?', default=None, help='без аргумента — снять закрепление')
    return parser


def main(argv: list[str] | None = None) -> int:
    ui.configure_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.no_clear:
        os.environ['LAUNCHER_NO_CLEAR'] = '1'
    ui.use_color(False if args.no_color else ui.supports_color())

    try:
        layout = lpaths.Layout(root=args.root) if args.root else lpaths.Layout()
    except lpaths.IsolationError as exc:
        print(ui.paint(f'каталог проекта: {exc}', 'red'))
        return EXIT_CONFIG
    layout.ensure()
    log = Log(layout.log_file, color=ui.STATE['color'], level=args.log_level)

    try:
        config = lconfig.load(layout)
    except lconfig.ConfigError as exc:
        print(ui.paint(f'настройки: {exc}', 'red'))
        return EXIT_CONFIG

    command = args.command or 'menu'

    if command == 'menu':
        startup_check(layout, config, log, assume_yes=False)
        return cmd_menu(layout, config, log, assume_yes=False)
    if command == 'status':
        return cmd_status(layout, config, log)
    if command == 'check':
        return cmd_check(layout, config, log)
    if command == 'update':
        return cmd_update(layout, config, log, assume_yes=bool(getattr(args, 'yes', False)))
    if command == 'versions':
        return cmd_versions(layout, config, log)
    if command == 'run':
        rest = [item for item in getattr(args, 'rest', []) if item != '--']
        return cmd_run(layout, config, log, args.version, rest)
    if command == 'restore':
        return cmd_restore(layout, config, log, args.version)
    if command == 'pin':
        return cmd_pin(layout, config, log, args.version)
    if command == 'unpin':
        return cmd_pin(layout, config, log, None)
    if command == 'rotate':
        return cmd_rotate(layout, config, log)

    parser.print_help()
    return EXIT_OK


if __name__ == '__main__':
    sys.exit(main())
