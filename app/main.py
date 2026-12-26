"""Weboberfläche für Buch-Import."""

from __future__ import annotations

import io
import logging
import os
import threading
from datetime import datetime, timedelta, timezone

from pathlib import Path

from flask import Flask, Response, jsonify, redirect, render_template, request, send_file, session, url_for

from app.auth import current_user, login_user, logout_user, require_login, secret_key, session_payload
from app.config import (
    SECRET_KEYS,
    config_dir,
    load_settings,
    public_settings,
    save_settings,
)
from app.history import add_history, already_known, load_history, mark_known
from app.oidc import (
    OidcError,
    authorization_url,
    decode_id_token,
    discover,
    exchange_code,
    fetch_jwks,
    fetch_userinfo,
    new_pkce,
)
from app.users import (
    authenticate,
    bind_oidc,
    change_own_password,
    create_user,
    delete_user,
    find_for_oidc,
    load_users,
    public_user,
    reset_password,
    update_user,
    users_exist,
)
from app.covers import (
    forget_music_cover,
    forget_publication_cover,
    lookup_music_album_for_track,
    lookup_music_cover,
    lookup_music_info,
    lookup_publication_cover,
    lookup_publication_info,
)
from app.preview import PreviewError, find_music_preview
from app.newznab import (
    IndexerError,
    allowed_cover_url,
    download_nzb,
    fetch_caps,
    fetch_cover,
    fetch_item_details,
    isbn_cover_url,
    music_item_matches_artist,
    music_results_match,
    prefer_song_releases,
    nzb_filename,
    resolve_cover_url,
    search_books,
    search_music,
)
from app.navidrome import (
    NavidromeError,
    add_song_to_playlist,
    get_playlists,
    ping as navidrome_ping,
)
from app.sabnzbd import SabnzbdError, add_nzbs, categories as sab_categories, ping as sab_ping, zip_nzbs
from app.version import APP_VERSION

logger = logging.getLogger("buch-import")
_CAPS_CACHE: dict[str, dict] = {}
_TITLE_COVER_SLOTS = threading.BoundedSemaphore(2)


