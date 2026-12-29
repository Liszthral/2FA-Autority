"""Theme and hotkey preferences, stored separately from the vault."""

from __future__ import annotations

import json

import vault

DEFAULT_THEME = "dark"
DEFAULT_HOTKEY = "Ctrl+Alt+A"


def settings_path():
    return vault.DATA_DIR / "settings.json"


def load_settings() -> dict:
    data = {"theme": DEFAULT_THEME, "hotkey": DEFAULT_HOTKEY}
    try:
        raw = json.loads(settings_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return data
    if isinstance(raw, dict):
        if raw.get("theme") in ("dark", "light"):
            data["theme"] = raw["theme"]
        if isinstance(raw.get("hotkey"), str) and raw["hotkey"].strip():
            data["hotkey"] = raw["hotkey"].strip()
    return data


def save_settings(data: dict) -> None:
    try:
        vault.DATA_DIR.mkdir(parents=True, exist_ok=True)
        path = settings_path()
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        pass
