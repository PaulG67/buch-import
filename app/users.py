"""Lokale Benutzerverwaltung."""

from __future__ import annotations

import re
import uuid
from typing import Any

from werkzeug.security import check_password_hash, generate_password_hash

from app.config import _read_json, _write_json, config_dir

USERNAME_RE = re.compile(r"^[A-Za-z0-9._-]{2,40}$")


def users_path():
    return config_dir() / "users.json"


def load_users() -> list[dict[str, Any]]:
    stored = _read_json(users_path(), [])
    if not isinstance(stored, list):
        return []
    return [item for item in stored if isinstance(item, dict) and item.get("id")]


def save_users(users: list[dict[str, Any]]) -> None:
    _write_json(users_path(), users)


def users_exist() -> bool:
    return bool(load_users())


def public_user(user: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": user.get("id"),
        "username": user.get("username") or "",
        "display_name": user.get("display_name") or user.get("username") or "",
        "email": user.get("email") or "",
        "allow_password": bool(user.get("allow_password")),
        "password_set": bool(user.get("password_hash")),
        "oidc_sub": user.get("oidc_sub") or "",
        "is_admin": bool(user.get("is_admin")),
        "enabled": bool(user.get("enabled", True)),
    }


def get_user(user_id: str) -> dict[str, Any] | None:
    for user in load_users():
        if user.get("id") == user_id:
            return user
    return None


def find_by_username(username: str) -> dict[str, Any] | None:
    needle = (username or "").strip().lower()
    for user in load_users():
        if str(user.get("username") or "").lower() == needle:
            return user
    return None


def find_for_oidc(sub: str, email: str = "", username: str = "") -> dict[str, Any] | None:
    sub = (sub or "").strip()
    email = (email or "").strip().lower()
    username = (username or "").strip().lower()
    users = load_users()
    if sub:
        for user in users:
            if str(user.get("oidc_sub") or "") == sub:
                return user
    if email:
        for user in users:
            if str(user.get("email") or "").strip().lower() == email:
                return user
    if username:
        for user in users:
            if str(user.get("username") or "").strip().lower() == username:
                return user
    return None


def create_user(
    *,
    username: str,
    password: str = "",
    display_name: str = "",
    email: str = "",
    allow_password: bool = True,
    is_admin: bool = False,
    enabled: bool = True,
    oidc_sub: str = "",
) -> dict[str, Any]:
    username = _clean_username(username)
    if find_by_username(username):
        raise ValueError("Dieser Benutzername ist schon vergeben")
    if allow_password:
        _check_password(password)
    elif password:
        _check_password(password)
    user = {
        "id": uuid.uuid4().hex,
        "username": username,
        "display_name": (display_name or username).strip()[:80],
        "email": (email or "").strip()[:120],
        "password_hash": generate_password_hash(password) if password else "",
        "allow_password": bool(allow_password),
        "oidc_sub": (oidc_sub or "").strip(),
        "is_admin": bool(is_admin),
        "enabled": bool(enabled),
    }
    if user["allow_password"] and not user["password_hash"]:
        raise ValueError("Für die Passwort-Anmeldung braucht es ein Passwort")
    users = load_users()
    users.append(user)
    save_users(users)
    return user