def create_app() -> Flask:
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s %(message)s",
    )
    try:
        config_dir().mkdir(parents=True, exist_ok=True)
    except OSError:
        logger.warning("Konfigurationsordner nicht angelegt: %s", config_dir())

    app = Flask(__name__)
    app.secret_key = secret_key()
    app.permanent_session_lifetime = timedelta(days=14)
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

    @app.before_request
    def _guard():
        return require_login()

    @app.get("/favicon.ico")
    def favicon():
        path = Path(app.static_folder or "") / "favicon.ico"
        return send_file(path, mimetype="image/vnd.microsoft.icon", max_age=86400)

    @app.get("/health")
    def health():
        settings = load_settings()
        return {
            "ok": True,
            "version": APP_VERSION,
            "indexer": bool(settings.get("indexer_url") and settings.get("indexer_api_key")),
            "sabnzbd": bool(settings.get("sabnzbd_url") and settings.get("sabnzbd_api_key")),
            "navidrome": bool(
                settings.get("navidrome_url") and settings.get("navidrome_user") and settings.get("navidrome_password")
            ),
        }

    @app.get("/")
    def index():
        return render_template("index.html", version=APP_VERSION)

    @app.route("/setup", methods=["GET", "POST"])
    def setup():
        if users_exist():
            return redirect(url_for("login"))
        error = ""
        if request.method == "POST":
            try:
                user = create_user(
                    username=request.form.get("username") or "",
                    password=request.form.get("password") or "",
                    display_name=request.form.get("display_name") or "",
                    allow_password=True,
                    is_admin=True,
                )
                login_user(user)
                return redirect(url_for("index"))
            except ValueError as exc:
                error = str(exc)
        return render_template("setup.html", version=APP_VERSION, error=error)

    setup_post = setup

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if not users_exist():
            return redirect(url_for("setup"))
        if current_user():
            return redirect(url_for("index"))
        settings = load_settings()
        error = ""
        next_url = _safe_next(request.values.get("next"))
        if request.method == "POST":
            try:
                user = authenticate(request.form.get("username") or "", request.form.get("password") or "")
                login_user(user)
                return redirect(next_url)
            except ValueError as exc:
                error = str(exc)
        return render_template(
            "login.html",
            version=APP_VERSION,
            error=error,
            next_url=next_url,
            oidc_enabled=bool(settings.get("oidc_enabled")),
        )

    login_post = login

    @app.post("/logout")
    def logout():
        logout_user()
        return redirect(url_for("login"))

    @app.get("/oidc/start")
    def oidc_start():
        settings = load_settings()
        if not settings.get("oidc_enabled"):
            return redirect(url_for("login"))
        try:
            meta = discover(settings.get("oidc_issuer") or "")
        except OidcError as exc:
            return render_template(
                "login.html",
                version=APP_VERSION,
                error=str(exc),
                next_url="/",
                oidc_enabled=True,
            )
        pkce = new_pkce()
        session["oidc"] = {
            "state": pkce["state"],
            "nonce": pkce["nonce"],
            "verifier": pkce["verifier"],
            "redirect_uri": _redirect_uri(settings),
        }
        return redirect(
            authorization_url(
                meta,
                client_id=settings.get("oidc_client_id") or "",
                redirect_uri=session["oidc"]["redirect_uri"],
                pkce=pkce,
            )
        )

    @app.get("/oidc/callback")
    def oidc_callback():
        settings = load_settings()
        stored = session.get("oidc") or {}
        error = request.args.get("error")
        if error:
            return _login_error("Pocket ID hat die Anmeldung abgebrochen.")
        if not stored or request.args.get("state") != stored.get("state"):
            return _login_error("Die Anmeldung passt nicht zu diesem Browser.")
        try:
            meta = discover(settings.get("oidc_issuer") or "")
            tokens = exchange_code(
                meta,
                code=request.args.get("code") or "",
                redirect_uri=stored.get("redirect_uri") or _redirect_uri(settings),
                client_id=settings.get("oidc_client_id") or "",
                client_secret=settings.get("oidc_client_secret") or "",
                verifier=stored.get("verifier") or "",
            )
            claims = decode_id_token(
                tokens["id_token"],
                fetch_jwks(meta),
                issuer=settings.get("oidc_issuer") or "",
                audience=settings.get("oidc_client_id") or "",
                nonce=stored.get("nonce") or "",
            )
            info = fetch_userinfo(meta, tokens.get("access_token") or "")
            claims = {**info, **claims}
        except OidcError as exc:
            return _login_error(str(exc))
        user = find_for_oidc(
            str(claims.get("sub") or ""),
            str(claims.get("email") or ""),
            str(claims.get("preferred_username") or claims.get("username") or ""),
        )
        session.pop("oidc", None)
        if not user or not user.get("enabled", True):
            return _login_error("Dieser Pocket-ID-Benutzer ist in Buch-Import nicht angelegt.")
        bind_oidc(user, str(claims.get("sub") or ""))
        login_user(user)
        return redirect(url_for("index"))

    @app.get("/api/session")
    def api_session():
        payload = session_payload()
        settings = load_settings()
        payload["oidc_enabled"] = bool(settings.get("oidc_enabled"))
        return jsonify(payload)

    @app.get("/api/users")
    def api_users():
        return jsonify({"items": [public_user(user) for user in load_users()]})

    @app.post("/api/users")
    def api_users_create():
        payload = request.get_json(silent=True) or {}
        try:
            user = create_user(
                username=str(payload.get("username") or ""),
                password=str(payload.get("password") or ""),
                display_name=str(payload.get("display_name") or ""),
                email=str(payload.get("email") or ""),
                allow_password=bool(payload.get("allow_password", True)),
                is_admin=bool(payload.get("is_admin")),
                enabled=bool(payload.get("enabled", True)),
                oidc_sub=str(payload.get("oidc_sub") or ""),
            )
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        return jsonify(public_user(user))

    @app.post("/api/users/<user_id>")
    def api_users_update(user_id: str):
        payload = request.get_json(silent=True) or {}
        actor = current_user() or {}
        try:
            user = update_user(user_id, payload, actor_id=str(actor.get("id") or ""))
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        return jsonify(public_user(user))

    @app.post("/api/users/<user_id>/password")
    def api_users_password(user_id: str):
        payload = request.get_json(silent=True) or {}
        actor = current_user() or {}
        try:
            user = reset_password(
                user_id,
                str(payload.get("password") or ""),
                actor_id=str(actor.get("id") or ""),
            )
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        return jsonify(public_user(user))

    @app.post("/api/profile/password")
    def api_profile_password():
        actor = current_user()
        if not actor:
            return jsonify({"error": "Bitte anmelden", "login": True}), 401
        payload = request.get_json(silent=True) or {}
        try:
            user = change_own_password(
                str(actor.get("id") or ""),
                str(payload.get("current_password") or ""),
                str(payload.get("password") or ""),
            )
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        return jsonify(public_user(user))

    @app.post("/api/users/<user_id>/delete")
    def api_users_delete(user_id: str):
        actor = current_user() or {}
        try:
            delete_user(user_id, actor_id=str(actor.get("id") or ""))
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        return jsonify({"ok": True})

    @app.post("/api/oidc/test")
    def api_oidc_test():
        payload = request.get_json(silent=True) or {}
        issuer = str(payload.get("oidc_issuer") or load_settings().get("oidc_issuer") or "")
        try:
            meta = discover(issuer)
        except OidcError as exc:
            return jsonify({"error": str(exc)}), 400
        return jsonify({"ok": True, "issuer": meta.get("issuer") or issuer})

    @app.get("/api/settings")
    def get_settings():
        return jsonify(public_settings())

    @app.post("/api/settings")
    def post_settings():
        payload = request.get_json(silent=True) or {}
        current = load_settings()
        merged = dict(current)
        for key in current:
            if key in payload and key not in SECRET_KEYS:
                merged[key] = payload[key]
        for key in SECRET_KEYS:
            if payload.get(key):
                merged[key] = payload[key]
        try:
            saved = save_settings(merged)
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        _CAPS_CACHE.clear()
        return jsonify(public_settings(saved))

    @app.post("/api/indexer/test")
    def test_indexer():
        settings = _settings_from_request()
        try:
            caps = fetch_caps(settings["indexer_url"], settings.get("indexer_api_key") or "")
        except IndexerError as exc:
            return jsonify({"error": str(exc)}), 400
        return jsonify(
            {
                "ok": True,
                "title": caps.get("title") or "Indexer",
                "languages": caps.get("languages") or [],
                "book_categories": caps.get("book_categories") or [],
            }
        )

    @app.post("/api/sabnzbd/test")
    def test_sabnzbd():
        settings = _settings_from_request()
        try:
            result = sab_ping(settings["sabnzbd_url"], settings.get("sabnzbd_api_key") or "")
        except SabnzbdError as exc:
            return jsonify({"error": str(exc)}), 400
        return jsonify(result)

    @app.post("/api/navidrome/test")
    def test_navidrome():
        settings = _settings_from_request()
        try:
            result = navidrome_ping(
                settings.get("navidrome_url") or "",
                settings.get("navidrome_user") or "",
                settings.get("navidrome_password") or "",
            )
        except NavidromeError as exc:
            return jsonify({"error": str(exc)}), 400
        return jsonify(result)

    @app.get("/api/navidrome/playlists")
    def navidrome_playlists():
        settings = load_settings()
        try:
            _require_navidrome(settings)
            items = get_playlists(
                settings.get("navidrome_url") or "",
                settings.get("navidrome_user") or "",
                settings.get("navidrome_password") or "",
            )
        except NavidromeError as exc:
            return jsonify({"error": str(exc)}), 400
        return jsonify({"items": items})

    @app.post("/api/navidrome/playlist")
    def navidrome_add_song():
        payload = request.get_json(silent=True) or {}
        settings = load_settings()
        title = str(payload.get("track") or payload.get("title") or "").strip()
        try:
            _require_navidrome(settings)
            result = add_song_to_playlist(
                settings.get("navidrome_url") or "",
                settings.get("navidrome_user") or "",
                settings.get("navidrome_password") or "",
                title=title,
                artist=str(payload.get("artist") or "").strip(),
                album=str(payload.get("album") or "").strip(),
                playlist_id=str(payload.get("playlist_id") or "").strip(),
                playlist_name=str(payload.get("playlist_name") or "").strip(),
            )
        except NavidromeError as exc:
            return jsonify({"error": str(exc)}), 400
        return jsonify(result)

    @app.get("/api/meta")
    def meta():
        settings = load_settings()
        user = current_user()
        payload = {
            "version": APP_VERSION,
            "settings": public_settings(settings) if user and user.get("is_admin") else _limited_settings(settings),
            "user": public_user(user) if user else None,
            "languages": [{"id": "all", "name": "Alle Sprachen"}, {"id": "de", "name": "Deutsch"}],
            "categories": [],
            "indexer_ok": False,
            "sabnzbd_ok": False,
            "navidrome_ok": False,
            "music_ok": False,
            "genres": [
                "Rock", "Pop", "Hip-Hop", "Electronic", "Dance", "Jazz", "Klassik",
                "Metal", "Folk", "Blues", "Soul", "Reggae", "Country", "Soundtrack",
                "Schlager", "Indie", "RnB",
            ],
            "error": "",
        }
        if settings.get("indexer_url"):
            try:
                caps = _caps(settings)
                payload["languages"] = caps.get("languages") or payload["languages"]
                payload["indexer_ok"] = True
                payload["indexer_title"] = caps.get("title") or ""
                payload["music_ok"] = bool(caps.get("music_categories") or caps.get("music_search"))
            except IndexerError as exc:
                payload["error"] = str(exc)
        if settings.get("sabnzbd_url") and settings.get("sabnzbd_api_key"):
            try:
                payload["categories"] = sab_categories(settings["sabnzbd_url"], settings["sabnzbd_api_key"])
                payload["sabnzbd_ok"] = True
            except SabnzbdError as exc:
                payload["sabnzbd_error"] = str(exc)
        payload["navidrome_ok"] = bool(
            settings.get("navidrome_url") and settings.get("navidrome_user") and settings.get("navidrome_password")
        )
        return jsonify(payload)

    @app.get("/api/books")
    def books():
        settings = load_settings()
        query = (request.args.get("q") or "").strip()
        language = request.args.get("language") or settings.get("language") or "de"
        kind = request.args.get("kind") or settings.get("kind") or "ebook"
        sort = request.args.get("sort") or settings.get("sort") or "listed"
        hide_grabbed = request.args.get("hide_grabbed")
        if hide_grabbed is None:
            hide = bool(settings.get("hide_grabbed"))
        else:
            hide = hide_grabbed in {"1", "true", "yes", "on"}
        try:
            offset = int(request.args.get("offset") or 0)
        except ValueError:
            offset = 0
        try:
            limit = int(request.args.get("limit") or settings.get("page_size") or 50)
        except ValueError:
            limit = 50
        try:
            caps = _caps(settings)
            result = search_books(
                settings["indexer_url"],
                settings.get("indexer_api_key") or "",
                caps,
                query=query,
                language=language,
                kind=kind,
                offset=offset,
                limit=limit,
                sort=sort,
            )
        except IndexerError as exc:
            return jsonify({"error": str(exc)}), 400
        history = load_history()
        items = []
        for item in result["items"]:
            row = mark_known(item, history)
            if hide and row["grabbed"]:
                continue
            cover = resolve_cover_url(row.get("cover") or "", settings["indexer_url"])
            if not cover:
                cover = isbn_cover_url(row.get("isbn") or "")
            row["cover"] = cover
            title = row.get("title") or ""
            if cover and allowed_cover_url(cover, settings["indexer_url"]):
                row["cover_proxy"] = "/api/cover?u=" + _quote(cover)
            else:
                row["cover_proxy"] = ""
            row["cover_fallback"] = ("/api/cover?t=" + _quote(title)) if title else ""
            row["media"] = "book"
            items.append(row)
        result["items"] = items
        result["hide_grabbed"] = hide
        return jsonify(result)

    @app.get("/api/music")
    def music():
        settings = load_settings()
        hide_grabbed = request.args.get("hide_grabbed")
        hide = bool(settings.get("hide_grabbed")) if hide_grabbed is None else hide_grabbed in {"1", "true", "yes", "on"}
        try:
            offset = int(request.args.get("offset") or 0)
        except ValueError:
            offset = 0
        try:
            limit = int(request.args.get("limit") or settings.get("page_size") or 50)
        except ValueError:
            limit = 50
        try:
            query = (request.args.get("q") or "").strip()
            artist = (request.args.get("artist") or "").strip()
            album = (request.args.get("album") or "").strip()
            track = (request.args.get("track") or "").strip()
            genre = (request.args.get("genre") or "").strip()
            year = (request.args.get("year") or "").strip()
            audio_format = request.args.get("format") or "all"
            sort = request.args.get("sort") or "listed"
            result = _search_music_results(
                settings,
                query=query,
                artist=artist,
                album=album,
                track=track,
                genre=genre,
                year=year,
                audio_format=audio_format,
                offset=offset,
                limit=limit,
                sort=sort,
            )
        except IndexerError as exc:
            return jsonify({"error": str(exc)}), 400
        result["items"] = _public_music_items(result, settings, hide)
        result["hide_grabbed"] = hide
        return jsonify(result)

    @app.get("/api/music/song")
    def music_song():
        settings = load_settings()
        artist = (request.args.get("artist") or "").strip()
        track = (request.args.get("track") or "").strip()
        album = (request.args.get("album") or "").strip()
        audio_format = request.args.get("format") or "all"
        if not track:
            return jsonify({"error": "Für den Download fehlt der Liedtitel"}), 400
        try:
            limit = int(request.args.get("limit") or settings.get("page_size") or 50)
        except ValueError:
            limit = 50
        try:
            result = _search_music_results(
                settings,
                artist=artist,
                track=track,
                audio_format=audio_format,
                limit=limit,
                sort="listed",
            )
        except IndexerError as exc:
            return jsonify({"error": str(exc)}), 400
        kind = "album" if result.get("album_fallback") else "song"
        items = list(result.get("items") or [])
        if kind != "album":
            items, kind = prefer_song_releases(items, track)
        result["items"] = items
        result["kind"] = kind
        result["artist"] = artist
        result["track"] = track
        result["album"] = album
        result["hint"] = _song_download_hint(kind, track, result.get("album_fallback") or {}, items)
        public = _public_music_items(result, settings, hide=False)
        for row in public:
            row["contains_track"] = track
            if not row.get("track"):
                row["track"] = track
        result["items"] = public
        return jsonify(result)

    @app.get("/api/music/preview")
    def music_preview():
        title = (request.args.get("title") or "").strip()
        artist = (request.args.get("artist") or "").strip()
        album = (request.args.get("album") or "").strip()
        track = (request.args.get("track") or "").strip()
        try:
            return jsonify(find_music_preview(title=title, artist=artist, album=album, track=track))
        except PreviewError as exc:
            return jsonify({"error": str(exc)}), 400

    @app.get("/api/details")
    def details():
        settings = load_settings()
        guid = (request.args.get("guid") or "").strip()
        title = (request.args.get("title") or "").strip()
        isbn = (request.args.get("isbn") or "").strip()
        media = "music" if (request.args.get("media") or "") == "music" else "book"
        item: dict = {}
        indexer_error = ""
        if guid and settings.get("indexer_url"):
            try:
                item = fetch_item_details(
                    settings["indexer_url"],
                    settings.get("indexer_api_key") or "",
                    guid,
                )
            except IndexerError as exc:
                indexer_error = str(exc)
        title = title or str(item.get("title") or "")
        isbn = isbn or str(item.get("isbn") or "")
        booktitle = str(item.get("booktitle") or item.get("album") or "")
        author = str(item.get("author") or item.get("artist") or "")
        artist = str(item.get("artist") or request.args.get("artist") or "")
        album = str(item.get("album") or request.args.get("album") or "")
        if media == "music":
            extra = lookup_music_info(title, artist, album)
            artist = artist or str(extra.get("artist") or "")
            album = album or str(extra.get("album") or "")
            booktitle = album or booktitle
            author = artist or author
        else:
            extra = lookup_publication_info(title, isbn, author, booktitle) if title or isbn or booktitle else {}
        cover = resolve_cover_url(str(item.get("cover") or ""), settings.get("indexer_url") or "")
        if not cover:
            cover = isbn_cover_url(isbn)
        payload = {
            "guid": guid or item.get("guid") or "",
            "title": title,
            "booktitle": (album or item.get("booktitle") or extra.get("album") or "") if media == "music" else (item.get("booktitle") or extra.get("name") or ""),
            "author": author or extra.get("artist") or ", ".join(extra.get("authors") or []),
            "artist": artist or extra.get("artist") or "",
            "album": album or extra.get("album") or "",
            "genre": item.get("genre") or extra.get("genre") or "",
            "label": item.get("label") or extra.get("label") or "",
            "track": item.get("track") or extra.get("track") or "",
            "media": media,
            "isbn": isbn,
            "publisher": item.get("publisher") or extra.get("publisher") or extra.get("label") or "",
            "language": item.get("language") or "",
            "year": item.get("year") or extra.get("year") or "",
            "pages": item.get("pages") or extra.get("pages") or "",
            "category": item.get("category") or "",
            "size": item.get("size") or 0,
            "files": item.get("files") or 0,
            "grabs": item.get("grabs") or 0,
            "pubdate": item.get("pubdate") or "",
            "publishdate": item.get("publishdate") or extra.get("publish_date") or extra.get("date") or "",
            "description": _useful_description(str(item.get("description") or ""), title, booktitle) or extra.get("description") or "",
            "subjects": extra.get("subjects") or [],
            "issue": extra.get("issue") or "",
            "name": extra.get("name") or "",
            "date": extra.get("date") or "",
            "comic": bool(extra.get("comic")),
            "source": extra.get("source") or "",
            "cover_proxy": ("/api/cover?u=" + _quote(cover)) if cover and allowed_cover_url(cover, settings.get("indexer_url") or "") else "",
            "indexer_error": indexer_error,
        }
        if not payload["cover_proxy"] and media == "music" and title:
            fallback = "/api/cover?media=music&t=" + _quote(title)
            if guid:
                fallback += "&guid=" + _quote(guid)
            if artist:
                fallback += "&artist=" + _quote(artist)
            if album:
                fallback += "&album=" + _quote(album)
            payload["cover_proxy"] = fallback
        if not payload["description"] and extra.get("description"):
            payload["description"] = extra.get("description")
        return jsonify(payload)

    @app.get("/api/cover")
    def cover():
        settings = load_settings()
        indexer_url = settings.get("indexer_url") or ""
        title = request.args.get("t") or ""
        guid = (request.args.get("guid") or "").strip()
        isbn = (request.args.get("isbn") or "").strip()
        media = "music" if (request.args.get("media") or "") == "music" else "book"
        artist = (request.args.get("artist") or "").strip()
        album = (request.args.get("album") or "").strip()
        refresh = (request.args.get("refresh") or "") in {"1", "true", "yes", "on"}
        skip = resolve_cover_url(request.args.get("skip") or "", indexer_url)
        url = resolve_cover_url(request.args.get("u") or "", indexer_url)
        if refresh and title:
            if media == "music":
                forget_music_cover(title, artist, album)
            else:
                forget_publication_cover(title)
        if refresh and skip and url == skip:
            url = ""
        lookup_slot = False
        if not url and (title or guid or isbn):
            lookup_slot = _TITLE_COVER_SLOTS.acquire(timeout=90)
            if not lookup_slot:
                return Response(status=503)
        try:
            tried: set[str] = set()
            last_error = False
            for _attempt in range(3):
                if not url:
                    url = _next_cover_url(settings, title, guid, isbn, tried, media, artist, album)
                if (not url or not allowed_cover_url(url, indexer_url)) and refresh and skip and skip not in tried:
                    url = skip
                if not url or not allowed_cover_url(url, indexer_url):
                    return Response(status=404)
                referer = indexer_url
                if url and indexer_url and indexer_url.split("/")[2:3] != url.split("/")[2:3]:
                    host = url.split("/")[2] if "://" in url else ""
                    referer = f"https://{host}/" if host else indexer_url
                try:
                    data, content_type = fetch_cover(url, referer=referer)
                    response = Response(data, mimetype=content_type or "image/jpeg")
                    response.headers["Cache-Control"] = "no-store" if refresh else "private, max-age=3600"
                    response.headers["X-Cover-Source"] = url
                    return response
                except IndexerError:
                    last_error = True
                    tried.add(url)
                    if title:
                        if media == "music":
                            forget_music_cover(title, artist, album)
                        else:
                            forget_publication_cover(title)
                    url = ""
            return Response(status=404 if last_error or title or guid or isbn else 400)
        finally:
            if lookup_slot:
                _TITLE_COVER_SLOTS.release()

    @app.get("/api/history")
    def history():
        return jsonify({"items": load_history()})

    @app.post("/api/grab")
    def grab():
        payload = request.get_json(silent=True) or {}
        items = payload.get("items") or []
        settings = load_settings()
        music_only = bool(items) and all(item.get("media") == "music" for item in items)
        category = str(payload.get("category") or "")
        if not category:
            if music_only:
                category = str(settings.get("sabnzbd_music_category") or settings.get("sabnzbd_category") or "")
            else:
                category = str(settings.get("sabnzbd_category") or "")
        if not items:
            return jsonify({"error": "Keine Titel ausgewählt"}), 400
        known = already_known(items)
        if known and not payload.get("force"):
            titles = ", ".join(item.get("title") or "Buch" for item in known[:8])
            extra = "" if len(known) <= 8 else f" und {len(known) - 8} weitere"
            return jsonify(
                {
                    "error": f"Schon an SABnzbd übergeben: {titles}{extra}",
                    "already": known,
                    "confirm": True,
                }
            ), 409
        try:
            files = _download_selected(settings, items)
            result = add_nzbs(
                settings.get("sabnzbd_url") or "",
                settings.get("sabnzbd_api_key") or "",
                files,
                category=category,
            )
        except (IndexerError, SabnzbdError) as exc:
            return jsonify({"error": str(exc)}), 400
        now = datetime.now(timezone.utc).isoformat()
        add_history(
            [
                {
                    "guid": item.get("guid") or "",
                    "title": item.get("title") or "",
                    "booktitle": item.get("booktitle") or "",
                    "author": item.get("author") or "",
                    "isbn": item.get("isbn") or "",
                    "category": category,
                    "when": now,
                    "media": "music" if item.get("media") == "music" else "book",
                    "artist": item.get("artist") or item.get("author") or "",
                    "album": item.get("album") or item.get("booktitle") or "",
                    "playlist_id": str(item.get("playlist_id") or payload.get("playlist_id") or ""),
                    "playlist_name": str(item.get("playlist_name") or payload.get("playlist_name") or ""),
                }
                for item in items
            ]
        )
        if category:
            if music_only:
                settings["sabnzbd_music_category"] = category
            else:
                settings["sabnzbd_category"] = category
            save_settings(settings)
        return jsonify(
            {
                "ok": True,
                "count": len(files),
                "category": category,
                "ids": result.get("nzo_ids") or [],
            }
        )

    @app.post("/api/nzb")
    def nzb_download():
        payload = request.get_json(silent=True) or {}
        items = payload.get("items") or []
        if not items:
            return jsonify({"error": "Keine Titel ausgewählt"}), 400
        settings = load_settings()
        try:
            files = _download_selected(settings, items)
        except IndexerError as exc:
            return jsonify({"error": str(exc)}), 400
        if len(files) == 1:
            filename, data = files[0]
            return send_file(
                io.BytesIO(data),
                mimetype="application/x-nzb",
                as_attachment=True,
                download_name=filename,
            )
        archive = zip_nzbs(files)
        return send_file(
            io.BytesIO(archive),
            mimetype="application/zip",
            as_attachment=True,
            download_name="nzb-auswahl.zip",
        )

    return app


