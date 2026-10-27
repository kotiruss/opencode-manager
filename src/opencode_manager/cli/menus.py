from __future__ import annotations

from pathlib import Path

from ..services.projects import Project, format_last_used
from ..services.validator import (
    ValidationError,
    validate_project_name,
    validate_project_path,
)
from .console import Console
from .input import get_key

PAGE_SIZE = 9
CANCEL_KEY = "0"
_CANCEL_STRIP = " \t\r\n\"'`"
YES_ANSWERS = ("y", "yes", "д", "да")


def _is_cancel(raw: str) -> bool:
    return raw.strip(_CANCEL_STRIP) == CANCEL_KEY


def page_count(total: int, page_size: int = PAGE_SIZE) -> int:
    if total <= 0:
        return 1
    return (total + page_size - 1) // page_size


def clamp_page(page: int, total: int, page_size: int = PAGE_SIZE) -> int:
    return max(0, min(page, page_count(total, page_size) - 1))


def page_items(
    projects: list[Project],
    page: int,
    page_size: int = PAGE_SIZE,
) -> list[Project]:
    start = page * page_size
    return projects[start : start + page_size]


def _default_name(path: Path) -> str:
    return path.name or str(path).rstrip("\\/") or "project"


def _pause() -> None:
    try:
        input("Нажмите Enter...")
    except EOFError:
        pass


def show_main_menu(
    console: Console,
    projects: list[Project],
    last_selected_id: str | None,
) -> tuple[str, Project | None]:
    page = 0
    while True:
        console.clear()
        console.header("=" * 56)
        console.header("  Менеджер проектов opencode")
        console.header("=" * 56)
        print()

        total = len(projects)
        if total == 0:
            print("  Проектов пока нет. Нажмите A, чтобы добавить.")
        else:
            page = clamp_page(page, total)
            for index, project in enumerate(page_items(projects, page), start=1):
                marker = "★" if project.id == last_selected_id else " "
                missing = "" if Path(project.path).is_dir() else "  [нет папки]"
                print(f" {marker}{index}) {project.name}{missing}")
                print(f"      {project.path}")
                print(
                    "      запусков: "
                    f"{project.launch_count}   последний: "
                    f"{format_last_used(project.last_used_at)}"
                )
                print()
            pages = page_count(total)
            if pages > 1:
                print(f"  страница {page + 1}/{pages}   [ — назад, ] — вперёд")
                print()

        print("  A) Добавить   E) Изменить   D) Удалить")
        print("  0) Выход")
        print()
        print("Выбор: ", end="", flush=True)

        try:
            key = get_key()
        except (KeyboardInterrupt, EOFError):
            print()
            return ("quit", None)
        print()

        if key == CANCEL_KEY:
            return ("quit", None)
        low = key.lower()
        if low == "a":
            return ("add", None)
        if low == "e":
            return ("edit", None)
        if low == "d":
            return ("delete", None)
        if key == "[":
            page = clamp_page(page - 1, total)
            continue
        if key == "]":
            page = clamp_page(page + 1, total)
            continue
        if key.isdigit() and total > 0:
            page = clamp_page(page, total)
            index = page * PAGE_SIZE + (int(key) - 1)
            if 0 <= index < total:
                return ("launch", projects[index])


def _read_path(
    console: Console,
    prompt: str,
    default: Path | None = None,
) -> Path | None:
    while True:
        raw = input(prompt).strip()
        if _is_cancel(raw):
            return None
        if not raw:
            if default is not None:
                return default
            console.warning("Путь не может быть пустым")
            continue
        try:
            return validate_project_path(raw)
        except ValidationError as exc:
            console.warning(str(exc))


def _read_name(
    console: Console,
    prompt: str,
    default: str | None = None,
) -> str | None:
    while True:
        raw = input(prompt).strip()
        if _is_cancel(raw):
            return None
        if not raw:
            if default is not None:
                return validate_project_name(default)
            console.warning("Имя проекта не может быть пустым")
            continue
        try:
            return validate_project_name(raw)
        except ValidationError as exc:
            console.warning(str(exc))


def show_add_form(console: Console) -> tuple[Path, str] | None:
    console.clear()
    console.header("=== Добавление проекта ===")
    print("Вставьте путь к папке (можно перетащить), '.' — текущая папка, 0 — отмена.")
    print()

    path = _read_path(console, "Путь к проекту: ")
    if path is None:
        return None
    default = _default_name(path)
    name = _read_name(console, f"Имя проекта [{default}]: ", default)
    if name is None:
        return None
    return (path, name)


def show_edit_form(console: Console, project: Project) -> tuple[str, Path] | None:
    console.clear()
    console.header(f"=== Изменение проекта «{project.name}» ===")
    print("Пусто — оставить как есть, 0 — отмена.")
    print(f"Текущий путь: {project.path}")
    print()

    path = _read_path(
        console,
        f"Новый путь [{project.path}]: ",
        Path(project.path),
    )
    if path is None:
        return None
    name = _read_name(
        console,
        f"Новое имя [{project.name}]: ",
        project.name,
    )
    if name is None:
        return None
    return (name, path)


def show_pick_project(
    console: Console,
    projects: list[Project],
    action: str,
) -> Project | None:
    if not projects:
        console.warning("Нет проектов")
        _pause()
        return None

    total = len(projects)
    page = 0
    while True:
        page = clamp_page(page, total)
        console.clear()
        console.header(f"=== {action} проект ===")
        print()
        for index, project in enumerate(page_items(projects, page), start=1):
            missing = "" if Path(project.path).is_dir() else "  [нет папки]"
            print(f"  {index}) {project.name}{missing}  —  {project.path}")
        print()
        pages = page_count(total)
        if pages > 1:
            print(f"  страница {page + 1}/{pages}   [ — назад, ] — вперёд")
            print()
        print("  0) Назад")
        print()
        print("Выбор: ", end="", flush=True)

        try:
            key = get_key()
        except (KeyboardInterrupt, EOFError):
            print()
            return None
        print()

        if key == CANCEL_KEY:
            return None
        if key == "[":
            page = clamp_page(page - 1, total)
            continue
        if key == "]":
            page = clamp_page(page + 1, total)
            continue
        if key.isdigit():
            index = page * PAGE_SIZE + (int(key) - 1)
            if 0 <= index < total:
                return projects[index]


def show_delete_confirm(console: Console, project: Project) -> bool:
    print()
    try:
        answer = input(f"Удалить «{project.name}»? [y/N]: ").strip().lower()
    except EOFError:
        return False
    return answer in YES_ANSWERS
