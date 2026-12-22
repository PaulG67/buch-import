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
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from app.config import config_dir

USER_AGENT = "buch-import/1.3"
CACHE_TTL_HIT = timedelta(hours=12)
CACHE_TTL_MISS = timedelta(hours=2)
DATE_RE = re.compile(r"(20\d{2})-(\d{2})-(\d{2})")
MONTH_RE = re.compile(r"(20\d{2})-(\d{2})(?:\D|$)")
YEAR_RE = re.compile(r"(?:^|\D)(20\d{2})(?:\D|$)")
ISSUE_RE = re.compile(r"(?:Nr\.?|No\.?|Ausgabe)\s*0*(\d{1,3})", re.I)
IMAGE_DATE_RE = re.compile(r"(20\d{2})(\d{2})(\d{2})")
NOPIC_RE = re.compile(r"nopic|no[-_]?cover|placeholder", re.I)
PRESSPLUS_COVER_RE = re.compile(r"https://cover\.presseplus\.eu/Larger/[^\"'\s>]+", re.I)
IKIOSK_COVER_RE = re.compile(r'property="og:image"\s+content="(https://content\.ikiosk\.de/[^"]+)"', re.I)
IKIOSK_TITLE_RE = re.compile(r"<h1[^>]*>(.*?)</h1>", re.I | re.S)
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
    r"\b(?:GERMAN|ENGLISH|FRENCH|SPANISH|ITALIAN|DUTCH|EPAPER|NEWSSTAND|CALIBREATED|HYBRID|SUBBED|COMPLETE)\b",
    re.I,
)

_LOCK = threading.Lock()
_MEMORY: dict[str, dict[str, Any]] = {}


def parse_release_title(title: str) -> dict[str, Any]:
    text = (title or "").replace("_", " ").strip()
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
    name = re.sub(r"\s+", " ", name).strip(" -.")
    if year and name.endswith(year):
        name = name[: -len(year)].strip(" -.")
    return {"name": name, "date": issued, "year": year, "month": month, "issue": issue}


def lookup_publication_cover(title: str) -> str:
    parsed = parse_release_title(title)
    name = parsed.get("name") or ""
    if len(name) < 2:
        return ""
    key = _cache_key(parsed)
    cached = _cache_get(key)
    if cached is not None:
        return cached
    cover = (
        _taz_cover(parsed)
        or _shopify_handle_cover(parsed)
        or _shopify_search_cover(parsed)
        or _ikiosk_cover(parsed)
        or _presseplus_cover(parsed)
        or ""
    )
    _cache_set(key, cover)
    return cover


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


def _ikiosk_cover(parsed: dict[str, Any]) -> str:
    name = parsed.get("name") or ""
    for slug in _slug_variants(name):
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


def _cache_key(parsed: dict[str, Any]) -> str:
    issued = parsed.get("date")
    stamp = issued.isoformat() if issued else f"{parsed.get('year') or ''}-{parsed.get('month') or ''}-{parsed.get('issue') or ''}"
    return _normalize(parsed.get("name") or "") + "|" + stamp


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
    raw = _get_bytes(url, accept="text/html")
    return raw.decode("utf-8", errors="replace") if raw else ""


def _url_is_image(url: str) -> bool:
    raw = _get_bytes(url, accept="image/*")
    if not raw:
        return False
    return raw[:3] == b"\xff\xd8\xff" or raw[:8] == b"\x89PNG\r\n\x1a\n" or (raw[:4] == b"RIFF" and raw[8:12] == b"WEBP")


def _get_bytes(url: str, accept: str = "*/*") -> bytes:
    request = Request(url, headers={"User-Agent": USER_AGENT, "Accept": accept})
    try:
        with urlopen(request, timeout=12) as response:
            return response.read()
    except (HTTPError, URLError, TimeoutError, OSError):
        return b""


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