def _next_cover_url(
    settings: dict,
    title: str,
    guid: str,
    isbn: str,
    tried: set[str],
    media: str = "book",
    artist: str = "",
    album: str = "",
) -> str:
    indexer_url = settings.get("indexer_url") or ""
    if guid and indexer_url:
        try:
            item = fetch_item_details(indexer_url, settings.get("indexer_api_key") or "", guid)
            cover = resolve_cover_url(str(item.get("cover") or ""), indexer_url)
            if cover and cover not in tried:
                return cover
        except IndexerError:
            pass
    if media == "music":
        found = lookup_music_cover(title, artist, album, skip_urls=tried)
        if found and found not in tried:
            return found
        return ""
    isbn_url = isbn_cover_url(isbn)
    if isbn_url and isbn_url not in tried:
        return isbn_url
    if title:
        found = lookup_publication_cover(title, skip_urls=tried)
        if found and found not in tried:
            return found
    return ""


def _search_music_results(
    settings: dict,
    *,
    query: str = "",
    artist: str = "",
    album: str = "",
    track: str = "",
    genre: str = "",
    year: str = "",
    audio_format: str = "all",
    offset: int = 0,
    limit: int = 50,
    sort: str = "listed",
) -> dict:
    caps = _caps(settings)
    result = search_music(
        settings["indexer_url"],
        settings.get("indexer_api_key") or "",
        caps,
        query=query,
        artist=artist,
        album=album,
        track=track,
        genre=genre,
        year=year,
        audio_format=audio_format,
        offset=offset,
        limit=limit,
        sort=sort,
    )
    if (query or artist or track) and not album and not music_results_match(
        result.get("items") or [],
        query=query,
        artist=artist,
        album=album,
        track=track,
    ):
        resolved = lookup_music_album_for_track(query=query, artist=artist, track=track)
        fallback_artist = resolved.get("artist") or artist
        for album_name in resolved.get("albums") or []:
            fallback = search_music(
                settings["indexer_url"],
                settings.get("indexer_api_key") or "",
                caps,
                artist=fallback_artist,
                album=album_name,
                audio_format=audio_format,
                offset=offset,
                limit=limit,
                sort=sort,
            )
            if not fallback.get("items"):
                fallback = search_music(
                    settings["indexer_url"],
                    settings.get("indexer_api_key") or "",
                    caps,
                    album=album_name,
                    audio_format=audio_format,
                    offset=offset,
                    limit=limit,
                    sort=sort,
                )
                fallback["items"] = [
                    item
                    for item in (fallback.get("items") or [])
                    if music_item_matches_artist(item, fallback_artist)
                ]
            if fallback.get("items"):
                fallback["album_fallback"] = {
                    "artist": fallback_artist,
                    "track": resolved.get("track") or track or query,
                    "album": album_name,
                    "source": resolved.get("source") or "",
                }
                return fallback
    return result


