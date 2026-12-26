"""Sitzung, Login-Schutz und Secret."""

from __future__ import annotations

import os
import secrets
import tempfile
from pathlib import Path

from flask import jsonify, redirect, request, session, url_for

from app.config import config_dir
from app.users import get_user, public_user, users_exist

PUBLIC_ENDPOINTS = {
    "health",
    "login",
    "login_post",
    "setup",
    "setup_post",
    "oidc_start",
    "oidc_callback",
    "static",
    "favicon",
}


def secret_key() -> str:
    env = (os.environ.get("SECRET_KEY") or "").strip()
    if env:
        return env
    for folder in (config_dir(), Path(tempfile.gettempdir()) / "buch-import"):
        path = folder / "secret.key"
        try:
            if path.is_file():
                value = path.read_text(encoding="utf-8").strip()
                if value:
                    return value
            value = secrets.token_hex(32)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(value, encoding="utf-8")
            try:
                path.chmod(0o600)
            except OSError:
                pass
            return value
        except OSError:
            continue
    return secrets.token_hex(32)


def current_user() -> dict | None:
    user_id = session.get("user_id")
    if not user_id:
        return None
    user = get_user(str(user_id))
    if not user or not user.get("enabled", True):
        session.clear()
        return None
    return user


def login_user(user: dict) -> None:
    session.clear()
    session["user_id"] = user["id"]
    session.permanent = True


def logout_user() -> None:
    session.clear()


def require_login():
    if request.endpoint in PUBLIC_ENDPOINTS or request.endpoint is None:
        return None
    if not users_exist():
        if request.path.startswith("/api/"):
            return jsonify({"error": "Zuerst einen Administrator anlegen", "setup": True}), 401
        return redirect(url_for("setup"))
    user = current_user()
    if user:
        if _admin_only(request.path) and not user.get("is_admin"):
            if request.path.startswith("/api/"):
                return jsonify({"error": "Nur Administratoren"}), 403
            return redirect(url_for("index"))
        return None
    if request.path.startswith("/api/"):
        return jsonify({"error": "Bitte anmelden", "login": True}), 401
    return redirect(url_for("login", next=request.path))


def session_payload() -> dict:
    user = current_user()
    return {
        "setup_needed": not users_exist(),
        "user": public_user(user) if user else None,
    }


def _admin_only(path: str) -> bool:
    return (
        path.startswith("/api/users")
        or path.startswith("/api/settings")
        or path.startswith("/api/indexer")
        or path.startswith("/api/sabnzbd")
        or path.startswith("/api/oidc")
        or path.startswith("/api/navidrome/test")
    )
