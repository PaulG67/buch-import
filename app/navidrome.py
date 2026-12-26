"""Navidrome-Anbindung über die Subsonic-API."""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import unicodedata
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from app.newznab import USER_AGENT

CLIENT_NAME = "buch-import"
API_VERSION = "1.16.1"


class NavidromeError(Exception):
    """Fehler von Navidrome oder bei der Verbindung."""


def ping(base_url: str, username: str, password: str) -> dict[str, Any]:
    data = _call(base_url, username, password, "ping")
    return {
        "ok": True,
        "version": str(data.get("serverVersion") or data.get("version") or ""),
        "type": str(data.get("type") or "navidrome"),
    }


def get_playlists(base_url: str, username: str, password: str) -> list[dict[str, Any]]:
    data = _call(base_url, username, password, "getPlaylists")
    raw = ((data.get("playlists") or {}).get("playlist")) or []
    items = _as_list(raw)
    result = []
    for item in items:
        playlist_id = str(item.get("id") or "").strip()
        name = str(item.get("name") or "").strip()
        if not playlist_id or not name:
            continue
        result.append(
            {
                "id": playlist_id,
                "name": name,
                "song_count": _as_int(item.get("songCount")),
                "owner": str(item.get("owner") or ""),
            }
        )
    result.sort(key=lambda row: row["name"].lower())
    return result


def find_song(
    base_url: str,
    username: str,
    password: str,
    title: str,
    artist: str = "",
    album: str = "",
) -> dict[str, Any]:
    wanted_title = (title or "").strip()
    if not wanted_title:
        raise NavidromeError(
            "Bitte den Liedtitel angeben. Es wird nur ein einzelnes Lied zur Playlist hinzugefügt, nicht das ganze Album."
        )
    queries = []
    if artist:
        queries.append(f"{wanted_title} {artist}".strip())
        queries.append(f"{artist} {wanted_title}".strip())
    queries.append(wanted_title)
    seen: set[str] = set()
    songs: list[dict[str, Any]] = []
    for query in queries:
        for song in _search_songs(base_url, username, password, query):
            song_id = str(song.get("id") or "").strip()
            if not song_id or song_id in seen:
                continue
            seen.add(song_id)
            songs.append(song)
        match = best_song(songs, wanted_title, artist, album)
        if match:
            return match
    raise NavidromeError(
        f"«{wanted_title}» ist in der Navidrome-Bibliothek nicht vorhanden. "
        "Zuerst herunterladen und in Navidrome einlesen, danach das Lied zur Playlist hinzufügen."
    )


def add_song_to_playlist(
    base_url: str,
    username: str,
    password: str,
    *,
    title: str,
    artist: str = "",
    album: str = "",
    playlist_id: str = "",
    playlist_name: str = "",
) -> dict[str, Any]:
    song = find_song(base_url, username, password, title, artist, album)
    song_id = str(song.get("id") or "").strip()
    if not song_id:
        raise NavidromeError("Navidrome hat keine Song-Kennung geliefert")
    wanted_id = (playlist_id or "").strip()
    wanted_name = (playlist_name or "").strip()
    if wanted_id:
        _call(
            base_url,
            username,
            password,
            "updatePlaylist",
            {"playlistId": wanted_id, "songIdToAdd": song_id},
        )
        name = wanted_name or _playlist_name(base_url, username, password, wanted_id)
        return {
            "ok": True,
            "created": False,
            "playlist_id": wanted_id,
            "playlist_name": name,
            "song": public_song(song),
        }
    if not wanted_name:
        raise NavidromeError("Bitte eine Playlist wählen oder einen neuen Namen eingeben.")
    data = _call(
        base_url,
        username,
        password,
        "createPlaylist",
        {"name": wanted_name, "songId": song_id},
    )
    created = data.get("playlist") if isinstance(data.get("playlist"), dict) else {}
    new_id = str((created or {}).get("id") or "").strip()
    if not new_id:
        new_id = _playlist_id_by_name(base_url, username, password, wanted_name)
    if not new_id:
        raise NavidromeError("Die neue Playlist konnte nicht angelegt werden")
    if not _playlist_contains_song(base_url, username, password, new_id, song_id):
        _call(
            base_url,
            username,
            password,
            "updatePlaylist",
            {"playlistId": new_id, "songIdToAdd": song_id},
        )
    return {
        "ok": True,
        "created": True,
        "playlist_id": new_id,
        "playlist_name": wanted_name,
        "song": public_song(song),
    }


def public_song(song: dict[str, Any]) -> dict[str, str]:
    return {
        "id": str(song.get("id") or ""),
        "title": str(song.get("title") or ""),
        "artist": str(song.get("artist") or ""),
        "album": str(song.get("album") or ""),
    }


