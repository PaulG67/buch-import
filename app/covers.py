"""Cover-Suche für Magazine, Zeitungen und Comics ohne Indexer-Bild."""

from __future__ import annotations

import json
import re
import threading
import unicodedata
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, unquote, urlencode, urljoin
from urllib.request import Request, urlopen

from app.config import config_dir

USER_AGENT = "buch-import/1.4 (https://github.com/PaulG67/buch-import)"
LOOKUP_TIMEOUT = 6
CACHE_TTL_HIT = timedelta(hours=12)
CACHE_TTL_MISS = timedelta(hours=2)
HOST_DOWN_TTL = timedelta(minutes=15)
DATE_RE = re.compile(r"(20\d{2})-(\d{2})-(\d{2})")
MONTH_RE = re.compile(r"(20\d{2})-(\d{2})(?:\D|$)")
YEAR_RE = re.compile(r"(?:^|\D)(20\d{2})(?:\D|$)")
ISSUE_RE = re.compile(r"(?:Nr\.?|No\.?|Ausgabe)\s*0*(\d{1,3})", re.I)
IMAGE_DATE_RE = re.compile(r"(20\d{2})(\d{2})(\d{2})")
NOPIC_RE = re.compile(r"nopic|no[-_]?cover|placeholder", re.I)
PRESSPLUS_COVER_RE = re.compile(r"https://cover\.presseplus\.eu/Larger/[^\"'\s>]+", re.I)
IKIOSK_COVER_RE = re.compile(r'property="og:image"\s+content="(https://content\.ikiosk\.de/[^"]+)"', re.I)
IKIOSK_TITLE_RE = re.compile(r"<h1[^>]*>(.*?)</h1>", re.I | re.S)
UNITED_COVER_RE = re.compile(r"(?:https://www\.united-kiosk\.de)?(/coverg/[^\"'\s>]+\.jpe?g)", re.I)
LESER_LINK_RE = re.compile(r'href="((?:https://www\.leserservice\.de)?/(?:tageszeitungen|zeitschriften)/[^"]+/)"', re.I)
LESER_COVER_RE = re.compile(r"/medien/objekte/(?:300|222|150)/[^\"'\s>]+\.(?:jpe?g|png|webp)", re.I)
UNITED_TITLE_RE = re.compile(r"<title>(.*?)</title>", re.I | re.S)
COMICGUIDE_HIT_RE = re.compile(r'href="(/(?:series|book)/\d+/[^"]+)"', re.I)
COMICGUIDE_PIC_RE = re.compile(r"/pics/(?:large|medium|small)/(\d+)\.jpg", re.I)
PAREN_RE = re.compile(r"\([^)]*\)")
TRAILING_ISSUE_RE = re.compile(r"(?:\s+\d{1,4})+$")
UMLAUT_SLUG_FIXES = (
    ("gottinger", "goettinger"),
    ("markisch", "maerkisch"),
    ("kolner", "koelner"),
    ("koln", "koeln"),
    ("munchner", "muenchner"),
    ("munchen", "muenchen"),
    ("nurnberg", "nuernberg"),
    ("dusseldorf", "duesseldorf"),
    ("lubeck", "luebeck"),
    ("wurzburg", "wuerzburg"),
)
TAG_RE = re.compile(
    r"\b(?:GERMAN|ENGLISH|FRENCH|SPANISH|ITALIAN|DUTCH|EPAPER|NEWSSTAND|CALIBREATED|HYBRID|SUBBED|COMPLETE|COMICS)\b",
    re.I,
)
UNITED_CATEGORIES = (
    "zeitung",
    "hobby-freizeit",
    "frauen-lifestyle-people",
    "wirtschaft-politik",
    "sport",
)

_LOCK = threading.Lock()
_MEMORY: dict[str, dict[str, Any]] = {}
_HOST_DOWN: dict[str, datetime] = {}


def parse_release_title(title: str) -> dict[str, Any]:
    text = (title or "").replace("_", " ").replace("–", "-").replace("—", "-").replace("−", "-").strip()
    issued = None
    year = ""
    month = ""
    match = DATE_RE.search(text)
    if match:
        issued = _safe_date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
        year = match.group(1)
        month = match.group(2)
    else:
        match = MONTH_RE.search(text)
        if match:
            year = match.group(1)
            month = match.group(2)
        else:
            match = YEAR_RE.search(text)
            if match:
                year = match.group(1)
    issue = ""
    issue_match = ISSUE_RE.search(text)
    if issue_match:
        issue = str(int(issue_match.group(1)))
    name = text.replace(".", " ").replace("-", " ")
    name = re.sub(r"\b20\d{2}\s+\d{2}\s+\d{2}\b", " ", name)
    name = re.sub(r"\b20\d{2}\s+\d{2}\b", " ", name)
    name = ISSUE_RE.sub(" ", name)
    name = re.split(r"\bGERMAN\b|\bENGLISH\b|\bFRENCH\b", name, maxsplit=1, flags=re.I)[0]
    name = TAG_RE.sub(" ", name)
    name = PAREN_RE.sub(" ", name)
    name = re.sub(r"\s+", " ", name).strip(" -.")
    if year and name.endswith(year):
        name = name[: -len(year)].strip(" -.")
    stripped = TRAILING_ISSUE_RE.sub("", name).strip(" -.")
    if stripped:
        name = stripped
    comic = bool(re.search(r"\bcomics?\b", text, re.I))
    return {
        "name": name,
        "date": issued,
        "year": year,
        "month": month,
        "issue": issue,
        "comic": comic,
        "raw": text,
    }


