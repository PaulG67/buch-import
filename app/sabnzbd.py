"""SABnzbd-Anbindung: Kategorien lesen und NZB oder ZIP übergeben."""

from __future__ import annotations

import io
import json
import uuid
import zipfile
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from app.newznab import USER_AGENT, nzb_filename

USER_AGENT_SAB = USER_AGENT


class SabnzbdError(Exception):
    """Fehler von SABnzbd oder bei der Verbindung."""


def sab_api_url(base_url: str) -> str:
    base = (base_url or "").rstrip("/")
    if base.endswith("/api"):
        return base
    if base.endswith("/sabnzbd"):
        return base + "/api"
    return base + "/api"


def ping(base_url: str, api_key: str) -> dict[str, Any]:
    data = _get_json(base_url, api_key, {"mode": "version"})
    cats = categories(base_url, api_key)
    return {"ok": True, "version": data.get("version") or "", "categories": cats}


def categories(base_url: str, api_key: str) -> list[str]:
    data = _get_json(base_url, api_key, {"mode": "get_cats"})
    cats = data.get("categories") or []
    result = []
    for item in cats:
        name = str(item).strip()
        if name and name not in result:
            result.append(name)
    if "*" not in result:
        result.insert(0, "*")
    return result


def add_nzbs(
    base_url: str,
    api_key: str,
    files: list[tuple[str, bytes]],
    category: str = "",
) -> dict[str, Any]:
    if not files:
        raise SabnzbdError("Keine NZB-Datei zum Übergeben")
    if len(files) == 1:
        filename, payload = files[0]
        return _add_file(base_url, api_key, filename, payload, category, "application/x-nzb")
    archive = zip_nzbs(files)
    return _add_file(base_url, api_key, "buecher-nzb.zip", archive, category, "application/zip")


def zip_nzbs(files: list[tuple[str, bytes]]) -> bytes:
    buffer = io.BytesIO()
    used: set[str] = set()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for index, (name, payload) in enumerate(files, start=1):
            filename = nzb_filename(name, f"buch-{index}")
            original = filename
            counter = 2
            while filename.lower() in used:
                stem = original[:-4] if original.lower().endswith(".nzb") else original
                filename = f"{stem}-{counter}.nzb"
                counter += 1
            used.add(filename.lower())
            zf.writestr(filename, payload)
    return buffer.getvalue()


def _add_file(
    base_url: str,
    api_key: str,
    filename: str,
    payload: bytes,
    category: str,
    content_type: str,
) -> dict[str, Any]:
    if not api_key:
        raise SabnzbdError("SABnzbd-API-Key fehlt")
    params = {
        "mode": "addfile",
        "apikey": api_key,
        "output": "json",
        "nzbname": filename,
    }
    if category:
        params["cat"] = category
    body, headers = _multipart({"name": "nzbfile", "filename": filename, "content_type": content_type, "data": payload})
    url = sab_api_url(base_url) + "?" + urlencode(params)
    request = Request(url, data=body, headers={**headers, "User-Agent": USER_AGENT_SAB}, method="POST")
    raw = _open(request)
    try:
        data = json.loads(raw.decode("utf-8"))
    except json.JSONDecodeError as exc:
        raise SabnzbdError("SABnzbd hat keine gültige Antwort geliefert") from exc
    if not data.get("status", False) and data.get("status") != True:  # noqa: E712
        error = data.get("error") or "SABnzbd hat die Datei nicht angenommen"
        raise SabnzbdError(str(error))
    return data


def _get_json(base_url: str, api_key: str, params: dict[str, str]) -> dict[str, Any]:
    if not base_url:
        raise SabnzbdError("SABnzbd-URL fehlt")
    if not api_key:
        raise SabnzbdError("SABnzbd-API-Key fehlt")
    query = {"output": "json", "apikey": api_key, **params}
    url = sab_api_url(base_url) + "?" + urlencode(query)
    request = Request(url, headers={"User-Agent": USER_AGENT_SAB})
    raw = _open(request)
    try:
        data = json.loads(raw.decode("utf-8"))
    except json.JSONDecodeError as exc:
        raise SabnzbdError("SABnzbd hat keine gültige Antwort geliefert") from exc
    if isinstance(data, dict) and data.get("error"):
        raise SabnzbdError(str(data["error"]))
    if not isinstance(data, dict):
        raise SabnzbdError("SABnzbd-Antwort ist ungültig")
    return data


def _multipart(file_field: dict[str, Any]) -> tuple[bytes, dict[str, str]]:
    boundary = uuid.uuid4().hex
    filename = file_field["filename"]
    content_type = file_field["content_type"]
    data = file_field["data"]
    parts = [
        f"--{boundary}\r\n".encode("utf-8"),
        f'Content-Disposition: form-data; name="{file_field["name"]}"; filename="{filename}"\r\n'.encode("utf-8"),
        f"Content-Type: {content_type}\r\n\r\n".encode("utf-8"),
        data,
        f"\r\n--{boundary}--\r\n".encode("utf-8"),
    ]
    body = b"".join(parts)
    headers = {"Content-Type": f"multipart/form-data; boundary={boundary}"}
    return body, headers


def _open(request: Request) -> bytes:
    try:
        with urlopen(request, timeout=45) as response:
            return response.read()
    except HTTPError as exc:
        raise SabnzbdError(f"SABnzbd antwortet mit HTTP {exc.code}") from exc
    except URLError as exc:
        raise SabnzbdError(f"SABnzbd nicht erreichbar: {exc.reason}") from exc
    except TimeoutError as exc:
        raise SabnzbdError("SABnzbd antwortet nicht") from exc
