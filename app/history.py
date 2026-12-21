"""Kompakter Verlauf bereits an SABnzbd übergebener Bücher."""

from __future__ import annotations

import re
from typing import Any

from app.config import _read_json, _write_json, history_path

ISBN_DIGITS = re.compile(r"[^0-9Xx]")
NON_WORD = re.compile(r"[^\w\s]", re.UNICODE)
SPACES = re.compile(r"\s+")


def load_history() -> list[dict[str, Any]]:
    stored = _read_json(history_path(), [])
    if not isinstance(stored, list):
        return []
    return [item for item in stored if isinstance(item, dict)]


def save_history(items: list[dict[str, Any]]) -> None:
    _write_json(history_path(), items)


def add_history(entries: list[dict[str, Any]]) -> None:
    history = load_history()
    history = [_compact(entry) for entry in entries] + history
    save_history(history)


def known_match(item: dict[str, Any], history: list[dict[str, Any]] | None = None) -> dict[str, Any] | None:
    rows = history if history is not None else load_history()
    guid = str(item.get("guid") or "").strip()
    isbn = isbn_key(item.get("isbn") or "")
    title_key = book_key(item)
    for row in rows:
        if guid and guid == str(row.get("guid") or "").strip():
            return row
        if isbn and isbn == isbn_key(row.get("isbn") or ""):
            return row
        if title_key and title_key == book_key(row):
            return row
    return None


def mark_known(item: dict[str, Any], history: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    row = dict(item)
    match = known_match(row, history)
    row["grabbed"] = bool(match)
    row["grabbed_when"] = (match or {}).get("when") or ""
    row["grabbed_title"] = (match or {}).get("title") or ""
    return row


def already_known(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    history = load_history()
    found = []
    for item in items:
        match = known_match(item, history)
        if match:
            found.append(
                {
                    "guid": item.get("guid") or "",
                    "title": item.get("title") or match.get("title") or "",
                    "when": match.get("when") or "",
                }
            )
    return found


def isbn_key(value: str) -> str:
    digits = ISBN_DIGITS.sub("", value or "").upper()
    if len(digits) == 10:
        return _isbn10_to_13(digits)
    if len(digits) == 13:
        return digits
    return ""


def book_key(item: dict[str, Any]) -> str:
    title = _norm(item.get("booktitle") or item.get("title") or "")
    author = _norm(item.get("author") or "")
    if not title:
        return ""
    if author:
        return f"{author}|{title}"
    return f"|{title}"


def _compact(entry: dict[str, Any]) -> dict[str, Any]:
    return {
        "guid": str(entry.get("guid") or ""),
        "title": str(entry.get("title") or ""),
        "booktitle": str(entry.get("booktitle") or ""),
        "author": str(entry.get("author") or ""),
        "isbn": isbn_key(str(entry.get("isbn") or "")) or str(entry.get("isbn") or ""),
        "category": str(entry.get("category") or ""),
        "when": str(entry.get("when") or ""),
    }


def _norm(value: str) -> str:
    text = NON_WORD.sub(" ", (value or "").casefold())
    return SPACES.sub(" ", text).strip()


def _isbn10_to_13(isbn10: str) -> str:
    core = "978" + isbn10[:9]
    total = sum((1 if index % 2 == 0 else 3) * int(digit) for index, digit in enumerate(core))
    check = (10 - (total % 10)) % 10
    return core + str(check)
