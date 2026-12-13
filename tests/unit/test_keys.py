from __future__ import annotations

from opencode_manager.cli.keys import (
    is_no_answer,
    is_yes_answer,
    normalize_hotkey,
)


def test_cyrillic_letters_map_to_qwerty_positions() -> None:
    assert normalize_hotkey("ф") == "a"
    assert normalize_hotkey("Ф") == "a"
    assert normalize_hotkey("ы") == "s"
    assert normalize_hotkey("в") == "d"
    assert normalize_hotkey("у") == "e"
    assert normalize_hotkey("н") == "y"
    assert normalize_hotkey("т") == "n"


def test_latin_letters_are_case_insensitive() -> None:
    assert normalize_hotkey("A") == "a"
    assert normalize_hotkey("S") == "s"
    assert normalize_hotkey("0") == "0"


def test_slash_key_works_in_both_layouts() -> None:
    assert normalize_hotkey("/") == "/"
    assert normalize_hotkey(".") == "/"
    assert normalize_hotkey(",") == "/"
    assert normalize_hotkey("full_stop") == "slash"
    assert normalize_hotkey("slash") == "slash"


def test_named_keys_are_not_changed() -> None:
    assert normalize_hotkey("escape") == "escape"
    assert normalize_hotkey("enter") == "enter"
    assert normalize_hotkey("up") == "up"


def test_yes_and_no_answers_work_in_both_layouts() -> None:
    assert is_yes_answer("y")
    assert is_yes_answer("YES")
    assert is_yes_answer("н")
    assert is_yes_answer("да")
    assert not is_yes_answer("")
    assert not is_yes_answer("т")

    assert is_no_answer("n")
    assert is_no_answer("т")
    assert is_no_answer("нет")
    assert not is_no_answer("y")
    assert not is_no_answer("")