def lookup_publication_cover(title: str, skip_urls: set[str] | None = None) -> str:
    parsed = parse_release_title(title)
    name = parsed.get("name") or ""
    if len(name) < 2:
        return ""
    skip = {item for item in (skip_urls or set()) if item}
    key = _cache_key(parsed)
    cached = _cache_get(key)
    if cached is not None and cached not in skip:
        return cached
    if parsed.get("comic"):
        sources = (
            _comics_org_cover,
            _comicguide_cover,
            _openlibrary_cover,
            _united_kiosk_cover,
            _leserservice_cover,
            _shopify_handle_cover,
            _shopify_search_cover,
        )
    else:
        sources = (
            _taz_cover,
            _shopify_handle_cover,
            _shopify_search_cover,
            _united_kiosk_cover,
            _leserservice_cover,
            _presseplus_cover,
            _ikiosk_cover,
            _openlibrary_cover,
        )
    cover = ""
    for source in sources:
        found = source(parsed) or ""
        if found and found not in skip:
            cover = found
            break
    _cache_set(key, cover)
    return cover


def forget_publication_cover(title: str) -> None:
    parsed = parse_release_title(title)
    key = _cache_key(parsed)
    with _LOCK:
        _MEMORY.pop(key, None)
        data = _read_cache()
        if key in data:
            data.pop(key, None)
            _write_cache(data)


def parse_music_release(title: str) -> dict[str, str]:
    from app.newznab import parse_music_release as parse_title

    return parse_title(title)


def lookup_music_cover(title: str, artist: str = "", album: str = "", skip_urls: set[str] | None = None) -> str:
    parsed = parse_music_release(title)
    artist = (artist or parsed.get("artist") or "").strip()
    album = (album or parsed.get("album") or parsed.get("track") or "").strip()
    if len(artist) < 1 and len(album) < 2 and len(title or "") < 2:
        return ""
    skip = {item for item in (skip_urls or set()) if item}
    key = _music_cache_key(artist, album, title)
    cached = _cache_get(key)
    if cached is not None and cached not in skip:
        return cached
    cover = _musicbrainz_cover(artist, album, title)
    if not cover or cover in skip:
        cover = _itunes_cover(artist, album, title)
    if cover in skip:
        cover = ""
    _cache_set(key, cover)
    return cover


def forget_music_cover(title: str, artist: str = "", album: str = "") -> None:
    parsed = parse_music_release(title)
    key = _music_cache_key(artist or parsed.get("artist") or "", album or parsed.get("album") or "", title)
    with _LOCK:
        _MEMORY.pop(key, None)
        data = _read_cache()
        if key in data:
            data.pop(key, None)
            _write_cache(data)


_SKIP_ALT_MUSIC_RE = re.compile(r"\b(?:cover|tribute|karaoke|mashup|made famous by)\b", re.I)
_MUSIC_QUERY_STOPWORDS = {"von", "by", "vom", "from"}


def lookup_music_album_for_track(query: str = "", artist: str = "", track: str = "") -> dict[str, Any]:
    query = _clean_music_lookup_query(query)
    artist = (artist or "").strip()
    track = (track or "").strip()
    if not track and not query:
        return {}
    found = _musicbrainz_recording(artist, track, query)
    if not found:
        found = _itunes_song(artist, track, query)
    return found


def _clean_music_lookup_query(query: str) -> str:
    tokens = re.findall(r"[A-Za-z0-9äöüÄÖÜß']+", query or "")
    kept = [token for token in tokens if token.lower() not in _MUSIC_QUERY_STOPWORDS]
    return " ".join(kept).strip() or (query or "").strip()


def lookup_music_info(title: str, artist: str = "", album: str = "") -> dict[str, Any]:
    parsed = parse_music_release(title)
    info = {
        "artist": artist or parsed.get("artist") or "",
        "album": album or parsed.get("album") or "",
        "track": parsed.get("track") or "",
        "year": parsed.get("year") or "",
        "genre": "",
        "label": "",
        "description": "",
        "source": "",
    }
    release = _musicbrainz_release(info["artist"], info["album"], title)
    if not release:
        return info
    info["artist"] = info["artist"] or _musicbrainz_artist(release)
    info["album"] = info["album"] or str(release.get("title") or "")
    date = str(release.get("date") or "")
    if date:
        info["year"] = date[:4]
    labels = []
    for item in release.get("label-info") or []:
        name = str(((item or {}).get("label") or {}).get("name") or "")
        if name:
            labels.append(name)
    info["label"] = ", ".join(labels[:3])
    tags = [str(tag.get("name") or "") for tag in (release.get("tags") or []) if tag.get("name")]
    info["genre"] = ", ".join(tags[:4])
    info["source"] = "MusicBrainz"
    return info


def _music_cache_key(artist: str, album: str, title: str) -> str:
    return "v3|music|" + _normalize(artist) + "|" + _normalize(album or title)


def _musicbrainz_cover(artist: str, album: str, title: str) -> str:
    release = _musicbrainz_release(artist, album, title)
    if not release:
        return ""
    release_id = str(release.get("id") or "")
    if release_id:
        cover = f"https://coverartarchive.org/release/{release_id}/front-500"
        if _url_is_image(cover):
            return cover
    group = release.get("release-group") or {}
    group_id = str(group.get("id") or "")
    if group_id:
        cover = f"https://coverartarchive.org/release-group/{group_id}/front-500"
        if _url_is_image(cover):
            return cover
    return ""