def update_user(user_id: str, payload: dict[str, Any], *, actor_id: str) -> dict[str, Any]:
    users = load_users()
    target = None
    for user in users:
        if user.get("id") == user_id:
            target = user
            break
    if target is None:
        raise ValueError("Benutzer nicht gefunden")
    if "username" in payload:
        username = _clean_username(str(payload.get("username") or ""))
        other = find_by_username(username)
        if other and other.get("id") != user_id:
            raise ValueError("Dieser Benutzername ist schon vergeben")
        target["username"] = username
    if "display_name" in payload:
        target["display_name"] = str(payload.get("display_name") or target["username"]).strip()[:80]
    if "email" in payload:
        target["email"] = str(payload.get("email") or "").strip()[:120]
    if "allow_password" in payload:
        target["allow_password"] = bool(payload.get("allow_password"))
    if "is_admin" in payload:
        target["is_admin"] = bool(payload.get("is_admin"))
    if "enabled" in payload:
        target["enabled"] = bool(payload.get("enabled"))
    if "oidc_sub" in payload:
        target["oidc_sub"] = str(payload.get("oidc_sub") or "").strip()
    password = str(payload.get("password") or "")
    if password:
        _check_password(password)
        target["password_hash"] = generate_password_hash(password)
    if target.get("allow_password") and not target.get("password_hash"):
        raise ValueError("Für die Passwort-Anmeldung braucht es ein Passwort")
    _ensure_admin_remains(users, actor_id)
    save_users(users)
    return target


def reset_password(user_id: str, password: str, *, actor_id: str) -> dict[str, Any]:
    _check_password(password)
    return update_user(
        user_id,
        {"password": password, "allow_password": True},
        actor_id=actor_id,
    )


def change_own_password(user_id: str, current_password: str, new_password: str) -> dict[str, Any]:
    users = load_users()
    target = next((user for user in users if user.get("id") == user_id), None)
    if target is None or not target.get("enabled", True):
        raise ValueError("Benutzer nicht gefunden")
    stored = str(target.get("password_hash") or "")
    if not stored or not check_password_hash(stored, current_password or ""):
        raise ValueError("Das aktuelle Passwort stimmt nicht")
    if (current_password or "") == (new_password or ""):
        raise ValueError("Das neue Passwort muss sich vom bisherigen unterscheiden")
    _check_password(new_password)
    target["password_hash"] = generate_password_hash(new_password)
    save_users(users)
    return target


def delete_user(user_id: str, *, actor_id: str) -> None:
    if user_id == actor_id:
        raise ValueError("Du kannst dich nicht selbst löschen")
    users = load_users()
    remaining = [user for user in users if user.get("id") != user_id]
    if len(remaining) == len(users):
        raise ValueError("Benutzer nicht gefunden")
    _ensure_admin_remains(remaining, actor_id)
    save_users(remaining)


def authenticate(username: str, password: str) -> dict[str, Any]:
    user = find_by_username(username)
    if not user or not user.get("enabled", True):
        raise ValueError("Anmeldung fehlgeschlagen")
    if not user.get("allow_password"):
        raise ValueError("Für diesen Benutzer ist nur die Anmeldung über Pocket ID erlaubt")
    if not user.get("password_hash") or not check_password_hash(user["password_hash"], password or ""):
        raise ValueError("Anmeldung fehlgeschlagen")
    return user


def bind_oidc(user: dict[str, Any], sub: str) -> dict[str, Any]:
    sub = (sub or "").strip()
    if not sub:
        return user
    users = load_users()
    for item in users:
        if item.get("id") == user.get("id"):
            item["oidc_sub"] = sub
            save_users(users)
            return item
    return user


def _clean_username(username: str) -> str:
    text = (username or "").strip()
    if not USERNAME_RE.match(text):
        raise ValueError("Benutzername: 2–40 Zeichen, nur Buchstaben, Zahlen, Punkt, Unterstrich oder Bindestrich")
    return text


def _check_password(password: str) -> None:
    if len(password or "") < 8:
        raise ValueError("Das Passwort muss mindestens 8 Zeichen haben")


def _ensure_admin_remains(users: list[dict[str, Any]], actor_id: str) -> None:
    admins = [user for user in users if user.get("is_admin") and user.get("enabled", True)]
    if not admins:
        raise ValueError("Es muss mindestens ein aktiver Administrator bleiben")
    actor = next((user for user in users if user.get("id") == actor_id), None)
    if actor and not actor.get("is_admin"):
        raise ValueError("Nur Administratoren dürfen Benutzer verwalten")