def _public_music_items(result: dict, settings: dict, hide: bool) -> list[dict]:
    history = load_history()
    items = []
    contains_track = str((result.get("album_fallback") or {}).get("track") or "")
    for item in result.get("items") or []:
        row = mark_known(item, history)
        if hide and row["grabbed"]:
            continue
        cover = resolve_cover_url(row.get("cover") or "", settings["indexer_url"])
        row["cover"] = cover
        title = row.get("title") or ""
        if cover and allowed_cover_url(cover, settings["indexer_url"]):
            row["cover_proxy"] = "/api/cover?u=" + _quote(cover)
        else:
            row["cover_proxy"] = ""
        fallback = "/api/cover?media=music&t=" + _quote(title)
        if row.get("guid"):
            fallback += "&guid=" + _quote(str(row.get("guid") or ""))
        if row.get("artist"):
            fallback += "&artist=" + _quote(str(row.get("artist") or ""))
        if row.get("album"):
            fallback += "&album=" + _quote(str(row.get("album") or ""))
        row["cover_fallback"] = fallback if title else ""
        row["media"] = "music"
        if contains_track:
            row["contains_track"] = contains_track
        items.append(row)
    return items


def _song_download_hint(kind: str, track: str, fallback: dict, items: list) -> str:
    song = track or "dieses Lied"
    if not items:
        return f"Keine Veröffentlichung für «{song}» gefunden."
    if kind == "single":
        return f"Einzelveröffentlichung für «{song}». Es wird nur dieses Lied geladen."
    if kind == "album":
        album_name = str(fallback.get("album") or "dem Album")
        return (
            f"Im Usenet gibt es keine Einzelveröffentlichung von «{song}». "
            f"«{song}» ist auf dem Album «{album_name}» vorhanden. "
            "Die Playlist gilt danach für dieses eine Lied."
        )
    return f"Treffer für «{song}». Wähle die passende Veröffentlichung."


