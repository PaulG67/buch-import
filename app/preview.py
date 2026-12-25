"""YouTube-Vorschau für Musiktitel, ohne Audio-Download."""

from __future__ import annotations

import json
import re
import threading
from datetime import datetime, timedelta, timezone
from typing import Any
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from app.newznab import parse_music_release

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
SEARCH_TIMEOUT = 12
CACHE_TTL = timedelta(minutes=30)
VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
YT_DATA_MARK = "var ytInitialData = "
BAD_TITLE_RE = re.compile(
    r"\b(?:karaoke|nightcore|reaction|reactions|reacts|reaktion|reaktionen|8d audio|slowed|reverb|sped up|cover|remix|remixed|tribute|unofficial|fanvideo|fan video)\b",
    re.I,
)
NOISE_RE = re.compile(
    r"\b(?:DTS(?:-HD)?|HD|HRA|OV|Atmos|TrueHD|FLAC|MP3|WEB|SACD|Blu-?ray|REPACK|PROPER)\b",
    re.I,
)
FORMAT_PAREN_RE = re.compile(
    r"[\(\[]\s*(?:OV|FLAC|MP3|WEB|DTS(?:-HD)?|HD|HRA|Atmos|TrueHD|SACD|Blu-?ray|\d+\s*bit[^)\]]*)\s*[\)\]]",
    re.I,
)

_LOCK = threading.Lock()
_CACHE: dict[str, dict[str, Any]] = {}


class PreviewError(Exception):
    pass


def preview_query(title: str = "", artist: str = "", album: str = "", track: str = "") -> str:
    parsed = parse_music_release(title)
    artist = _clean_preview_text(artist or parsed.get("artist") or "")
    album = _clean_preview_text(album or parsed.get("album") or "")
    track = _clean_preview_text(track or parsed.get("track") or "")
    if artist and track:
        return f"{artist} {track}".strip()
    if artist and album:
        return f"{artist} {album}".strip()
    if artist and title:
        return f"{artist} {album or _clean_preview_text(title)}".strip()
    return (album or track or _clean_preview_text(title) or "").strip()


def find_music_preview(
    title: str = "",
    artist: str = "",
    album: str = "",
    track: str = "",
) -> dict[str, Any]:
    query = preview_query(title, artist, album, track)
    if not query:
        raise PreviewError("Für die Vorschau fehlt ein Musiktitel")
    cached = _cache_get(query)
    if cached:
        return cached
    html = _fetch_search(query)
    items = rank_preview_items(parse_search_results(html), artist=artist, album=album, track=track, title=title)
    items = _prefer_embeddable(items)
    payload = {
        "query": query,
        "search_url": "https://www.youtube.com/results?" + urlencode({"search_query": query}),
        "items": items[:8],
    }
    if not payload["items"]:
        raise PreviewError("Keine YouTube-Vorschau gefunden")
    _cache_set(query, payload)
    return payload


def parse_search_results(html: str) -> list[dict[str, str]]:
    found: list[dict[str, str]] = []
    seen: set[str] = set()
    data = _yt_initial_data(html or "")
    if data:
        _walk_videos(data, found, seen)
    if found:
        return found
    for video_id in re.findall(r'"videoId":"([A-Za-z0-9_-]{11})"', html or ""):
        if video_id in seen:
            continue
        seen.add(video_id)
        found.append(_preview_item(video_id, "", ""))
    return found


def rank_preview_items(
    items: list[dict[str, str]],
    artist: str = "",
    album: str = "",
    track: str = "",
    title: str = "",
) -> list[dict[str, str]]:
    parsed = parse_music_release(title)
    artist = _clean_preview_text(artist or parsed.get("artist") or "")
    album = _clean_preview_text(album or parsed.get("album") or "")
    track = _clean_preview_text(track or parsed.get("track") or "")
    scored = []
    for index, item in enumerate(items):
        scored.append((_score(item, artist, album, track, title), -index, item))
    scored.sort(reverse=True)
    return [item for _score_value, _index, item in scored]


def _score(item: dict[str, str], artist: str, album: str, track: str, query_title: str = "") -> int:
    title = (item.get("title") or "").lower()
    channel = (item.get("channel") or "").lower()
    query = f"{artist} {album} {track} {query_title}".lower()
    score = 0
    artist_l = artist.lower()
    album_l = album.lower()
    track_l = track.lower()
    if artist_l and artist_l in title:
        score += 5
    if artist_l and title.startswith(artist_l):
        score += 8
    if artist_l and artist_l in channel:
        score += 4
    if artist_l and channel == artist_l:
        score += 8
    if "official" in channel or channel.endswith(" - topic") or channel.endswith(" topic"):
        score += 4
    if "official" in title:
        score += 2
    target = track_l or album_l
    target_tokens = _preview_tokens(target)
    token_hits = sum(1 for token in target_tokens if token in title)
    if target and target in title:
        score += 5
    elif target:
        score -= 12
    if target_tokens:
        score += token_hits * 4
        if token_hits == 0:
            score -= 8
    if artist_l and target and f"{artist_l} - {target}" in title:
        score += 8
    if artist_l and channel == artist_l and target_tokens and token_hits == 0:
        score -= 6
    if channel.endswith(" - topic") or channel.endswith(" topic"):
        score += 6
    if track_l:
        if "full album" in title:
            score -= 4
        if "official" in title or "official video" in title or "official audio" in title:
            score += 4
    elif album_l and "full album" in title:
        score += 3
    if BAD_TITLE_RE.search(title) and not BAD_TITLE_RE.search(query):
        score -= 8
    if re.search(r"\b(?:anime|opening|intro)\b", title) and not re.search(r"\b(?:anime|opening|intro)\b", query):
        score -= 6
    if re.search(r"\blive\b", title) and "live" not in f"{artist_l} {album_l} {track_l}":
        score -= 2 if token_hits else 5
    return score