def _itunes_cover(artist: str, album: str, title: str) -> str:
    parsed = parse_music_release(title)
    artist = (artist or parsed.get("artist") or "").strip()
    album = (album or parsed.get("album") or parsed.get("track") or "").strip()
    term = " ".join(part for part in [artist, album] if part) or (title or "").strip()
    if not term:
        return ""
    params = urlencode({"term": term, "entity": "album", "limit": "8"})
    data = _get_json("https://itunes.apple.com/search?" + params)
    wanted_artist = _normalize(artist)
    wanted_album = _normalize(album)
    skip_alt = not _SKIP_ALT_MUSIC_RE.search(f"{title} {album}")
    for row in data.get("results") or []:
        if not isinstance(row, dict):
            continue
        found_artist = str(row.get("artistName") or "")
        found_album = str(row.get("collectionName") or "")
        blob = f"{found_artist} {found_album}"
        if skip_alt and _SKIP_ALT_MUSIC_RE.search(blob):
            continue
        if wanted_artist and wanted_artist not in _normalize(found_artist) and _normalize(found_artist) not in wanted_artist:
            continue
        if wanted_album:
            found_norm = _normalize(found_album)
            if wanted_album not in found_norm and found_norm not in wanted_album:
                continue
        artwork = str(row.get("artworkUrl100") or row.get("artworkUrl60") or "")
        cover = _itunes_artwork_url(artwork)
        if cover and _url_is_image(cover):
            return cover
    return ""


def _itunes_artwork_url(url: str) -> str:
    text = (url or "").strip()
    if not text:
        return ""
    return re.sub(r"/\d+x\d+bb\.", "/600x600bb.", text)


_MB_LOCK = threading.Lock()
_MB_LAST = 0.0


def _musicbrainz_release(artist: str, album: str, title: str) -> dict[str, Any]:
    global _MB_LAST
    query_parts = []
    if artist:
        query_parts.append(f'artist:"{artist}"')
    if album:
        query_parts.append(f'release:"{album}"')
    elif title:
        query_parts.append(f'release:"{parse_music_release(title).get("album") or title}"')
    if not query_parts:
        return {}
    params = urlencode({"query": " AND ".join(query_parts), "fmt": "json", "limit": "5"})
    with _MB_LOCK:
        wait = 1.05 - (datetime.now(timezone.utc).timestamp() - _MB_LAST)
        if wait > 0:
            threading.Event().wait(wait)
        data = _get_json("https://musicbrainz.org/ws/2/release/?" + params)
        _MB_LAST = datetime.now(timezone.utc).timestamp()
    releases = data.get("releases") or []
    wanted_artist = _normalize(artist)
    wanted_album = _normalize(album)
    for release in releases:
        found_album = _normalize(str(release.get("title") or ""))
        found_artist = _normalize(_musicbrainz_artist(release))
        if wanted_album and found_album and wanted_album not in found_album and found_album not in wanted_album:
            continue
        if wanted_artist and found_artist and wanted_artist not in found_artist and found_artist not in wanted_artist:
            continue
        return release if isinstance(release, dict) else {}
    return releases[0] if releases and isinstance(releases[0], dict) else {}


def _musicbrainz_recording(artist: str, track: str, query: str) -> dict[str, Any]:
    global _MB_LAST
    parts = []
    if track:
        parts.append(f'recording:"{track}"')
    if artist:
        parts.append(f'artist:"{artist}"')
    if not parts and query:
        parts.append(query)
    if not parts:
        return {}
    params = urlencode({"query": " AND ".join(parts), "fmt": "json", "limit": "25"})
    with _MB_LOCK:
        wait = 1.05 - (datetime.now(timezone.utc).timestamp() - _MB_LAST)
        if wait > 0:
            threading.Event().wait(wait)
        data = _get_json("https://musicbrainz.org/ws/2/recording/?" + params)
        _MB_LAST = datetime.now(timezone.utc).timestamp()
    skip_alt = not _SKIP_ALT_MUSIC_RE.search(f"{query} {track}")
    for recording in data.get("recordings") or []:
        if not isinstance(recording, dict):
            continue
        found_track = str(recording.get("title") or "")
        found_artist = _musicbrainz_artist(recording)
        blob = f"{found_artist} {found_track}"
        if skip_alt and _SKIP_ALT_MUSIC_RE.search(blob):
            continue
        if not _song_matches_query(query, found_artist, found_track, artist, track):
            continue
        albums = _release_titles(recording.get("releases") or [], found_track)
        if albums:
            return {
                "artist": found_artist or artist,
                "track": found_track or track,
                "album": albums[0],
                "albums": albums,
                "source": "MusicBrainz",
            }
    return {}