def _require_navidrome(settings: dict) -> None:
    if not (settings.get("navidrome_url") and settings.get("navidrome_user") and settings.get("navidrome_password")):
        raise NavidromeError("Bitte zuerst Navidrome in den Einstellungen hinterlegen.")


def _caps(settings: dict) -> dict:
    key = f"{settings.get('indexer_url')}|{settings.get('indexer_api_key')}"
    cached = _CAPS_CACHE.get(key)
    if cached:
        return cached
    caps = fetch_caps(settings.get("indexer_url") or "", settings.get("indexer_api_key") or "")
    _CAPS_CACHE[key] = caps
    return caps


def _settings_from_request() -> dict:
    payload = request.get_json(silent=True) or {}
    settings = load_settings()
    for key in ("indexer_preset", "indexer_url", "sabnzbd_url", "navidrome_url", "navidrome_user"):
        if payload.get(key):
            settings[key] = payload[key]
    for key in SECRET_KEYS:
        if payload.get(key):
            settings[key] = payload[key]
    if settings.get("indexer_preset") == "treasure-maps":
        settings["indexer_url"] = "https://treasure-maps.com"
    return settings


def _download_selected(settings: dict, items: list[dict]) -> list[tuple[str, bytes]]:
    files = []
    api_key = settings.get("indexer_api_key") or ""
    for index, item in enumerate(items, start=1):
        url = item.get("nzb_url") or ""
        data, _filename = download_nzb(url, api_key)
        title = item.get("title") or f"titel-{index}"
        files.append((nzb_filename(title, f"titel-{index}"), data))
    return files


