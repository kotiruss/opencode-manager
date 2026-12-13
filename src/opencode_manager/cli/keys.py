"""Layout-independent command keys.

Single-letter hotkeys are physical keys: on a Russian ЙЦУКЕН layout the same
key that produces ``a`` on QWERTY produces ``ф``.  Command handling normalises
such characters back to their QWERTY meaning, so hotkeys work in both layouts.
Entered text (paths, names, search queries) is never normalised.
"""

from __future__ import annotations

# Physical key positions: ЙЦУКЕН character -> QWERTY character.
_CYRILLIC_TO_LATIN = {
    "й": "q",
    "ц": "w",
    "у": "e",
    "к": "r",
    "е": "t",
    "н": "y",
    "г": "u",
    "ш": "i",
    "щ": "o",
    "з": "p",
    "х": "[",
    "ъ": "]",
    "ф": "a",
    "ы": "s",
    "в": "d",
    "а": "f",
    "п": "g",
    "р": "h",
    "о": "j",
    "л": "k",
    "д": "l",
    "ж": ";",
    "э": "'",
    "я": "z",
    "ч": "x",
    "с": "c",
    "м": "v",
    "и": "b",
    "т": "n",
    "ь": "m",
    "б": ",",
    "ю": ".",
    "ё": "`",
    ".": "/",
    ",": "/",
}

# Textual key names for punctuation that sits on the same physical key.
_KEY_NAME_ALIASES = {
    "full_stop": "slash",
    "period": "slash",
    "comma": "slash",
}

YES_WORDS = frozenset({"y", "yes", "д", "да", "н", "ну"})
NO_WORDS = frozenset({"n", "no", "н", "нет", "т"})


def normalize_hotkey(key: str) -> str:
    """Map a pressed key to its QWERTY command meaning.

    Single printable keys are lower-cased.  Cyrillic letters and the Russian
    layout slash key are translated by physical position.  Multi-character
    Textual key names are passed through (with punctuation aliases mapped).
    """

    if len(key) == 1:
        lowered = key.lower()
        if lowered in _CYRILLIC_TO_LATIN:
            return _CYRILLIC_TO_LATIN[lowered]
        if "a" <= lowered <= "z":
            return lowered
        return key
    return _KEY_NAME_ALIASES.get(key, key)


def is_yes_answer(value: str) -> bool:
    """Interpret a confirmation answer in either layout."""

    text = value.strip().casefold()
    if not text:
        return False
    if text in YES_WORDS:
        return True
    return normalize_hotkey(text[0]) == "y"


def is_no_answer(value: str) -> bool:
    text = value.strip().casefold()
    if not text:
        return False
    if text in NO_WORDS:
        return True
    return normalize_hotkey(text[0]) == "n"