def _itunes_song(artist: str, track: str, query: str) -> dict[str, Any]:
    term = " ".join(part for part in [artist, track] if part) or query
    if not term:
        return {}
    params = urlencode({"term": term, "entity": "song", "limit": "8"})
    data = _get_json("https://itunes.apple.com/search?" + params)
    skip_alt = not _SKIP_ALT_MUSIC_RE.search(f"{query} {track}")
    albums: list[str] = []
    picked_artist = ""
    picked_track = ""
    for row in data.get("results") or []:
        if not isinstance(row, dict):
            continue
        found_artist = str(row.get("artistName") or "")
        found_track = str(row.get("trackName") or "")
        album = str(row.get("collectionName") or "")
        blob = f"{found_artist} {found_track} {album}"
        if skip_alt and _SKIP_ALT_MUSIC_RE.search(blob):
            continue
        if not _song_matches_query(query, found_artist, found_track, artist, track):
            continue
        if picked_artist and _normalize(found_artist) != _normalize(picked_artist):
            continue
        if picked_track and _normalize(picked_track) not in _normalize(found_track) and _normalize(found_track) not in _normalize(picked_track):
            continue
        if not picked_artist:
            picked_artist = found_artist
        if not picked_track:
            picked_track = found_track
        if album and album not in albums:
            albums.append(album)
    if not albums:
        return {}
    albums = _prefer_album_titles(albums, picked_track)
    return {
        "artist": picked_artist,
        "track": picked_track,
        "album": albums[0],
        "albums": albums,
        "source": "iTunes",
    }


def _release_titles(releases: list[Any], track: str) -> list[str]:
    albums = []
    for release in releases:
        title = str((release or {}).get("title") or "").strip()
        if title and title not in albums:
            albums.append(title)
    return _prefer_album_titles(albums, track)


def _prefer_album_titles(albums: list[str], track: str) -> list[str]:
    track_norm = _normalize(track)

    def rank(title: str) -> tuple[bool, bool, int]:
        norm = _normalize(title)
        named_like_track = bool(track_norm) and (norm == track_norm or track_norm in norm and len(norm) <= len(track_norm) + 18)
        single = bool(re.search(r"\b(?:single|ep)\b", title, re.I))
        return (named_like_track or single, single, -len(title))

    return sorted(albums, key=rank)[:6]


def _music_tokens(value: str) -> list[str]:
    return [
        token
        for token in re.findall(r"[a-z0-9]+", _normalize(value))
        if len(token) > 2 and token not in _MUSIC_QUERY_STOPWORDS
    ]


def _song_matches_query(
    query: str,
    artist: str,
    track: str,
    wanted_artist: str = "",
    wanted_track: str = "",
) -> bool:
    found_artist = _normalize(artist)
    found_track = _normalize(track)
    wanted_artist = _normalize(wanted_artist)
    wanted_track = _normalize(wanted_track)
    if wanted_track and wanted_track not in found_track:
        return False
    if wanted_artist and wanted_artist not in found_artist and found_artist not in wanted_artist:
        primary = _normalize(found_artist.split(",")[0].split("&")[0])
        if wanted_artist not in primary and primary not in wanted_artist:
            return False
    tokens = _music_tokens(" ".join(part for part in [query, wanted_artist, wanted_track] if part))
    if not tokens:
        return True
    blob = f"{found_artist} {found_track}"
    query_tokens = _music_tokens(query)
    artist_tokens = _music_tokens(artist)
    allow_fuzzy = bool(artist_tokens) and any(token in query_tokens for token in artist_tokens)
    if not all(_music_token_matches(token, blob, allow_fuzzy) for token in tokens):
        return False
    unexplained = [token for token in query_tokens if not _music_token_matches(token, found_track, allow_fuzzy)]
    if unexplained and not all(_music_token_matches(token, found_artist, False) for token in unexplained):
        return False
    track_tokens = set(_music_tokens(track))
    query_is_track_only = bool(query_tokens) and set(query_tokens) <= track_tokens and track_tokens <= set(query_tokens)
    if query_tokens and not query_is_track_only and artist_tokens:
        if not any(token in query_tokens for token in artist_tokens):
            return False
    return True


def _music_token_matches(token: str, blob: str, allow_fuzzy: bool) -> bool:
    if token in blob:
        return True
    if not allow_fuzzy or len(token) < 3:
        return False
    return any(_edit_distance_at_most_one(token, other) for other in _music_tokens(blob) if len(other) >= 3)


def _edit_distance_at_most_one(left: str, right: str) -> bool:
    if left == right:
        return True
    if abs(len(left) - len(right)) > 1:
        return False
    if len(left) == len(right):
        return sum(a != b for a, b in zip(left, right)) == 1
    if len(left) > len(right):
        left, right = right, left
    index_left = 0
    index_right = 0
    skipped = False
    while index_left < len(left) and index_right < len(right):
        if left[index_left] == right[index_right]:
            index_left += 1
            index_right += 1
            continue
        if skipped:
            return False
        skipped = True
        index_right += 1
    return True


def _musicbrainz_artist(release: dict[str, Any]) -> str:
    names = []
    for item in release.get("artist-credit") or []:
        name = str((item or {}).get("name") or ((item or {}).get("artist") or {}).get("name") or "")
        if name:
            names.append(name)
    return ", ".join(names)


