---
name: layout-independent-russian-hotkeys
description: Use when a TUI or desktop app has single-letter hotkeys and Russian-speaking users hit them without switching from the Cyrillic layout. Map pressed keys by physical position from ЙЦУКЕН to QWERTY for command handling only, never for typed text, and handle slash, yes/no answers, and arrow-key dialog focus safely.
---
# Layout-Independent Russian Hotkeys

## When to use
- A TUI or GUI uses single-letter shortcuts (`a`, `e`, `d`, `s`, `/`, `y`, `n`) and users type them while the keyboard is in Russian ЙЦУКЕН.
- Search fields, path inputs, and names must keep the characters the user actually typed.
- Confirmation dialogs accept `y`/`n` and their Russian-layout physical keys (`н`, `т`).

## Why it is universally useful
Bilingual and Russian-speaking users lose time when a one-key command silently does nothing because the layout is wrong. Mapping physical key positions fixes every single-letter shortcut at its source and keeps text entry untouched, so any TUI, hotkey launcher, or dialog benefits without adding per-key workarounds.

## Procedure
1. Build one lowercase map from ЙЦУКЕН physical position to QWERTY (`cli/keys.py` reference):
   - Letters: `й→q ц→w у→e к→r е→t н→y г→u ш→i щ→o з→p х→[ ъ→] ф→a ы→s в→d а→f п→g р→h о→j л→k д→l ж→; э→' я→z ч→x с→c м→v и→b т→n ь→m б→, ю→. ё→``.
   - Punctuation on the same physical keys: `.` and `,` map to `/`, matching the Russian layout slash key.
2. `normalize_hotkey(key)`:
   - For a single character: lowercase it; if it is in the Cyrillic map return the QWERTY character; if it is ASCII `a`–`z` return the lowercase letter; otherwise return the original character (so `0` stays `0`).
   - For multi-character key names: map aliases `full_stop`, `period`, `comma` to `slash`; pass everything else through unchanged (`escape`, `enter`, `up`, `slash` remain as-is).
3. Apply normalization only to command handling and only when no text field has focus:
   - In Textual, override public `on_key`; check `isinstance(self.focused, (Input, TextArea))` before normalizing.
   - If the normalized key differs, update `event.key` and, for a single character, `event.character = key`, then let command handling run.
   - Consume handled hotkeys with `event.prevent_default()` and `event.stop()`. Let unhandled events fall through once to the default handler: Textual dispatches both `on_key` and private `_on_key` of base classes, and a duplicate handler would execute bindings twice.
   - Keep `escape` resetting search even while a text field is focused; all other single-letter hotkeys stay disabled in text fields.
4. Confirmation dialogs:
   - Bind `y`/`n` and `escape`; because normalization runs in the screen's `on_key`, physical `н` becomes `y` and `т` becomes `n`. Reference tests confirm Cyrillic `н` deletes and `т` cancels.
   - Optional word helpers in the reference use `YES_WORDS = {"y", "yes", "д", "да", "н", "ну"}` and `NO_WORDS = {"n", "no", "н", "нет", "т"}` with first-character fallback. Note that `"н"` is present in both sets, so the helpers return true for both on that input; prefer binding by physical key mapping and avoid ambiguous letters in shared parsers.
5. Arrow-key dialogs:
   - In a dialog mixin, intercept arrow keys only when the currently focused widget is a `Button` and at least two buttons exist inside the dialog's `#buttons` container; move focus cyclically with `left`/`up` = previous, `right`/`down` = next, then call `prevent_default()` and `stop()`.
   - When focus is inside a form `Input`, return immediately so arrows move the text cursor; users reach buttons from inputs via Tab or other documented keys.

## Pitfalls
- Never normalize text input or search queries; users searching for Russian words would see Latin letters.
- Do not add both a public `on_key` and a private `_on_key` override: events would run twice.
- Remember the Russian layout has no separate slash key; map both `.` and `,` to `/`.
- Keep key names that are multi-character words untouched unless they are explicit punctuation aliases.
- Test punctuation, uppercase Cyrillic, and named keys, not only the hotkey letters.

## Verification
- Reference unit tests (`opencode manager`): `tests/unit/test_keys.py` (5 tests: Cyrillic letters map to QWERTY positions including uppercase, Latin letters case-insensitive, slash works in both layouts and for `full_stop`/`period`/`comma`, named keys unchanged, yes/no in both layouts) and `tests/unit/test_tui.py` (Cyrillic `ф` opens the form, `ы` cycles sort, delete confirmation accepts Cyrillic yes/no, arrows select dialog buttons, arrows do not steal focus from the form path input, form buttons are reachable with arrows).
- Run: `.\.venv\Scripts\python.exe -m pytest tests/unit/test_keys.py tests/unit/test_tui.py -q`.
