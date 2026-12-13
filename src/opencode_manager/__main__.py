from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path

from . import __version__
from .cli.app import App
from .cli.console import Console
from .cli.keys import is_yes_answer
from .config.logging_setup import setup_logging
from .config.paths import PROJECTS_FILE_NAME, resolve_log_dir, resolve_state_dir
from .interrupts import ignore_ctrl_c
from .launcher import LaunchError, OpencodeNotFoundError, launch_opencode
from .services.projects import (
    DEFAULT_DATA,
    Project,
    ProjectExistsError,
    ProjectLookupError,
    ProjectService,
    format_last_used,
)
from .services.validator import (
    ValidationError,
    normalize_project_path,
    validate_project_name,
    validate_project_path,
)
from .storage.json_store import JsonStore, StoreError

PROG = "opm"
DEFAULT_LOG_LEVEL = "INFO"
LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=PROG,
        description=(
            "Менеджер сохранённых проектов и запуск opencode " "в выбранной папке."
        ),
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"{PROG} {__version__}",
    )
    parser.add_argument("--no-color", action="store_true", help="Отключить ANSI-цвета")
    parser.add_argument(
        "--log-level",
        choices=LOG_LEVELS,
        default=DEFAULT_LOG_LEVEL,
        help="Уровень логирования",
    )
    parser.add_argument(
        "--state-dir",
        metavar="PATH",
        help="Каталог для projects.json",
    )
    parser.add_argument(
        "--log-dir",
        metavar="PATH",
        help="Каталог для app.log",
    )
    parser.add_argument(
        "--opencode",
        metavar="PATH",
        help="Путь к opencode.exe/.cmd или каталогу с ним",
    )
    parser.add_argument(
        "--opencode-arg",
        action="append",
        default=[],
        metavar="ARG",
        help="Дополнительный аргумент opencode (можно повторять)",
    )

    sub = parser.add_subparsers(dest="command")

    list_parser = sub.add_parser("list", help="Показать сохранённые проекты")
    list_parser.add_argument(
        "--json",
        action="store_true",
        help="Вывод в JSON",
    )

    add_parser = sub.add_parser("add", help="Добавить проект")
    add_parser.add_argument("path", metavar="PATH")
    add_parser.add_argument("--name", metavar="NAME")
    add_parser.add_argument(
        "--arg",
        action="append",
        metavar="ARG",
        help="Аргумент opencode для проекта (можно повторять)",
    )

    edit_parser = sub.add_parser("edit", help="Изменить проект")
    edit_parser.add_argument("target", metavar="TARGET")
    edit_parser.add_argument("--name", metavar="NAME")
    edit_parser.add_argument("--path", metavar="PATH")
    edit_parser.add_argument(
        "--arg",
        action="append",
        metavar="ARG",
        help="Заменить аргументы opencode проекта (можно повторять)",
    )
    edit_parser.add_argument(
        "--clear-args",
        action="store_true",
        help="Очистить аргументы opencode проекта",
    )

    remove_parser = sub.add_parser("remove", help="Удалить проект")
    remove_parser.add_argument("target", metavar="TARGET")
    remove_parser.add_argument(
        "--yes",
        action="store_true",
        help="Не спрашивать подтверждение",
    )

    launch_parser = sub.add_parser("launch", help="Запустить opencode в проекте")
    launch_parser.add_argument("target", metavar="TARGET")
    launch_parser.add_argument(
        "opencode_args",
        nargs=argparse.REMAINDER,
        metavar="ARG",
        help="Аргументы opencode после --",
    )

    sub.add_parser("menu", help="Открыть интерактивное меню")
    return parser


def _build_service(state_dir: Path) -> ProjectService:
    store = JsonStore(state_dir / PROJECTS_FILE_NAME, DEFAULT_DATA)
    return ProjectService(store)


def _print_projects(projects: list[Project], console: Console) -> None:
    if not projects:
        console.info("Проектов нет.")
        return
    for index, project in enumerate(projects, start=1):
        missing = "" if Path(project.path).is_dir() else "  [нет папки]"
        console.info(f"{index:>2}. {project.name}{missing}")
        console.info(f"    {project.path}")
        console.info(
            f"    id: {project.id}  запусков: {project.launch_count}"
            f"  последний: {format_last_used(project.last_used_at)}"
        )
        if project.args:
            console.info(f"    args: {' '.join(project.args)}")