def lookup_publication_info(title: str, isbn: str = "", author: str = "", booktitle: str = "") -> dict[str, Any]:
    parsed = parse_release_title(title)
    info: dict[str, Any] = {
        "name": parsed.get("name") or "",
        "date": parsed["date"].isoformat() if parsed.get("date") else "",
        "year": parsed.get("year") or "",
        "month": parsed.get("month") or "",
        "issue": parsed.get("issue") or "",
        "comic": bool(parsed.get("comic")),
        "authors": [],
        "publisher": "",
        "publish_date": "",
        "pages": "",
        "subjects": [],
        "description": "",
        "source": "",
    }
    digits = re.sub(r"[^0-9Xx]", "", isbn or "")
    doc: dict[str, Any] = {}
    if len(digits) in {10, 13}:
        edition = _get_json(f"https://openlibrary.org/isbn/{digits}.json")
        if edition:
            info["publisher"] = ", ".join(str(item) for item in (edition.get("publishers") or []) if item)
            info["publish_date"] = str(edition.get("publish_date") or "")
            pages = edition.get("number_of_pages")
            info["pages"] = str(pages) if pages else ""
            info["description"] = _openlibrary_text(edition.get("description"))
            work_key = ""
            for work in edition.get("works") or []:
                work_key = str((work or {}).get("key") or "")
                if work_key:
                    break
            if work_key:
                work = _get_json("https://openlibrary.org" + work_key + ".json")
                if work:
                    info["description"] = info["description"] or _openlibrary_text(work.get("description"))
                    info["subjects"] = [str(item) for item in (work.get("subjects") or [])[:8] if item]
                    authors = []
                    for author in work.get("authors") or []:
                        key = str(((author or {}).get("author") or {}).get("key") or "")
                        if not key:
                            continue
                        person = _get_json("https://openlibrary.org" + key + ".json")
                        name = str(person.get("name") or "")
                        if name:
                            authors.append(name)
                    info["authors"] = authors
            info["source"] = "Open Library"
            return info
        search = _get_json("https://openlibrary.org/search.json?" + urlencode({"isbn": digits, "limit": "1"}))
        docs = search.get("docs") or []
        if docs:
            doc = docs[0]
    if not doc:
        queries: list[dict[str, str]] = []
        clean_title = (booktitle or "").strip()
        clean_author = (author or "").strip()
        if clean_title:
            params = {"title": clean_title, "limit": "5"}
            if clean_author:
                params["author"] = clean_author
            queries.append(params)
        name = str(parsed.get("name") or title or "").strip()
        if len(name) >= 2 and name.lower() != clean_title.lower():
            queries.append({"q": name, "limit": "5"})
        for params in queries:
            search = _get_json("https://openlibrary.org/search.json?" + urlencode(params))
            wanted = clean_title or name
            for candidate in search.get("docs") or []:
                found_title = str(candidate.get("title") or "")
                authors = [str(item).lower() for item in (candidate.get("author_name") or [])]
                if clean_author and authors and clean_author.lower() not in " ".join(authors):
                    continue
                if names_match(wanted, found_title) or names_match(name, found_title):
                    doc = candidate
                    break
            if doc:
                break
    if not doc:
        return info
    info["authors"] = [str(item) for item in (doc.get("author_name") or [])[:6] if item]
    publishers = [str(item) for item in (doc.get("publisher") or []) if item]
    info["publisher"] = publishers[0] if publishers else ""
    info["publish_date"] = str(doc.get("first_publish_year") or "")
    pages = doc.get("number_of_pages_median")
    info["pages"] = str(pages) if pages else ""
    info["subjects"] = [str(item) for item in (doc.get("subject") or [])[:8] if item]
    work_key = str(doc.get("key") or "")
    if work_key.startswith("/works/"):
        work = _get_json("https://openlibrary.org" + work_key + ".json")
        info["description"] = _openlibrary_text(work.get("description"))
        if work.get("subjects") and not info["subjects"]:
            info["subjects"] = [str(item) for item in (work.get("subjects") or [])[:8] if item]
    info["source"] = "Open Library"
    return info


def _openlibrary_text(value: Any) -> str:
    if isinstance(value, dict):
        return str(value.get("value") or "").strip()
    return str(value or "").strip()


def names_match(wanted: str, found: str) -> bool:
    left = _normalize(wanted)
    right = _normalize(found)
    if not left or not right:
        return False
    if left == right:
        return True
    left_tokens = left.split()
    right_tokens = set(right.split())
    if left_tokens and all(token in right_tokens for token in left_tokens) and len(left_tokens) >= 2:
        return True
    return False


def pick_shopify_image(images: list[dict[str, Any]], parsed: dict[str, Any]) -> str:
    usable = []
    for image in images:
        src = str((image or {}).get("src") or "")
        if not src or NOPIC_RE.search(src):
            continue
        usable.append(src)
    if not usable:
        return ""
    wanted = parsed.get("date")
    year = str(parsed.get("year") or "")
    month = str(parsed.get("month") or "")
    scored = []
    for src in usable:
        stamp = _image_date(src)
        score = 0
        if wanted and stamp:
            score = abs((stamp - wanted).days)
        elif year and stamp and str(stamp.year) == year:
            score = 0 if not month or f"{stamp.month:02d}" == month else 15
        elif year and year in src:
            score = 5
        else:
            score = 40
        scored.append((score, src))
    scored.sort(key=lambda item: item[0])
    return scored[0][1]


def _taz_cover(parsed: dict[str, Any]) -> str:
    name = _normalize(parsed.get("name") or "")
    issued = parsed.get("date")
    if not issued:
        return ""
    if name not in {"taz", "taz die tageszeitung", "die tageszeitung"} and not name.startswith("taz die tageszeitung"):
        return ""
    url = f"https://dl.taz.de/titel/{issued.year}/taz_{issued.year}_{issued.month:02d}_{issued.day:02d}.120.jpg"
    return url if _url_is_image(url) else ""