def _preview_tokens(value: str) -> list[str]:
    stop = {"the", "and", "feat", "ft", "der", "die", "das", "und", "ein", "eine", "auf", "mit", "von", "wir"}
    return [token for token in re.findall(r"[a-z0-9äöüß]+", (value or "").lower()) if len(token) >= 3 and token not in stop]


def _yt_initial_data(html: str) -> dict[str, Any]:
    start = html.find(YT_DATA_MARK)
    if start < 0:
        return {}
    index = start + len(YT_DATA_MARK)
    if index >= len(html) or html[index] != "{":
        return {}
    depth = 0
    in_string = False
    escape = False
    for pos in range(index, len(html)):
        char = html[pos]
        if in_string:
            if escape:
                escape = False
            elif char == "\\":
                escape = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                try:
                    data = json.loads(html[index : pos + 1])
                except json.JSONDecodeError:
                    return {}
                return data if isinstance(data, dict) else {}
    return {}


def _walk_videos(node: Any, found: list[dict[str, str]], seen: set[str]) -> None:
    if isinstance(node, dict):
        video = node.get("videoRenderer")
        if isinstance(video, dict):
            video_id = str(video.get("videoId") or "")
            if VIDEO_ID_RE.match(video_id) and video_id not in seen:
                seen.add(video_id)
                found.append(
                    _preview_item(
                        video_id,
                        _runs_text(video.get("title")),
                        _runs_text(video.get("ownerText") or video.get("longBylineText")),
                    )
                )
        for value in node.values():
            _walk_videos(value, found, seen)
        return
    if isinstance(node, list):
        for value in node:
            _walk_videos(value, found, seen)


def _runs_text(value: Any) -> str:
    if isinstance(value, dict):
        runs = value.get("runs") or []
        text = "".join(str(run.get("text") or "") for run in runs if isinstance(run, dict))
        return text or str(value.get("simpleText") or "")
    return str(value or "")


def _preview_item(video_id: str, title: str, channel: str) -> dict[str, str]:
    return {
        "id": video_id,
        "title": title,
        "channel": channel,
        "embed": f"https://www.youtube-nocookie.com/embed/{video_id}?autoplay=1&rel=0",
        "url": f"https://www.youtube.com/watch?v={video_id}",
    }


def _fetch_search(query: str) -> str:
    url = "https://www.youtube.com/results?" + urlencode({"search_query": query, "hl": "de"})
    request = Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept-Language": "de-CH,de;q=0.9,en;q=0.6",
            "Accept": "text/html,application/xhtml+xml",
        },
    )
    try:
        with urlopen(request, timeout=SEARCH_TIMEOUT) as response:
            return response.read().decode("utf-8", "replace")
    except HTTPError as exc:
        raise PreviewError(f"YouTube antwortet mit {exc.code}") from exc
    except URLError as exc:
        raise PreviewError("YouTube ist gerade nicht erreichbar") from exc


def _cache_get(query: str) -> dict[str, Any] | None:
    key = query.lower()
    with _LOCK:
        row = _CACHE.get(key)
        if not row:
            return None
        if datetime.now(timezone.utc) - row["when"] > CACHE_TTL:
            _CACHE.pop(key, None)
            return None
        return row["payload"]


def _cache_set(query: str, payload: dict[str, Any]) -> None:
    with _LOCK:
        _CACHE[query.lower()] = {"when": datetime.now(timezone.utc), "payload": payload}
        if len(_CACHE) > 200:
            oldest = min(_CACHE, key=lambda item: _CACHE[item]["when"])
            _CACHE.pop(oldest, None)


def youtube_search_url(query: str) -> str:
    return "https://www.youtube.com/results?search_query=" + quote(query)


def _clean_preview_text(value: str) -> str:
    text = FORMAT_PAREN_RE.sub(" ", value or "")
    text = NOISE_RE.sub(" ", text)
    text = re.sub(r"[\(\[]\s*[\)\]]", " ", text)
    text = re.sub(r"\s+", " ", text).strip(" -.")
    text = re.sub(r"\s+(?:in|with)$", "", text, flags=re.I)
    return text.strip(" -.")


def _prefer_embeddable(items: list[dict[str, str]]) -> list[dict[str, str]]:
    head = items[:8]
    if not head:
        return items
    with ThreadPoolExecutor(max_workers=min(8, len(head))) as pool:
        flags = list(pool.map(lambda item: _embeddable(item.get("id") or ""), head))
    playable = [item for item, ok in zip(head, flags) if ok]
    blocked = [item for item, ok in zip(head, flags) if not ok]
    return playable + blocked + items[8:]


def _embeddable(video_id: str) -> bool:
    if not VIDEO_ID_RE.match(video_id or ""):
        return False
    url = "https://www.youtube.com/oembed?" + urlencode(
        {"url": f"https://www.youtube.com/watch?v={video_id}", "format": "json"}
    )
    request = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    try:
        with urlopen(request, timeout=6) as response:
            return 200 <= getattr(response, "status", 200) < 300
    except HTTPError:
        return False
    except (URLError, TimeoutError, OSError):
        return True