def _handle_list(
    args: argparse.Namespace,
    service: ProjectService,
    console: Console,
) -> int:
    if args.json:
        payload = {
            "projects": [asdict(project) for project in service.projects],
            "last_selected_id": service.last_selected_id,
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0
    _print_projects(service.projects, console)
    return 0


def _handle_add(
    args: argparse.Namespace,
    service: ProjectService,
    console: Console,
) -> int:
    try:
        path = validate_project_path(args.path)
    except ValidationError as exc:
        console.error(str(exc))
        return 1
    if service.find_by_path(path):
        console.error(f"Проект с таким путём уже есть: {path}")
        return 1
    name = args.name if args.name is not None else None
    if name is None:
        name = path.name or str(path).rstrip("\\/") or "project"
    try:
        name = validate_project_name(name)
    except ValidationError as exc:
        console.error(str(exc))
        return 1
    try:
        project = service.add(path, name, args.arg)
    except ProjectExistsError as exc:
        console.error(str(exc))
        return 1
    console.success(f"Добавлено: {project.name} ({project.path})")
    console.info(f"id: {project.id}")
    return 0


def _handle_edit(
    args: argparse.Namespace,
    service: ProjectService,
    console: Console,
) -> int:
    try:
        project = service.resolve_target(args.target)
    except ProjectLookupError as exc:
        console.error(str(exc))
        return 1
    if (
        args.name is None
        and args.path is None
        and args.arg is None
        and not args.clear_args
    ):
        console.error("Укажите --name, --path, --arg или --clear-args")
        return 1
    if args.arg is not None and args.clear_args:
        console.error("Нельзя одновременно указать --arg и --clear-args")
        return 1

    name: str | None = None
    path: Path | None = None
    new_args: list[str] | None = None
    if args.name is not None:
        try:
            name = validate_project_name(args.name)
        except ValidationError as exc:
            console.error(str(exc))
            return 1
    if args.path is not None:
        try:
            path = validate_project_path(args.path)
        except ValidationError as exc:
            console.error(str(exc))
            return 1
        duplicate = service.find_by_path(path)
        if duplicate is not None and duplicate.id != project.id:
            console.error(f"Проект с таким путём уже есть: {path}")
            return 1
    if args.clear_args:
        new_args = []
    elif args.arg is not None:
        new_args = list(args.arg)

    try:
        updated = service.update(project.id, name=name, path=path, args=new_args)
    except ProjectExistsError as exc:
        console.error(str(exc))
        return 1
    if updated is None:
        console.error("Проект не найден")
        return 1
    console.success(f"Сохранено: {updated.name} ({updated.path})")
    return 0


def _handle_remove(
    args: argparse.Namespace,
    service: ProjectService,
    console: Console,
) -> int:
    try:
        project = service.resolve_target(args.target)
    except ProjectLookupError as exc:
        console.error(str(exc))
        return 1

    if not args.yes:
        if not sys.stdin.isatty():
            console.error("Для удаления без подтверждения используйте --yes")
            return 1
        answer = input(f"Удалить «{project.name}»? [y/N]: ").strip()
        if not is_yes_answer(answer):
            console.info("Отменено.")
            return 0

    if not service.delete(project.id):
        console.error("Проект не найден")
        return 1
    console.success(f"Удалено: {project.name}")
    return 0


def _unsaved_path(raw: str) -> Path | None:
    try:
        path = normalize_project_path(raw)
    except ValidationError:
        return None
    return path if path.is_dir() else None


def _resolve_launch_target(
    service: ProjectService,
    target: str,
) -> tuple[str | None, Path, str, list[str]]:
    try:
        project = service.resolve_target(target)
    except ProjectLookupError as lookup_error:
        path = _unsaved_path(target)
        if path is None:
            raise lookup_error from None
        name = path.name or str(path).rstrip("\\/") or "project"
        return (None, path, name, [])
    return (project.id, Path(project.path), project.name, project.args)


def _strip_remainder(values: list[str]) -> list[str]:
    if values and values[0] == "--":
        return values[1:]
    return values


def _handle_launch(
    args: argparse.Namespace,
    service: ProjectService,
    console: Console,
) -> int:
    try:
        project_id, path, name, project_args = _resolve_launch_target(
            service, args.target
        )
    except ProjectLookupError as exc:
        console.error(str(exc))
        return 1
    if not path.is_dir():
        console.error(f"Папка проекта не найдена: {path}")
        return 1

    extra_args = [
        *project_args,
        *args.opencode_arg,
        *_strip_remainder(args.opencode_args),
    ]
    stats_errors: list[str] = []

    def mark_started() -> None:
        if project_id is None:
            return
        try:
            service.mark_launched(project_id)
        except StoreError as exc:
            stats_errors.append(str(exc))

    try:
        code = launch_opencode(
            path,
            project_name=name,
            binary=args.opencode,
            extra_args=extra_args,
            on_start=mark_started,
        )
    except (OpencodeNotFoundError, LaunchError) as exc:
        console.error(str(exc))
        return 1
    if stats_errors:
        console.warning(
            "opencode был запущен, но статистику сохранить не удалось: "
            f"{stats_errors[0]}"
        )
    return code


def main(argv: Sequence[str] | None = None) -> int:
    if argv is None:
        # Реальный консольный запуск: Ctrl+C не должен закрывать менеджер.
        # Тесты вызывают main([...]) и не меняют обработчики сигналов.
        ignore_ctrl_c()
    parser = _build_parser()
    args = parser.parse_args(argv)

    try:
        setup_logging(log_dir=resolve_log_dir(args.log_dir), level=args.log_level)
    except OSError as exc:
        print(f"[!] Не удалось открыть лог: {exc}", file=sys.stderr)

    console = Console(no_color=args.no_color)
    try:
        service = _build_service(resolve_state_dir(args.state_dir))
    except (OSError, StoreError) as exc:
        console.error(f"Не удалось прочитать данные: {exc}")
        return 1

    try:
        if args.command is None or args.command == "menu":
            app = App(
                console,
                service,
                opencode_binary=args.opencode,
                opencode_args=args.opencode_arg,
            )
            return app.run()
        if args.command == "list":
            return _handle_list(args, service, console)
        if args.command == "add":
            return _handle_add(args, service, console)
        if args.command == "edit":
            return _handle_edit(args, service, console)
        if args.command == "remove":
            return _handle_remove(args, service, console)
        if args.command == "launch":
            return _handle_launch(args, service, console)
    except KeyboardInterrupt:
        print()
        return 130
    except StoreError as exc:
        console.error(str(exc))
        return 1

    parser.error(f"Неизвестная команда: {args.command}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