def _shopify_handle_cover(parsed: dict[str, Any]) -> str:
    handle = _slug(parsed.get("name") or "")
    if not handle:
        return ""
    data = _get_json(f"https://www.mein-presseshop.de/products/{handle}.json")
    product = (data or {}).get("product") or {}
    if not names_match(parsed.get("name") or "", product.get("title") or handle.replace("-", " ")):
        return ""
    return pick_shopify_image(product.get("images") or [], parsed)


def _shopify_search_cover(parsed: dict[str, Any]) -> str:
    query = parsed.get("name") or ""
    params = urlencode({"q": query, "resources[type]": "product", "resources[limit]": "8"})
    data = _get_json("https://www.mein-presseshop.de/search/suggest.json?" + params)
    products = (((data or {}).get("resources") or {}).get("results") or {}).get("products") or []
    ranked = []
    for product in products:
        title = str(product.get("title") or "")
        if not names_match(query, title):
            continue
        handle = str(product.get("handle") or "")
        exact = 0 if _normalize(title) == _normalize(query) else 1
        ranked.append((exact, handle, product))
    ranked.sort(key=lambda item: item[0])
    for _exact, handle, product in ranked:
        if handle:
            detailed = _get_json(f"https://www.mein-presseshop.de/products/{handle}.json")
            images = ((detailed or {}).get("product") or {}).get("images") or []
            cover = pick_shopify_image(images, parsed)
            if cover:
                return cover
        featured = product.get("featured_image") or product.get("image") or {}
        src = featured.get("url") if isinstance(featured, dict) else str(featured or "")
        if src and not NOPIC_RE.search(src):
            return src
    return ""


def _united_kiosk_cover(parsed: dict[str, Any]) -> str:
    name = parsed.get("name") or ""
    slugs = _cover_slugs(name)
    if not slugs:
        return ""
    seen = set()
    for slug in slugs:
        for category in UNITED_CATEGORIES:
            url = f"https://www.united-kiosk.de/zeitschriften/{category}/{slug}/"
            if url in seen:
                continue
            seen.add(url)
            html, final = _get_page(url)
            if not html:
                continue
            title_match = UNITED_TITLE_RE.search(html)
            page_title = re.sub(r"\s+", " ", title_match.group(1) if title_match else "")
            lowered = page_title.lower()
            if "united kiosk" not in lowered or ("als abo" not in lowered and "epaper" not in lowered):
                continue
            clean_title = re.sub(r"als Abo.*$", " ", page_title, flags=re.I)
            if not names_match(name, clean_title) and not names_match(slug.replace("-", " "), clean_title):
                continue
            cover = _pick_united_cover(html, parsed, slug)
            if cover:
                return cover
    return ""


def _pick_united_cover(html: str, parsed: dict[str, Any], slug: str) -> str:
    found = []
    for match in UNITED_COVER_RE.finditer(html or ""):
        path = match.group(1)
        url = urljoin("https://www.united-kiosk.de/", path)
        if url not in found:
            found.append(url)
    slug_key = slug.replace("-", "")
    matching = []
    for url in found:
        compact = url.lower().replace("-", "").replace("_", "")
        if slug_key and slug_key in compact:
            matching.append(url)
    usable = matching or []
    if not usable:
        return ""
    hyphenated = [url for url in usable if "/coverg/" in url and "_" not in url.rsplit("/", 1)[-1]]
    pool = hyphenated or usable
    issue = str(parsed.get("issue") or "")
    year = str(parsed.get("year") or "")
    scored = []
    for url in pool:
        years = [int(item) for item in re.findall(r"20\d{2}", url)]
        newest = max(years) if years else 0
        score = 1000 - newest
        if issue and re.search(rf"(?:^|[-_])0*{re.escape(issue)}(?:[-_]|$)", url):
            score -= 50
        if year and year in url:
            score -= 20
        scored.append((score, url))
    scored.sort(key=lambda item: item[0])
    return scored[0][1]


def _leserservice_cover(parsed: dict[str, Any]) -> str:
    name = parsed.get("name") or ""
    slugs = _cover_slugs(name)
    candidates = []
    for slug in slugs:
        candidates.extend(
            [
                f"https://www.leserservice.de/tageszeitungen/{slug}/",
                f"https://www.leserservice.de/tageszeitungen/{slug}-auch-als-epaper/",
                f"https://www.leserservice.de/zeitschriften/{slug}/",
                f"https://www.leserservice.de/zeitschriften/{slug}-im-abo/",
            ]
        )
    search_html = _get_text("https://www.leserservice.de/suche/?q=" + quote(name))
    for match in LESER_LINK_RE.finditer(search_html or ""):
        path = match.group(1)
        label = _path_label(path)
        label = re.sub(r"\b(?:auch als epaper|im abo)\b", " ", label, flags=re.I)
        compact_label = label.replace(" ", "")
        if names_match(name, label) or any(slug.replace("-", "") == compact_label for slug in slugs):
            candidates.append(urljoin("https://www.leserservice.de/", path))
    seen = set()
    for url in candidates:
        if url in seen:
            continue
        seen.add(url)
        html = _get_text(url)
        cover = _pick_leserservice_cover(html)
        if cover:
            return cover
    return ""


def _pick_leserservice_cover(html: str) -> str:
    found = []
    for match in LESER_COVER_RE.finditer(html or ""):
        url = urljoin("https://www.leserservice.de/", match.group(0))
        if url not in found:
            found.append(url)
    if not found:
        return ""
    found.sort(key=lambda item: (0 if "/objekte/300/" in item else 1 if "/objekte/222/" in item else 2, item))
    return found[0]