def _useful_description(description: str, title: str, booktitle: str) -> str:
    text = " ".join((description or "").split())
    if not text:
        return ""
    compact = "".join(ch for ch in text.lower() if ch.isalnum())
    for candidate in (title, booktitle):
        other = "".join(ch for ch in (candidate or "").lower() if ch.isalnum())
        if compact and other and compact == other:
            return ""
    return text


def _quote(value: str) -> str:
    from urllib.parse import quote

    return quote(value, safe="")


def _safe_next(value: str | None) -> str:
    text = (value or "/").strip()
    if not text.startswith("/") or text.startswith("//"):
        return "/"
    return text


def _redirect_uri(settings: dict) -> str:
    public = (settings.get("public_url") or "").rstrip("/")
    if public:
        return public + "/oidc/callback"
    return request.url_root.rstrip("/") + "/oidc/callback"


def _login_error(message: str):
    settings = load_settings()
    return render_template(
        "login.html",
        version=APP_VERSION,
        error=message,
        next_url="/",
        oidc_enabled=bool(settings.get("oidc_enabled")),
    )


def _limited_settings(settings: dict) -> dict:
    data = public_settings(settings)
    for key in (
        "indexer_api_key",
        "sabnzbd_api_key",
        "oidc_client_secret",
        "oidc_client_id",
        "oidc_issuer",
        "indexer_url",
        "sabnzbd_url",
        "navidrome_url",
        "navidrome_user",
        "navidrome_password",
    ):
        data[key] = ""
    data["navidrome_password_set"] = False
    return data


app = create_app()


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8796"))
    app.run(host="0.0.0.0", port=port, debug=False)