def best_song(
    songs: list[dict[str, Any]],
    title: str,
    artist: str = "",
    album: str = "",
) -> dict[str, Any] | None:
    wanted_title = _fold(title)
    wanted_artist = _fold(artist)
    wanted_album = _fold(album)
    if not wanted_title:
        return None
    scored: list[tuple[int, dict[str, Any]]] = []
    for song in songs:
        song_title = _fold(str(song.get("title") or ""))
        if not song_title:
            continue
        if song_title != wanted_title and wanted_title not in song_title and song_title not in wanted_title:
            continue
        score = 0
        if song_title == wanted_title:
            score += 50
        elif song_title.startswith(wanted_title) or wanted_title.startswith(song_title):
            score += 20
        else:
            score += 5
        song_artist = _fold(str(song.get("artist") or ""))
        if wanted_artist:
            if song_artist == wanted_artist:
                score += 30
            elif wanted_artist in song_artist or song_artist in wanted_artist:
                score += 15
            else:
                continue
        song_album = _fold(str(song.get("album") or ""))
        if wanted_album and song_album == wanted_album:
            score += 10
        elif wanted_album and wanted_album in song_album:
            score += 4
        scored.append((score, song))
    if not scored:
        return None
    scored.sort(key=lambda item: item[0], reverse=True)
    return scored[0][1]


def rest_url(base_url: str, method: str) -> str:
    base = (base_url or "").rstrip("/")
    if not base:
        raise NavidromeError("Navidrome-URL fehlt")
    if base.endswith("/rest"):
        return f"{base}/{method}.view"
    return f"{base}/rest/{method}.view"


def _search_songs(base_url: str, username: str, password: str, query: str) -> list[dict[str, Any]]:
    params = {
        "query": query,
        "artistCount": "0",
        "albumCount": "0",
        "songCount": "25",
    }
    try:
        data = _call(base_url, username, password, "search3", params)
        raw = ((data.get("searchResult3") or {}).get("song")) or []
    except NavidromeError:
        data = _call(base_url, username, password, "search2", params)
        raw = ((data.get("searchResult2") or {}).get("song")) or []
    return [item for item in _as_list(raw) if isinstance(item, dict)]


def _playlist_name(base_url: str, username: str, password: str, playlist_id: str) -> str:
    for item in get_playlists(base_url, username, password):
        if item["id"] == playlist_id:
            return item["name"]
    return "Playlist"


def _playlist_id_by_name(base_url: str, username: str, password: str, name: str) -> str:
    wanted = name.strip().lower()
    for item in get_playlists(base_url, username, password):
        if item["name"].strip().lower() == wanted:
            return item["id"]
    return ""


def _playlist_contains_song(
    base_url: str,
    username: str,
    password: str,
    playlist_id: str,
    song_id: str,
) -> bool:
    try:
        data = _call(base_url, username, password, "getPlaylist", {"id": playlist_id})
    except NavidromeError:
        return False
    playlist = data.get("playlist") if isinstance(data.get("playlist"), dict) else {}
    entries = _as_list((playlist or {}).get("entry") or [])
    return any(str(item.get("id") or "") == song_id for item in entries if isinstance(item, dict))


def _call(
    base_url: str,
    username: str,
    password: str,
    method: str,
    params: dict[str, str] | None = None,
) -> dict[str, Any]:
    if not username:
        raise NavidromeError("Navidrome-Benutzername fehlt")
    if not password:
        raise NavidromeError("Navidrome-Passwort fehlt")
    query = {**_auth_params(username, password), **(params or {})}
    url = rest_url(base_url, method) + "?" + urlencode(query)
    request = Request(url, headers={"User-Agent": USER_AGENT})
    raw = _open(request)
    try:
        payload = json.loads(raw.decode("utf-8"))
    except json.JSONDecodeError as exc:
        raise NavidromeError("Navidrome hat keine gültige Antwort geliefert") from exc
    data = payload.get("subsonic-response") if isinstance(payload, dict) else None
    if not isinstance(data, dict):
        raise NavidromeError("Navidrome-Antwort ist ungültig")
    if str(data.get("status") or "") != "ok":
        error = data.get("error") if isinstance(data.get("error"), dict) else {}
        message = str((error or {}).get("message") or "Navidrome hat die Anfrage abgelehnt")
        raise NavidromeError(message)
    return data


def _auth_params(username: str, password: str) -> dict[str, str]:
    salt = secrets.token_hex(8)
    token = hashlib.md5((password + salt).encode("utf-8")).hexdigest()
    return {
        "u": username,
        "t": token,
        "s": salt,
        "v": API_VERSION,
        "c": CLIENT_NAME,
        "f": "json",
    }


def _open(request: Request) -> bytes:
    try:
        with urlopen(request, timeout=30) as response:
            return response.read()
    except HTTPError as exc:
        raise NavidromeError(f"Navidrome antwortet mit HTTP {exc.code}") from exc
    except URLError as exc:
        raise NavidromeError(f"Navidrome nicht erreichbar: {exc.reason}") from exc
    except TimeoutError as exc:
        raise NavidromeError("Navidrome antwortet nicht") from exc


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]


def _as_int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _fold(value: str) -> str:
    text = unicodedata.normalize("NFKD", value or "")
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", "", text.lower())