def _presseplus_cover(parsed: dict[str, Any]) -> str:
    name = parsed.get("name") or ""
    slugs = _presseplus_slugs(name)
    for slug in slugs:
        html = _get_text(f"https://www.presseplus.de/{quote(slug)}")
        match = PRESSPLUS_COVER_RE.search(html or "")
        if match:
            return match.group(0)
    return ""


def _presseplus_slugs(name: str) -> list[str]:
    titled = "-".join(part[:1].upper() + part[1:] for part in _slug(name).split("-") if part)
    if not titled:
        return []
    candidates = [
        f"{titled}-Abo",
        f"{titled}-epaper",
        f"{titled}-E-Paper",
        f"{titled}-Digital-Abo",
    ]
    if _normalize(name) in {"taz", "taz die tageszeitung", "die tageszeitung"}:
        candidates = ["TAZ-Digital-Abo", "taz-Digital-Abo"] + candidates
    seen = set()
    result = []
    for item in candidates:
        if item not in seen:
            seen.add(item)
            result.append(item)
    return result


def _ikiosk_cover(parsed: dict[str, Any]) -> str:
    name = parsed.get("name") or ""
    for slug in _slug_variants(name)[:2]:
        html = _get_text(f"https://www.ikiosk.de/shop/epaper/{slug}.html")
        if not html:
            continue
        title_match = IKIOSK_TITLE_RE.search(html)
        page_title = re.sub(r"<[^>]+>", " ", title_match.group(1) if title_match else "")
        if page_title and not names_match(name, page_title.replace("ePaper", " ")):
            continue
        cover_match = IKIOSK_COVER_RE.search(html)
        if cover_match:
            return cover_match.group(1)
    return ""


def _comics_org_cover(parsed: dict[str, Any]) -> str:
    name = parsed.get("name") or ""
    data = _get_json("https://www.comics.org/api/series/name/" + quote(name) + "/")
    results = data.get("results") or []
    ranked = []
    for row in results:
        series_name = str(row.get("name") or "")
        if not names_match(name, series_name):
            continue
        language = str(row.get("language") or "").lower()
        lang_score = 0 if language in {"de", "deu", "german"} else 1
        exact = 0 if _normalize(series_name) == _normalize(name) else 1
        ranked.append((lang_score, exact, row))
    ranked.sort(key=lambda item: (item[0], item[1]))
    issue_no = str(parsed.get("issue") or "")
    for _lang, _exact, row in ranked[:4]:
        issues = list(row.get("active_issues") or [])
        descriptors = list(row.get("issue_descriptors") or [])
        chosen = ""
        if issue_no:
            for index, descriptor in enumerate(descriptors):
                if str(descriptor).lstrip("0") == issue_no and index < len(issues):
                    chosen = str(issues[index])
                    break
        if not chosen and issues:
            chosen = str(issues[-1])
        if not chosen:
            continue
        issue = _get_json(chosen)
        cover = str(issue.get("cover") or "")
        if cover.startswith("http"):
            return cover
    return ""


def _comicguide_cover(parsed: dict[str, Any]) -> str:
    name = parsed.get("name") or ""
    html = _get_text("https://www.comicguide.de/search?search=" + quote(name))
    if not html:
        return ""
    hits = []
    for match in COMICGUIDE_HIT_RE.finditer(html):
        path = match.group(1)
        label = _path_label(path)
        if names_match(name, label) or names_match(name, path):
            hits.append(path)
    if not hits:
        # Search pages often list "Die Sennpuppe (Fuchs & Hase, 1997)" next to the link.
        for match in re.finditer(r'href="(/(?:series|book)/\d+/[^"]+)"[^>]*>(.*?)</a>', html, re.I | re.S):
            label = re.sub(r"<[^>]+>", " ", match.group(2))
            if names_match(name, label):
                hits.append(match.group(1))
    issue = str(parsed.get("issue") or "")
    for path in hits[:3]:
        page = _get_text(urljoin("https://www.comicguide.de/", path))
        cover = _comicguide_page_cover(page)
        if cover:
            return cover
        books = []
        for book in re.findall(r'href="(/book/\d+/[^"]+)"', page or ""):
            if book not in books:
                books.append(book)
        if issue:
            books.sort(key=lambda item: 0 if re.search(rf"(?:^|-)0*{re.escape(issue)}$", _path_label(item).replace(" ", "-")) else 1)
        for book in books[:3]:
            cover = _comicguide_page_cover(_get_text(urljoin("https://www.comicguide.de/", book)))
            if cover:
                return cover
    return ""


def _comicguide_page_cover(page: str) -> str:
    pics = COMICGUIDE_PIC_RE.findall(page or "")
    if pics:
        return f"https://www.comicguide.de/pics/large/{pics[0]}.jpg"
    return ""


def _openlibrary_cover(parsed: dict[str, Any]) -> str:
    name = parsed.get("name") or ""
    params = urlencode({"q": name, "limit": "5"})
    data = _get_json("https://openlibrary.org/search.json?" + params)
    for doc in data.get("docs") or []:
        title = str(doc.get("title") or "")
        if not names_match(name, title):
            continue
        cover_id = doc.get("cover_i")
        if cover_id:
            return f"https://covers.openlibrary.org/b/id/{cover_id}-L.jpg"
        isbn = ""
        for item in doc.get("isbn") or []:
            digits = re.sub(r"[^0-9Xx]", "", str(item))
            if len(digits) in {10, 13}:
                isbn = digits
                break
        if isbn:
            return f"https://covers.openlibrary.org/b/isbn/{isbn}-L.jpg?default=false"
    return ""


