"""Einstellungen und lokaler Verlauf."""

from __future__ import annotations

import json
import os
from copy import deepcopy
from pathlib import Path
from typing import Any

INDEXER_PRESETS = [
    {
        "id": "treasure-maps",
        "name": "Treasure Maps",
        "url": "https://treasure-maps.com",
    },
    {
        "id": "custom",
        "name": "Eigener Newznab-Indexer",
        "url": "",
    },
]

DEFAULTS: dict[str, Any] = {
    "indexer_preset": "treasure-maps",
    "indexer_url": "https://treasure-maps.com",
    "indexer_api_key": "",
    "sabnzbd_url": "",
    "sabnzbd_api_key": "",
    "sabnzbd_category": "",
    "sabnzbd_music_category": "",
    "language": "de",
    "kind": "ebook",
    "hide_grabbed": True,
    "page_size": 50,
    "sort": "listed",
    "oidc_enabled": False,
    "oidc_issuer": "",
    "oidc_client_id": "",
    "oidc_client_secret": "",
    "public_url": "",
    "navidrome_url": "",
    "navidrome_user": "",
    "navidrome_password": "",
}

SECRET_KEYS = ("indexer_api_key", "sabnzbd_api_key", "oidc_client_secret", "navidrome_password")


def config_dir() -> Path:
    env = os.environ.get("CONFIG_DIR")
    if env:
        return Path(env)
    if os.name == "nt":
        return Path(__file__).resolve().parent.parent / "config"
    return Path("/config")


def settings_path() -> Path:
    return config_dir() / "settings.json"


def history_path() -> Path:
    return config_dir() / "history.json"


def _read_json(path: Path, fallback: Any) -> Any:
    if not path.is_file():
        return deepcopy(fallback)
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return deepcopy(fallback)


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def load_settings() -> dict[str, Any]:
    stored = _read_json(settings_path(), {})
    settings = deepcopy(DEFAULTS)
    if isinstance(stored, dict):
        for key in DEFAULTS:
            if key in stored:
                settings[key] = stored[key]
    settings["page_size"] = _clamp_int(settings.get("page_size"), 10, 100, 50)
    if settings.get("kind") not in {"ebook", "mags", "comics", "all"}:
        settings["kind"] = "ebook"
    if settings.get("sort") not in {"listed", "published"}:
        settings["sort"] = "listed"
    settings["hide_grabbed"] = bool(settings.get("hide_grabbed"))
    settings["oidc_enabled"] = bool(settings.get("oidc_enabled"))
    settings["oidc_issuer"] = normalize_url(str(settings.get("oidc_issuer") or ""))
    settings["public_url"] = normalize_url(str(settings.get("public_url") or ""))
    settings["navidrome_url"] = normalize_url(str(settings.get("navidrome_url") or ""))
    settings["navidrome_user"] = str(settings.get("navidrome_user") or "").strip()
    preset_ids = {item["id"] for item in INDEXER_PRESETS}
    if settings.get("indexer_preset") not in preset_ids:
        settings["indexer_preset"] = "custom"
    if settings["indexer_preset"] != "custom":
        preset = next(item for item in INDEXER_PRESETS if item["id"] == settings["indexer_preset"])
        settings["indexer_url"] = preset["url"]
    _apply_env_defaults(settings, stored if isinstance(stored, dict) else {})
    return settings


def _apply_env_defaults(settings: dict[str, Any], stored: dict[str, Any]) -> None:
    mapping = {
        "INDEXER_URL": "indexer_url",
        "INDEXER_API_KEY": "indexer_api_key",
        "SABNZBD_URL": "sabnzbd_url",
        "SABNZBD_API_KEY": "sabnzbd_api_key",
        "SABNZBD_CATEGORY": "sabnzbd_category",
        "NAVIDROME_URL": "navidrome_url",
        "NAVIDROME_USER": "navidrome_user",
        "NAVIDROME_PASSWORD": "navidrome_password",
    }
    for env_name, key in mapping.items():
        value = (os.environ.get(env_name) or "").strip()
        if not value:
            continue
        if stored.get(key):
            continue
        settings[key] = normalize_url(value) if key.endswith("_url") else value
        if key == "indexer_url" and value.rstrip("/") != "https://treasure-maps.com":
            settings["indexer_preset"] = "custom"


def save_settings(payload: dict[str, Any]) -> dict[str, Any]:
    current = load_settings()
    for key in DEFAULTS:
        if key in payload:
            current[key] = payload[key]
    current["indexer_url"] = normalize_url(str(current.get("indexer_url") or ""))
    current["sabnzbd_url"] = normalize_url(str(current.get("sabnzbd_url") or ""))
    current["sabnzbd_category"] = str(current.get("sabnzbd_category") or "").strip()
    current["sabnzbd_music_category"] = str(current.get("sabnzbd_music_category") or "").strip()
    current["navidrome_url"] = normalize_url(str(current.get("navidrome_url") or ""))
    current["navidrome_user"] = str(current.get("navidrome_user") or "").strip()
    current["page_size"] = _clamp_int(current.get("page_size"), 10, 100, 50)
    current["hide_grabbed"] = bool(current.get("hide_grabbed"))
    current["oidc_enabled"] = bool(current.get("oidc_enabled"))
    current["oidc_issuer"] = normalize_url(str(current.get("oidc_issuer") or ""))
    current["oidc_client_id"] = str(current.get("oidc_client_id") or "").strip()
    current["public_url"] = normalize_url(str(current.get("public_url") or ""))
    if current["oidc_enabled"] and (not current["oidc_issuer"] or not current["oidc_client_id"] or not current.get("oidc_client_secret")):
        raise ValueError("Für Pocket ID braucht es Issuer, Client-ID und Client-Secret")
    if current.get("kind") not in {"ebook", "mags", "comics", "all"}:
        raise ValueError("Unbekannte Buchart")
    if current.get("sort") not in {"listed", "published"}:
        raise ValueError("Unbekannte Sortierung")
    preset_ids = {item["id"] for item in INDEXER_PRESETS}
    if current.get("indexer_preset") not in preset_ids:
        current["indexer_preset"] = "custom"
    if current["indexer_preset"] != "custom":
        preset = next(item for item in INDEXER_PRESETS if item["id"] == current["indexer_preset"])
        current["indexer_url"] = preset["url"]
    elif not current["indexer_url"]:
        raise ValueError("Für einen eigenen Indexer braucht es eine URL")
    _write_json(settings_path(), current)
    return current


def public_settings(settings: dict[str, Any] | None = None) -> dict[str, Any]:
    data = dict(settings or load_settings())
    data["indexer_api_key_set"] = bool(data.get("indexer_api_key"))
    data["sabnzbd_api_key_set"] = bool(data.get("sabnzbd_api_key"))
    data["indexer_api_key"] = ""
    data["sabnzbd_api_key"] = ""
    data["oidc_client_secret_set"] = bool(data.get("oidc_client_secret"))
    data["oidc_client_secret"] = ""
    data["navidrome_password_set"] = bool(data.get("navidrome_password"))
    data["navidrome_password"] = ""
    data["navidrome_configured"] = bool(
        data.get("navidrome_url") and data.get("navidrome_user") and data.get("navidrome_password_set")
    )
    data["presets"] = INDEXER_PRESETS
    return data


def normalize_url(value: str) -> str:
    text = (value or "").strip().rstrip("/")
    if not text:
        return ""
    if "://" not in text:
        text = "http://" + text
    return text


def _clamp_int(value: Any, minimum: int, maximum: int, fallback: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return fallback
    return max(minimum, min(maximum, number))
