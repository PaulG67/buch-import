"""Offizielle Titelvorschau für Musik, ohne Audio-Download."""

from __future__ import annotations

import json
import re
import threading
import unicodedata
from datetime import datetime, timedelta, timezone
from typing import Any
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlparse
from urllib.request import Request, urlopen

from app.newznab import parse_music_release

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
ITUNES_USER_AGENT = "buch-import/1.4 (https://github.com/PaulG67/buch-import)"
SEARCH_TIMEOUT = 12
ITUNES_TIMEOUT = 8
CACHE_TTL = timedelta(minutes=30)
ITUNES_COUNTRIES = ("CH", "DE", "US")
VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
YT_DATA_MARK = "var ytInitialData = "
BAD_TITLE_RE = re.compile(
    r"\b(?:karaoke|nightcore|reaction|reactions|reacts|reaktion|reaktionen|8d audio|slowed|reverb|sped up|cover|remix|remixed|tribute|unofficial|fanvideo|fan video|piano cover|guitar cover|instrumental|made famous by)\b",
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
PREVIEW_HOSTS = (
    "itunes.apple.com",
    "audio-ssl.itunes.apple.com",
    "audio.itunes.apple.com",
)
APPLE_PAGE_HOSTS = ("music.apple.com", "itunes.apple.com", "geo.music.apple.com")
APPLE_EMBED_HOSTS = ("embed.music.apple.com",)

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


def resolve_preview_target(
    title: str = "",
    artist: str = "",
    album: str = "",
    track: str = "",
) -> tuple[str, str, str, bool]:
    parsed = parse_music_release(title)
    artist = _clean_preview_text(artist or parsed.get("artist") or "")
    album = _clean_preview_text(album or parsed.get("album") or "")
    explicit = _clean_preview_text(track or parsed.get("track") or "")
    if explicit:
        return artist, album, explicit, False
    inferred = album or _clean_preview_text(title)
    return artist, album, inferred, True


def find_music_preview(
    title: str = "",
    artist: str = "",
    album: str = "",
    track: str = "",
) -> dict[str, Any]:
    parsed = parse_music_release(title)
    highlight = _clean_preview_text(track or parsed.get("track") or "")
    artist, album, track, inferred = resolve_preview_target(title, artist, album, track)
    if not track:
        raise PreviewError("Für die Vorschau fehlt ein Musiktitel")
    query = preview_query(title, artist, album, "" if inferred else track)
    if not query:
        query = preview_query(title, artist, album, track)
    if not query:
        raise PreviewError("Für die Vorschau fehlt ein Musiktitel")
    cache_key = f"{query}|{album}|{highlight}|{int(inferred)}".lower()
    cached = _cache_get(cache_key)
    if cached:
        return cached
    if album:
        apple_album = _find_apple_album(artist=artist, album=album, highlight=highlight, query=query)
        if apple_album:
            _cache_set(cache_key, apple_album)
            return apple_album
    apple = _find_apple_preview(artist=artist, album=album, track=track, query=query, strict_track=not inferred)
    if apple:
        apple["kind"] = "song"
        _cache_set(cache_key, apple)
        return apple
    youtube = _find_youtube_preview(title=title, artist=artist, album=album, track=track, query=query)
    if youtube:
        youtube["fallback"] = True
        youtube["fallback_note"] = "Keine Apple-Music-Vorschau gefunden. Es folgt eine YouTube-Vorschau."
        _cache_set(cache_key, youtube)
        return youtube
    raise PreviewError("Keine Vorschau für dieses Lied gefunden")


def pick_apple_album(
    results: list[Any],
    artist: str = "",
    album: str = "",
    query: str = "",
) -> dict[str, Any] | None:
    scored: list[tuple[int, int, dict[str, Any]]] = []
    for index, row in enumerate(results):
        if not isinstance(row, dict):
            continue
        if str(row.get("wrapperType") or "") not in {"", "collection"}:
            continue
        found_artist = str(row.get("artistName") or "").strip()
        found_album = str(row.get("collectionName") or row.get("collectionCensoredName") or "").strip()
        collection_id = str(row.get("collectionId") or "").strip()
        if not collection_id.isdigit() or not found_album:
            continue
        blob = f"{found_artist} {found_album}"
        wanted = f"{artist} {album} {query}"
        if BAD_TITLE_RE.search(blob) and not BAD_TITLE_RE.search(wanted):
            continue
        if artist and not _artist_matches(artist, found_artist):
            continue
        if album and not _album_matches(album, found_album):
            continue
        scored.append((_apple_album_score(row, artist, album), -index, row))
    if not scored:
        return None
    scored.sort(reverse=True)
    return scored[0][2]


def album_tracks_from_lookup(
    results: list[Any],
    highlight: str = "",
    country: str = "ch",
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    collection: dict[str, Any] = {}
    tracks: list[dict[str, Any]] = []
    for row in results:
        if not isinstance(row, dict):
            continue
        if str(row.get("wrapperType") or "") == "collection":
            collection = row
            continue
        if str(row.get("kind") or "") not in {"", "song"}:
            continue
        item = _album_track_item(row, country=country)
        if item:
            tracks.append(item)
    tracks.sort(key=lambda item: (int(item.get("disc") or 1), int(item.get("number") or 0), item.get("title") or ""))
    if highlight:
        for index, item in enumerate(tracks):
            if _track_matches(highlight, item.get("title") or ""):
                item["highlight"] = True
                break
    return collection, tracks


def pick_apple_preview(
    results: list[Any],
    artist: str = "",
    album: str = "",
    track: str = "",
    query: str = "",
    strict_track: bool = True,
) -> dict[str, Any] | None:
    scored: list[tuple[int, int, dict[str, Any]]] = []
    for index, row in enumerate(results):
        if not isinstance(row, dict):
            continue
        item = _apple_item(
            row,
            artist=artist,
            album=album,
            track=track,
            query=query,
            strict_track=strict_track,
        )
        if not item:
            continue
        scored.append((_apple_score(row, artist, album, track, query), -index, item))
    if not scored:
        return None
    scored.sort(reverse=True)
    return scored[0][2]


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


def _find_apple_album(artist: str, album: str, highlight: str, query: str) -> dict[str, Any] | None:
    search_term = " ".join(part for part in [artist, album] if part) or query
    for country in ITUNES_COUNTRIES:
        try:
            results = _itunes_album_search(search_term, country)
        except PreviewError:
            continue
        picked = pick_apple_album(results, artist=artist, album=album, query=query)
        if not picked:
            continue
        collection_id = str(picked.get("collectionId") or "")
        try:
            lookup = _itunes_lookup(collection_id, country)
        except PreviewError:
            continue
        collection, tracks = album_tracks_from_lookup(lookup, highlight=highlight, country=country.lower())
        if len(tracks) < 2:
            continue
        source = collection or picked
        found_album = str(source.get("collectionName") or picked.get("collectionName") or album)
        found_artist = str(source.get("artistName") or picked.get("artistName") or artist)
        selected = next((index for index, item in enumerate(tracks) if item.get("highlight")), 0)
        current = tracks[selected]
        country_code = _apple_country(str(source.get("country") or country))
        page_url = _safe_apple_page(str(source.get("collectionViewUrl") or picked.get("collectionViewUrl") or ""))
        artwork = _apple_artwork(str(source.get("artworkUrl100") or picked.get("artworkUrl100") or ""))
        embed = ""
        if collection_id.isdigit():
            embed = f"https://embed.music.apple.com/{country_code}/album/{collection_id}"
            if current.get("id"):
                embed += f"?i={current['id']}"
            if not _safe_apple_embed(embed):
                embed = ""
        return {
            "source": "apple",
            "kind": "album",
            "query": query,
            "id": collection_id,
            "title": found_album,
            "artist": found_artist,
            "album": found_album,
            "artwork": artwork,
            "url": page_url,
            "embed": embed,
            "preview_url": current.get("preview_url") or "",
            "selected": selected,
            "tracks": tracks,
            "country": country_code,
            "items": [],
        }
    return None


def _find_apple_preview(
    artist: str,
    album: str,
    track: str,
    query: str,
    strict_track: bool = True,
) -> dict[str, Any] | None:
    last_error = ""
    for country in ITUNES_COUNTRIES:
        try:
            results = _itunes_search(query, country)
        except PreviewError as exc:
            last_error = str(exc)
            continue
        picked = pick_apple_preview(
            results,
            artist=artist,
            album=album,
            track=track,
            query=query,
            strict_track=strict_track,
        )
        if picked:
            picked["query"] = query
            picked["country"] = country.lower()
            return picked
    if last_error and last_error.startswith("Apple"):
        return None
    return None


def _find_youtube_preview(
    title: str,
    artist: str,
    album: str,
    track: str,
    query: str,
) -> dict[str, Any] | None:
    try:
        html = _fetch_search(query)
    except PreviewError:
        return None
    items = rank_preview_items(parse_search_results(html), artist=artist, album=album, track=track, title=title)
    items = _prefer_embeddable(items)
    if not items:
        return None
    return {
        "source": "youtube",
        "query": query,
        "search_url": "https://www.youtube.com/results?" + urlencode({"search_query": query}),
        "items": items[:8],
    }


def _itunes_search(query: str, country: str) -> list[Any]:
    params = urlencode(
        {
            "term": query,
            "entity": "song",
            "media": "music",
            "limit": "25",
            "country": country,
        }
    )
    return _itunes_results("https://itunes.apple.com/search?" + params)


def _itunes_album_search(query: str, country: str) -> list[Any]:
    params = urlencode(
        {
            "term": query,
            "entity": "album",
            "media": "music",
            "limit": "15",
            "country": country,
        }
    )
    return _itunes_results("https://itunes.apple.com/search?" + params)


def _itunes_lookup(collection_id: str, country: str) -> list[Any]:
    params = urlencode({"id": collection_id, "entity": "song", "country": country})
    return _itunes_results("https://itunes.apple.com/lookup?" + params)


def _itunes_results(url: str) -> list[Any]:
    request = Request(
        url,
        headers={
            "User-Agent": ITUNES_USER_AGENT,
            "Accept": "application/json",
            "Accept-Language": "de-CH,de;q=0.9,en;q=0.6",
        },
    )
    try:
        with urlopen(request, timeout=ITUNES_TIMEOUT) as response:
            payload = json.loads(response.read().decode("utf-8", "replace") or "{}")
    except HTTPError as exc:
        raise PreviewError(f"Apple Music antwortet mit {exc.code}") from exc
    except (URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        raise PreviewError("Apple Music ist gerade nicht erreichbar") from exc
    results = payload.get("results") if isinstance(payload, dict) else None
    return results if isinstance(results, list) else []


def _apple_item(
    row: dict[str, Any],
    artist: str,
    album: str,
    track: str,
    query: str,
    strict_track: bool = True,
) -> dict[str, Any] | None:
    if str(row.get("kind") or "") not in {"", "song"}:
        return None
    found_artist = str(row.get("artistName") or "").strip()
    found_track = str(row.get("trackName") or row.get("trackCensoredName") or "").strip()
    found_album = str(row.get("collectionName") or row.get("collectionCensoredName") or "").strip()
    preview_url = _safe_preview_url(str(row.get("previewUrl") or ""))
    if not preview_url or not found_track:
        return None
    blob = f"{found_artist} {found_track} {found_album}"
    wanted = f"{artist} {track} {album} {query}"
    if BAD_TITLE_RE.search(blob) and not BAD_TITLE_RE.search(wanted):
        return None
    if strict_track:
        if track and not _track_matches(track, found_track):
            return None
    elif album and not _album_matches(album, found_album, found_track):
        if not track or (not _track_matches(track, found_track) and not _title_overlaps(track, found_track)):
            return None
    if artist and not _artist_matches(artist, found_artist):
        return None
    collection_id = str(row.get("collectionId") or "").strip()
    track_id = str(row.get("trackId") or "").strip()
    country = str(row.get("country") or "CH").strip().lower()
    if country == "che":
        country = "ch"
    elif country == "usa":
        country = "us"
    elif country == "deu":
        country = "de"
    elif len(country) != 2:
        country = "ch"
    page_url = _safe_apple_page(str(row.get("trackViewUrl") or row.get("collectionViewUrl") or ""))
    embed = ""
    if collection_id.isdigit() and track_id.isdigit():
        embed = f"https://embed.music.apple.com/{country}/album/{collection_id}?i={track_id}"
        if not _safe_apple_embed(embed):
            embed = ""
    artwork = _apple_artwork(str(row.get("artworkUrl100") or row.get("artworkUrl60") or ""))
    return {
        "source": "apple",
        "kind": "song",
        "id": track_id,
        "title": found_track,
        "artist": found_artist,
        "album": found_album,
        "channel": found_artist,
        "preview_url": preview_url,
        "artwork": artwork,
        "embed": embed,
        "url": page_url,
        "items": [],
    }


def _album_track_item(row: dict[str, Any], country: str = "ch") -> dict[str, Any] | None:
    found_track = str(row.get("trackName") or row.get("trackCensoredName") or "").strip()
    if not found_track:
        return None
    collection_id = str(row.get("collectionId") or "").strip()
    track_id = str(row.get("trackId") or "").strip()
    country_code = _apple_country(str(row.get("country") or country))
    preview_url = _safe_preview_url(str(row.get("previewUrl") or ""))
    page_url = _safe_apple_page(str(row.get("trackViewUrl") or row.get("collectionViewUrl") or ""))
    embed = ""
    if collection_id.isdigit() and track_id.isdigit():
        embed = f"https://embed.music.apple.com/{country_code}/album/{collection_id}?i={track_id}"
        if not _safe_apple_embed(embed):
            embed = ""
    millis = row.get("trackTimeMillis") or 0
    try:
        duration = int(millis) // 1000
    except (TypeError, ValueError):
        duration = 0
    return {
        "id": track_id,
        "number": int(row.get("trackNumber") or 0),
        "disc": int(row.get("discNumber") or 1),
        "title": found_track,
        "artist": str(row.get("artistName") or "").strip(),
        "preview_url": preview_url,
        "embed": embed,
        "url": page_url,
        "duration": duration,
        "highlight": False,
    }


def _apple_album_score(row: dict[str, Any], artist: str, album: str) -> int:
    found_artist = str(row.get("artistName") or "")
    found_album = str(row.get("collectionName") or "")
    score = 0
    wanted_artist = _normalize_preview(artist)
    got_artist = _normalize_preview(found_artist)
    wanted_album = _normalize_preview(album)
    got_album = _normalize_preview(found_album)
    if wanted_artist and got_artist == wanted_artist:
        score += 16
    elif wanted_artist and wanted_artist in got_artist:
        score += 8
    if wanted_album and got_album == wanted_album:
        score += 20
    elif wanted_album and got_album and (wanted_album in got_album or got_album in wanted_album):
        score += 10
    try:
        track_count = int(row.get("trackCount") or 0)
    except (TypeError, ValueError):
        track_count = 0
    if track_count > 1:
        score += 6
    if str(row.get("collectionExplicitness") or "") == "cleaned":
        score -= 1
    return score


def _apple_country(value: str) -> str:
    country = (value or "").strip().lower()
    if country in {"che", "ch"}:
        return "ch"
    if country in {"usa", "us"}:
        return "us"
    if country in {"deu", "de"}:
        return "de"
    if len(country) == 2:
        return country
    return "ch"


def _apple_score(row: dict[str, Any], artist: str, album: str, track: str, query: str) -> int:
    found_artist = str(row.get("artistName") or "")
    found_track = str(row.get("trackName") or "")
    found_album = str(row.get("collectionName") or "")
    score = 0
    wanted_track = _normalize_preview(track)
    got_track = _normalize_preview(found_track)
    wanted_artist = _normalize_preview(artist)
    got_artist = _normalize_preview(found_artist)
    wanted_album = _normalize_preview(album)
    got_album = _normalize_preview(found_album)
    if wanted_track and got_track == wanted_track:
        score += 20
    elif wanted_track and got_track.startswith(wanted_track):
        score += 12
    if wanted_artist and got_artist == wanted_artist:
        score += 16
    elif wanted_artist and wanted_artist in got_artist:
        score += 8
    if wanted_album and got_album:
        if wanted_album == got_album:
            score += 10
        elif wanted_album in got_album or got_album in wanted_album:
            score += 5
    if re.search(r"\blive\b", found_track, re.I) and "live" not in f"{track} {album} {query}".lower():
        score -= 6
    if str(row.get("collectionExplicitness") or "") == "cleaned":
        score -= 1
    return score


def _album_matches(wanted: str, found_album: str, found_track: str = "") -> bool:
    wanted_n = _normalize_preview(wanted)
    album_n = _normalize_preview(found_album)
    track_n = _normalize_preview(found_track)
    if not wanted_n:
        return False
    if album_n and (wanted_n == album_n or wanted_n in album_n or album_n in wanted_n):
        return True
    if track_n and (wanted_n == track_n or wanted_n in track_n or track_n in wanted_n):
        return True
    return _title_overlaps(wanted, found_album) or _title_overlaps(wanted, found_track)


def _title_overlaps(wanted: str, found: str) -> bool:
    wanted_tokens = [token for token in _normalize_preview(wanted).split() if len(token) >= 3]
    found_tokens = set(_normalize_preview(found).split())
    if not wanted_tokens or not found_tokens:
        return False
    hits = sum(1 for token in wanted_tokens if token in found_tokens)
    return hits >= max(1, min(2, len(wanted_tokens)))


def _track_matches(wanted: str, found: str) -> bool:
    wanted_n = _normalize_preview(wanted)
    found_n = _normalize_preview(found)
    if not wanted_n or not found_n:
        return False
    if wanted_n == found_n:
        return True
    if found_n.startswith(wanted_n + " "):
        extra = found_n[len(wanted_n) :].strip()
        if extra.startswith("feat") or extra.startswith("ft") or extra.startswith("with"):
            return True
        return False
    wanted_tokens = [token for token in wanted_n.split() if len(token) >= 2]
    found_tokens = set(found_n.split())
    return bool(wanted_tokens) and all(token in found_tokens for token in wanted_tokens) and len(found_n) <= len(wanted_n) + 18


def _artist_matches(wanted: str, found: str) -> bool:
    wanted_n = _normalize_preview(wanted)
    found_n = _normalize_preview(found)
    if not wanted_n or not found_n:
        return False
    if wanted_n == found_n or wanted_n in found_n or found_n in wanted_n:
        return True
    primary = _normalize_preview(re.split(r"\s+(?:feat|ft|with|&|,)\s+", found, maxsplit=1, flags=re.I)[0])
    return bool(primary) and (wanted_n == primary or wanted_n in primary or primary in wanted_n)


def _safe_preview_url(url: str) -> str:
    parsed = urlparse((url or "").strip())
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or not host:
        return ""
    if host in PREVIEW_HOSTS or host.endswith(".itunes.apple.com"):
        return parsed.geturl()
    return ""


def _safe_apple_page(url: str) -> str:
    parsed = urlparse((url or "").strip())
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or host not in APPLE_PAGE_HOSTS:
        return ""
    return parsed.geturl()


def _safe_apple_embed(url: str) -> str:
    parsed = urlparse((url or "").strip())
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or host not in APPLE_EMBED_HOSTS:
        return ""
    return parsed.geturl()


def _apple_artwork(url: str) -> str:
    text = (url or "").strip()
    if not text.startswith("https://"):
        return ""
    host = (urlparse(text).hostname or "").lower()
    if not (host.endswith(".mzstatic.com") or host.endswith(".apple.com")):
        return ""
    return re.sub(r"/\d+x\d+bb\.", "/300x300bb.", text)


def _normalize_preview(value: str) -> str:
    text = unicodedata.normalize("NFKD", value or "")
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.replace("ß", "ss").replace("ä", "ae").replace("ö", "oe").replace("ü", "ue")
    text = text.lower()
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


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