def _cache_key(parsed: dict[str, Any]) -> str:
    issued = parsed.get("date")
    stamp = issued.isoformat() if issued else f"{parsed.get('year') or ''}-{parsed.get('month') or ''}-{parsed.get('issue') or ''}"
    kind = "comic" if parsed.get("comic") else "pub"
    return "v2|" + kind + "|" + _normalize(parsed.get("name") or "") + "|" + stamp


def _cache_get(key: str) -> str | None:
    now = datetime.now(timezone.utc)
    with _LOCK:
        row = _MEMORY.get(key) or _read_cache().get(key)
        if not row:
            return None
        try:
            stored = datetime.fromisoformat(row.get("when") or "")
        except ValueError:
            return None
        if stored.tzinfo is None:
            stored = stored.replace(tzinfo=timezone.utc)
        ttl = CACHE_TTL_HIT if row.get("url") else CACHE_TTL_MISS
        if now - stored > ttl:
            return None
        _MEMORY[key] = row
        return str(row.get("url") or "")


def _cache_set(key: str, url: str) -> None:
    row = {"url": url, "when": datetime.now(timezone.utc).isoformat()}
    with _LOCK:
        _MEMORY[key] = row
        data = _read_cache()
        data[key] = row
        if len(data) > 400:
            oldest = sorted(data.items(), key=lambda item: item[1].get("when") or "")[:80]
            for old_key, _old in oldest:
                data.pop(old_key, None)
        _write_cache(data)


def _cache_path() -> Path:
    return config_dir() / "cover-lookup.json"


def _read_cache() -> dict[str, Any]:
    path = _cache_path()
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_cache(data: dict[str, Any]) -> None:
    path = _cache_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def _get_json(url: str) -> dict[str, Any]:
    raw = _get_bytes(url, accept="application/json")
    if not raw:
        return {}
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _get_text(url: str) -> str:
    html, _final = _get_page(url)
    return html


def _get_page(url: str) -> tuple[str, str]:
    raw, final = _get_bytes_with_url(url, accept="text/html")
    return (raw.decode("utf-8", errors="replace") if raw else "", final)


def _url_is_image(url: str) -> bool:
    raw = _get_bytes(url, accept="image/*")
    if not raw:
        return False
    return raw[:3] == b"\xff\xd8\xff" or raw[:8] == b"\x89PNG\r\n\x1a\n" or (raw[:4] == b"RIFF" and raw[8:12] == b"WEBP")


def _get_bytes(url: str, accept: str = "*/*") -> bytes:
    raw, _final = _get_bytes_with_url(url, accept=accept)
    return raw


def _get_bytes_with_url(url: str, accept: str = "*/*") -> tuple[bytes, str]:
    host = ""
    if "://" in url:
        host = url.split("/")[2].lower()
    if host and _host_is_down(host):
        return b"", url
    request = Request(url, headers={"User-Agent": USER_AGENT, "Accept": accept})
    try:
        with urlopen(request, timeout=LOOKUP_TIMEOUT) as response:
            return response.read(), response.geturl()
    except HTTPError:
        return b"", url
    except (URLError, TimeoutError, OSError):
        if host:
            _mark_host_down(host)
        return b"", url


def _host_is_down(host: str) -> bool:
    now = datetime.now(timezone.utc)
    with _LOCK:
        until = _HOST_DOWN.get(host)
        if not until:
            return False
        if now >= until:
            _HOST_DOWN.pop(host, None)
            return False
        return True


def _mark_host_down(host: str) -> None:
    with _LOCK:
        _HOST_DOWN[host] = datetime.now(timezone.utc) + HOST_DOWN_TTL


def _normalize(value: str) -> str:
    text = unicodedata.normalize("NFKD", value or "")
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.replace("ß", "ss").replace("ä", "ae").replace("ö", "oe").replace("ü", "ue")
    text = text.lower()
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _slug(value: str) -> str:
    return _normalize(value).replace(" ", "-")


def _german_slug(value: str) -> str:
    text = (value or "").lower().replace("ß", "ss").replace("ä", "ae").replace("ö", "oe").replace("ü", "ue")
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = re.sub(r"[^a-z0-9]+", "-", text)
    return text.strip("-")


def _path_label(path: str) -> str:
    text = path or ""
    for _ in range(3):
        decoded = unquote(text)
        if decoded == text:
            break
        text = decoded
    return text.rstrip("/").rsplit("/", 1)[-1].replace("-", " ")


def _cover_slugs(name: str) -> list[str]:
    slugs = []
    for slug in _slug_variants(name):
        if slug and slug not in slugs:
            slugs.append(slug)
        compact = slug.replace("-", "")
        if compact and compact not in slugs:
            slugs.append(compact)
    return slugs


def _slug_variants(name: str) -> list[str]:
    variants = []
    for slug in (_german_slug(name), _slug(name)):
        if slug and slug not in variants:
            variants.append(slug)
        fixed = slug
        for src, dest in UMLAUT_SLUG_FIXES:
            fixed = fixed.replace(src, dest)
        if fixed and fixed not in variants:
            variants.append(fixed)
    return variants


def _safe_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _image_date(src: str) -> date | None:
    match = IMAGE_DATE_RE.search(src or "")
    if not match:
        return None
    return _safe_date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
