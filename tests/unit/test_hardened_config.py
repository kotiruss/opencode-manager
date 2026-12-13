from __future__ import annotations

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "hardened-opencode-config.jsonc"

pytestmark = pytest.mark.skipif(
    not CONFIG.exists(),
    reason="hardened-opencode-config.jsonc is not present",
)


def _strip_jsonc(text: str) -> str:
    out: list[str] = []
    i = 0
    in_string = False
    escaped = False
    while i < len(text):
        ch = text[i]
        if in_string:
            out.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            i += 1
            continue
        if ch == '"':
            in_string = True
            out.append(ch)
            i += 1
            continue
        if ch == "/" and i + 1 < len(text) and text[i + 1] == "/":
            while i < len(text) and text[i] != "\n":
                i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _load() -> dict:
    return json.loads(_strip_jsonc(CONFIG.read_text(encoding="utf-8")))


def test_hardened_config_is_valid_jsonc() -> None:
    assert isinstance(_load(), dict)


def test_broad_shell_ask_comes_first_and_protection_denies_are_last() -> None:
    rules = _load()["permissions"]
    effects = [rule["effect"] for rule in rules]

    assert rules[0] == {"action": "*", "resource": "*", "effect": "allow"}
    assert rules[1] == {"action": "shell", "resource": "*", "effect": "ask"}
    assert "deny" not in effects[:2]

    last_ask = max(i for i, effect in enumerate(effects) if effect == "ask")
    protected_indexes = [
        i
        for i, rule in enumerate(rules)
        if rule["action"] == "external_directory"
        and rule["resource"].startswith(("D:/Dont Read It Please", "/mnt/d/"))
    ]
    assert protected_indexes, "protected directory rules are missing"
    assert min(protected_indexes) > last_ask

    config_denies = [
        i
        for i, rule in enumerate(rules)
        if rule["action"] == "edit" and rule["resource"] == "*opencode.json*"
    ]
    assert config_denies and config_denies[0] > last_ask

    assert "deny" == rules[-1]["effect"]
    assert rules[-1]["resource"] == "*GLOBAL.ENV*"
    protected_names = ("*Dont*Read*It*Please*", "*dont*read*it*please*")
    assert all(
        i > last_ask
        for i, rule in enumerate(rules)
        if rule["resource"].startswith(protected_names)
    )


def test_no_duplicate_rules() -> None:
    rules = _load()["permissions"]
    seen: set[tuple[str, str, str]] = set()
    duplicates = [
        rule
        for rule in rules
        if (rule["action"], rule["resource"], rule["effect"]) in seen
        or seen.add((rule["action"], rule["resource"], rule["effect"]))
    ]
    assert not duplicates


def test_required_protection_rules_exist() -> None:
    rules = _load()["permissions"]
    keys = {(r["action"], r["resource"], r["effect"]) for r in rules}

    for action in ("read", "edit", "list", "glob", "grep", "shell"):
        assert (action, "*Dont*Read*It*Please*", "deny") in keys
        assert (action, "*dont*read*it*please*", "deny") in keys
    for action in ("read", "edit", "shell"):
        assert (action, "*global.env*", "deny") in keys
    assert ("external_directory", "D:/Dont Read It Please", "deny") in keys
    assert ("external_directory", "D:/Dont Read It Please/*", "deny") in keys
    assert ("edit", "*opencode.json*", "deny") in keys
    assert ("shell", "*opencode.json*", "deny") in keys
    assert ("shell", "*OPENCODE.JSON*", "deny") in keys
    assert ("shell", "*OPENCODE_CONFIG*", "deny") in keys


def test_agent_profiles_cannot_run_shell_or_edit() -> None:
    agents = _load()["agents"]
    for name in ("explore", "plan"):
        rules = agents[name]["permissions"]
        assert {"action": "shell", "resource": "*", "effect": "deny"} in rules
        assert {"action": "edit", "resource": "*", "effect": "deny"} in rules
