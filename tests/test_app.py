from pathlib import Path

from app.main import create_app


def _setup_admin(client):
    response = client.post(
        "/setup",
        data={"username": "admin", "password": "geheim123", "display_name": "Admin"},
        follow_redirects=False,
    )
    assert response.status_code in {302, 303}


def test_health_and_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path))
    app = create_app()
    client = app.test_client()
    health = client.get("/health")
    assert health.status_code == 200
    assert health.get_json()["ok"] is True

    blocked = client.get("/api/settings")
    assert blocked.status_code == 401

    _setup_admin(client)
    saved = client.post(
        "/api/settings",
        json={
            "indexer_preset": "treasure-maps",
            "indexer_api_key": "secret-key",
            "sabnzbd_url": "http://127.0.0.1:8080",
            "sabnzbd_api_key": "sab-key",
            "language": "de",
        },
    )
    assert saved.status_code == 200
    data = saved.get_json()
    assert data["indexer_api_key"] == ""
    assert data["indexer_api_key_set"] is True
    assert data["language"] == "de"
    stored = Path(tmp_path / "settings.json").read_text(encoding="utf-8")
    assert "secret-key" in stored

    page = client.get("/")
    html = page.get_data(as_text=True)
    assert page.status_code == 200
    assert 'data-section="books"' in html
    assert 'data-section="music"' in html
    assert 'data-section="settings"' in html
    assert 'data-view="current"' in html
    assert 'data-view="search"' in html


def test_password_login_can_be_disabled(tmp_path, monkeypatch):
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path))
    app = create_app()
    client = app.test_client()
    _setup_admin(client)
    created = client.post(
        "/api/users",
        json={
            "username": "lesen",
            "password": "geheim123",
            "allow_password": True,
            "email": "lesen@example.com",
        },
    )
    assert created.status_code == 200
    user_id = created.get_json()["id"]
    disabled = client.post(f"/api/users/{user_id}", json={"allow_password": False})
    assert disabled.status_code == 200
    client.post("/logout")
    denied = client.post("/login", data={"username": "lesen", "password": "geheim123"})
    assert denied.status_code == 200
    assert "Pocket ID" in denied.get_data(as_text=True)
    ok = client.post("/login", data={"username": "admin", "password": "geheim123"}, follow_redirects=False)
    assert ok.status_code in {302, 303}


def test_admin_resets_password_and_user_changes_own(tmp_path, monkeypatch):
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path))
    app = create_app()
    client = app.test_client()
    _setup_admin(client)
    created = client.post(
        "/api/users",
        json={
            "username": "lesen",
            "password": "geheim123",
            "allow_password": True,
        },
    )
    assert created.status_code == 200
    user_id = created.get_json()["id"]
    reset = client.post(f"/api/users/{user_id}/password", json={"password": "neuespass"})
    assert reset.status_code == 200
    assert reset.get_json()["allow_password"] is True
    client.post("/logout")
    login = client.post("/login", data={"username": "lesen", "password": "neuespass"}, follow_redirects=False)
    assert login.status_code in {302, 303}
    denied = client.post("/api/users/" + user_id + "/password", json={"password": "anderespass"})
    assert denied.status_code == 403
    changed = client.post(
        "/api/profile/password",
        json={"current_password": "neuespass", "password": "anderespass"},
    )
    assert changed.status_code == 200
    wrong = client.post(
        "/api/profile/password",
        json={"current_password": "falsch", "password": "nochmalpass"},
    )
    assert wrong.status_code == 400
    client.post("/logout")
    again = client.post("/login", data={"username": "lesen", "password": "anderespass"}, follow_redirects=False)
    assert again.status_code in {302, 303}


def test_books_list_returns_indexer_covers_without_title_lookup(tmp_path, monkeypatch):
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path))
    app = create_app()
    client = app.test_client()
    _setup_admin(client)
    saved = client.post(
        "/api/settings",
        json={
            "indexer_preset": "treasure-maps",
            "indexer_api_key": "secret-key",
            "sabnzbd_url": "http://127.0.0.1:8080",
            "sabnzbd_api_key": "sab-key",
            "language": "de",
        },
    )
    assert saved.status_code == 200

    def fake_search(*_args, **_kwargs):
        return {
            "items": [
                {
                    "guid": "ebook-1",
                    "title": "Beispielbuch",
                    "cover": "https://picbit.io/book.jpg",
                    "isbn": "",
                },
                {
                    "guid": "mag-1",
                    "title": "Magazin 12 German",
                    "cover": "",
                    "isbn": "",
                },
            ],
            "total": 2,
            "offset": 0,
            "limit": 50,
        }

    monkeypatch.setattr("app.main._caps", lambda _settings: {"max_limit": 100})
    monkeypatch.setattr("app.main.search_books", fake_search)
    response = client.get("/api/books?hide_grabbed=0")
    assert response.status_code == 200
    items = response.get_json()["items"]
    assert items[0]["cover_proxy"].startswith("/api/cover?u=")
    assert "picbit.io" in items[0]["cover_proxy"]
    assert items[0]["cover_fallback"].startswith("/api/cover?t=")
    assert items[1]["cover_proxy"] == ""
    assert items[1]["cover_fallback"].startswith("/api/cover?t=")
    assert "Magazin" in items[1]["cover_fallback"]


def test_cover_refresh_and_title_details(tmp_path, monkeypatch):
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path))
    app = create_app()
    client = app.test_client()
    _setup_admin(client)
    client.post(
        "/api/settings",
        json={
            "indexer_preset": "treasure-maps",
            "indexer_api_key": "secret-key",
            "sabnzbd_url": "http://127.0.0.1:8080",
            "sabnzbd_api_key": "sab-key",
            "language": "de",
        },
    )
    forgotten = []
    monkeypatch.setattr("app.main.forget_publication_cover", lambda title: forgotten.append(title))
    monkeypatch.setattr("app.main.lookup_publication_cover", lambda title, skip_urls=None: "https://example.com/new.jpg")
    monkeypatch.setattr("app.main.fetch_cover", lambda url, referer="": (b"\xff\xd8\xfffake", "image/jpeg"))
    monkeypatch.setattr("app.main.allowed_cover_url", lambda url, indexer: True)
    refreshed = client.get("/api/cover?t=Magazin+12&refresh=1&skip=https://example.com/old.jpg")
    assert refreshed.status_code == 200
    assert refreshed.headers["X-Cover-Source"] == "https://example.com/new.jpg"

    monkeypatch.setattr("app.main.lookup_publication_cover", lambda title, skip_urls=None: "")
    kept = client.get("/api/cover?t=Magazin+12&refresh=1&u=https://example.com/old.jpg&skip=https://example.com/old.jpg")
    assert kept.status_code == 200
    assert kept.headers["X-Cover-Source"] == "https://example.com/old.jpg"
    assert refreshed.headers["Cache-Control"] == "no-store"
    assert forgotten[0] == "Magazin 12"
    assert forgotten.count("Magazin 12") == 2

    monkeypatch.setattr(
        "app.main.fetch_item_details",
        lambda *_args, **_kwargs: {
            "title": "Magazin 12 German",
            "author": "",
            "isbn": "",
            "description": "Aktuelle Ausgabe",
            "category": "Magazine",
            "cover": "",
        },
    )
    monkeypatch.setattr(
        "app.main.lookup_publication_info",
            lambda title, isbn="", author="", booktitle="": {
            "name": "Magazin",
            "issue": "12",
            "authors": [],
            "publisher": "Beispiel Verlag",
            "subjects": ["Freizeit"],
            "description": "",
            "source": "Open Library",
        },
    )
    details = client.get("/api/details?guid=guid-mag&title=Magazin+12+German")
    assert details.status_code == 200
    data = details.get_json()
    assert data["description"] == "Aktuelle Ausgabe"
    assert data["publisher"] == "Beispiel Verlag"
    assert data["issue"] == "12"
    assert data["subjects"] == ["Freizeit"]


def test_music_list_and_settings_category(tmp_path, monkeypatch):
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path))
    app = create_app()
    client = app.test_client()
    _setup_admin(client)
    saved = client.post(
        "/api/settings",
        json={
            "indexer_preset": "treasure-maps",
            "indexer_api_key": "secret-key",
            "sabnzbd_url": "http://127.0.0.1:8080",
            "sabnzbd_api_key": "sab-key",
            "sabnzbd_category": "books",
            "sabnzbd_music_category": "music",
            "language": "de",
        },
    )
    assert saved.status_code == 200
    assert saved.get_json()["sabnzbd_music_category"] == "music"

    def fake_search(*_args, **_kwargs):
        return {
            "items": [
                {
                    "guid": "music-1",
                    "title": "Daft Punk - Discovery",
                    "artist": "Daft Punk",
                    "album": "Discovery",
                    "cover": "https://picbit.io/music_discovery.webp",
                    "media": "music",
                },
                {
                    "guid": "music-2",
                    "title": "Nina Beispiel - Nachtlied",
                    "artist": "Nina Beispiel",
                    "album": "Nachtlied",
                    "cover": "",
                    "media": "music",
                },
            ],
            "total": 2,
            "offset": 0,
            "limit": 50,
        }

    monkeypatch.setattr("app.main._caps", lambda _settings: {"max_limit": 100, "music_search": True})
    monkeypatch.setattr("app.main.search_music", fake_search)
    response = client.get("/api/music?hide_grabbed=0&artist=Daft+Punk")
    assert response.status_code == 200
    items = response.get_json()["items"]
    assert items[0]["media"] == "music"
    assert items[0]["cover_proxy"].startswith("/api/cover?u=")
    assert items[1]["cover_proxy"] == ""
    assert "media=music" in items[1]["cover_fallback"]
    assert "artist=Nina" in items[1]["cover_fallback"]

    monkeypatch.setattr("app.main.lookup_music_info", lambda title, artist="", album="": {
        "artist": artist or "Daft Punk",
        "album": album or "Discovery",
        "track": "",
        "year": "2001",
        "genre": "Electronic",
        "label": "Virgin",
        "description": "",
        "source": "MusicBrainz",
    })
    monkeypatch.setattr("app.main.fetch_item_details", lambda *_args, **_kwargs: {
        "title": "Daft Punk - Discovery",
        "artist": "Daft Punk",
        "album": "Discovery",
        "description": "Daft Punk - Discovery",
        "cover": "",
    })
    details = client.get("/api/details?media=music&guid=music-1&title=Daft+Punk+-+Discovery&artist=Daft+Punk&album=Discovery")
    assert details.status_code == 200
    data = details.get_json()
    assert data["artist"] == "Daft Punk"
    assert data["album"] == "Discovery"
    assert data["genre"] == "Electronic"
    assert data["year"] == "2001"
    assert "media=music" in data["cover_proxy"]


def test_music_track_search_falls_back_to_album(tmp_path, monkeypatch):
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path))
    app = create_app()
    client = app.test_client()
    _setup_admin(client)

    def fake_search(*_args, **kwargs):
        if kwargs.get("album") == "The Life of a Showgirl: The Encore":
            return {
                "items": [
                    {
                        "guid": "encore-1",
                        "title": "Taylor Swift-The Life of a Showgirl The Encore-WEB-2026-MyMom",
                        "artist": "Taylor Swift",
                        "album": "The Life of a Showgirl The Encore",
                        "cover": "",
                        "media": "music",
                    }
                ],
                "total": 1,
                "offset": 0,
                "limit": 50,
            }
        return {"items": [], "total": 0, "offset": 0, "limit": 50}

    monkeypatch.setattr("app.main._caps", lambda _settings: {"max_limit": 100, "music_search": True})
    monkeypatch.setattr("app.main.search_music", fake_search)
    monkeypatch.setattr(
        "app.main.lookup_music_album_for_track",
        lambda **_kwargs: {
            "artist": "Taylor Swift",
            "track": "Patient Zero",
            "album": "The Life of a Showgirl: The Encore",
            "albums": ["The Life of a Showgirl: The Encore"],
            "source": "iTunes",
        },
    )
    response = client.get("/api/music?hide_grabbed=0&q=Taylor+Swift+Patient+Zero")
    assert response.status_code == 200
    data = response.get_json()
    assert data["items"][0]["album"] == "The Life of a Showgirl The Encore"
    assert data["album_fallback"]["track"] == "Patient Zero"
    assert data["album_fallback"]["album"] == "The Life of a Showgirl: The Encore"
    assert data["items"][0]["contains_track"] == "Patient Zero"

    response = client.get("/api/music?hide_grabbed=0&q=patient+zero+taylor")
    assert response.status_code == 200
    data = response.get_json()
    assert data["items"][0]["album"] == "The Life of a Showgirl The Encore"
    assert data["album_fallback"]["album"] == "The Life of a Showgirl: The Encore"


def test_music_album_fallback_uses_main_artist(tmp_path, monkeypatch):
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path))
    app = create_app()
    client = app.test_client()
    _setup_admin(client)

    def fake_search(*_args, **kwargs):
        artist = kwargs.get("artist") or ""
        album = kwargs.get("album") or ""
        if album == "Booombastic" and artist in {"", "Betty Booom"}:
            return {
                "items": [
                    {
                        "guid": "booom-1",
                        "title": "Betty Booom-Booombastic-WEB-FLAC-2024",
                        "artist": "Betty Booom",
                        "album": "Booombastic",
                        "cover": "",
                        "media": "music",
                    },
                    {
                        "guid": "other-1",
                        "title": "Shaggy-Boombastic Hits",
                        "artist": "Shaggy",
                        "album": "Boombastic Hits",
                        "cover": "",
                        "media": "music",
                    },
                ],
                "total": 2,
                "offset": 0,
                "limit": 50,
            }
        return {"items": [], "total": 0, "offset": 0, "limit": 50}

    monkeypatch.setattr("app.main._caps", lambda _settings: {"max_limit": 100, "music_search": True})
    monkeypatch.setattr("app.main.search_music", fake_search)
    monkeypatch.setattr(
        "app.main.lookup_music_album_for_track",
        lambda **_kwargs: {
            "artist": "Betty Booom & J Fitz",
            "track": "Puttin' On the Ritz (Electro Swing Mix)",
            "album": "Booombastic",
            "albums": ["Booombastic"],
            "source": "iTunes",
        },
    )
    response = client.get(
        "/api/music?hide_grabbed=0&q=puttin%27+on+the+riz+%28electro+swing+mix%29+von+betty+booom+%26+j+fitz"
    )
    assert response.status_code == 200
    data = response.get_json()
    assert data["album_fallback"]["album"] == "Booombastic"
    assert data["album_fallback"]["track"] == "Puttin' On the Ritz (Electro Swing Mix)"
    assert data["items"][0]["album"] == "Booombastic"
    assert data["items"][0]["contains_track"] == "Puttin' On the Ritz (Electro Swing Mix)"
    assert all(item["artist"] != "Shaggy" for item in data["items"])


def test_music_song_download_prefers_single(tmp_path, monkeypatch):
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path))
    app = create_app()
    client = app.test_client()
    _setup_admin(client)

    def fake_search(*_args, **kwargs):
        if kwargs.get("track") == "Aerodynamic":
            return {
                "items": [
                    {
                        "guid": "album-1",
                        "title": "Daft Punk - Discovery WEB FLAC",
                        "artist": "Daft Punk",
                        "album": "Discovery",
                        "cover": "",
                        "media": "music",
                        "nzb_url": "https://example.test/album.nzb",
                    },
                    {
                        "guid": "single-1",
                        "title": "Daft Punk - Aerodynamic SINGLE WEB FLAC",
                        "artist": "Daft Punk",
                        "album": "Aerodynamic",
                        "track": "Aerodynamic",
                        "cover": "",
                        "media": "music",
                        "nzb_url": "https://example.test/single.nzb",
                    },
                ],
                "total": 2,
                "offset": 0,
                "limit": 50,
            }
        return {"items": [], "total": 0, "offset": 0, "limit": 50}

    monkeypatch.setattr("app.main._caps", lambda _settings: {"max_limit": 100, "music_search": True})
    monkeypatch.setattr("app.main.search_music", fake_search)
    missing = client.get("/api/music/song?artist=Daft+Punk")
    assert missing.status_code == 400
    assert "Liedtitel" in missing.get_json()["error"]

    response = client.get("/api/music/song?artist=Daft+Punk&track=Aerodynamic")
    assert response.status_code == 200
    data = response.get_json()
    assert data["kind"] == "single"
    assert data["track"] == "Aerodynamic"
    assert len(data["items"]) == 1
    assert data["items"][0]["guid"] == "single-1"
    assert data["items"][0]["contains_track"] == "Aerodynamic"
    assert "Einzelveröffentlichung" in data["hint"]


def test_music_song_download_falls_back_to_album(tmp_path, monkeypatch):
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path))
    app = create_app()
    client = app.test_client()
    _setup_admin(client)

    def fake_search(*_args, **kwargs):
        if kwargs.get("album") == "Discovery":
            return {
                "items": [
                    {
                        "guid": "discovery-1",
                        "title": "Daft Punk - Discovery WEB FLAC",
                        "artist": "Daft Punk",
                        "album": "Discovery",
                        "cover": "",
                        "media": "music",
                        "nzb_url": "https://example.test/discovery.nzb",
                    }
                ],
                "total": 1,
                "offset": 0,
                "limit": 50,
            }
        return {"items": [], "total": 0, "offset": 0, "limit": 50}

    monkeypatch.setattr("app.main._caps", lambda _settings: {"max_limit": 100, "music_search": True})
    monkeypatch.setattr("app.main.search_music", fake_search)
    monkeypatch.setattr(
        "app.main.lookup_music_album_for_track",
        lambda **_kwargs: {
            "artist": "Daft Punk",
            "track": "Aerodynamic",
            "album": "Discovery",
            "albums": ["Discovery"],
            "source": "iTunes",
        },
    )
    response = client.get("/api/music/song?artist=Daft+Punk&track=Aerodynamic&album=Discovery")
    assert response.status_code == 200
    data = response.get_json()
    assert data["kind"] == "album"
    assert data["album_fallback"]["album"] == "Discovery"
    assert data["items"][0]["contains_track"] == "Aerodynamic"
    assert "keine Einzelveröffentlichung" in data["hint"]
    assert "Playlist gilt danach für dieses eine Lied" in data["hint"]


def test_navidrome_settings_hide_password(tmp_path, monkeypatch):
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path))
    app = create_app()
    client = app.test_client()
    _setup_admin(client)
    saved = client.post(
        "/api/settings",
        json={
            "indexer_preset": "treasure-maps",
            "navidrome_url": "http://192.168.1.20:4533",
            "navidrome_user": "paul",
            "navidrome_password": "navidrome-secret",
        },
    )
    assert saved.status_code == 200
    data = saved.get_json()
    assert data["navidrome_url"] == "http://192.168.1.20:4533"
    assert data["navidrome_user"] == "paul"
    assert data["navidrome_password"] == ""
    assert data["navidrome_password_set"] is True
    assert data["navidrome_configured"] is True
    stored = Path(tmp_path / "settings.json").read_text(encoding="utf-8")
    assert "navidrome-secret" in stored
    meta = client.get("/api/meta").get_json()
    assert meta["navidrome_ok"] is True
    assert meta["settings"]["navidrome_password"] == ""
    health = client.get("/health").get_json()
    assert health["navidrome"] is True
    assert health["version"] == "1.4.14"


def test_navidrome_playlist_adds_only_chosen_song(tmp_path, monkeypatch):
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path))
    app = create_app()
    client = app.test_client()
    _setup_admin(client)
    missing = client.get("/api/navidrome/playlists")
    assert missing.status_code == 400
    assert "Einstellungen" in missing.get_json()["error"]

    client.post(
        "/api/settings",
        json={
            "indexer_preset": "treasure-maps",
            "navidrome_url": "http://192.168.1.20:4533",
            "navidrome_user": "paul",
            "navidrome_password": "navidrome-secret",
        },
    )

    monkeypatch.setattr(
        "app.main.get_playlists",
        lambda *_args, **_kwargs: [{"id": "pl-1", "name": "Favoriten", "song_count": 3, "owner": "paul"}],
    )
    listed = client.get("/api/navidrome/playlists")
    assert listed.status_code == 200
    assert listed.get_json()["items"][0]["name"] == "Favoriten"

    seen = {}

    def fake_add(url, user, password, **kwargs):
        seen.update(kwargs)
        seen["url"] = url
        seen["user"] = user
        seen["password"] = password
        return {
            "ok": True,
            "created": False,
            "playlist_id": kwargs.get("playlist_id"),
            "playlist_name": "Favoriten",
            "song": {"id": "song-1", "title": kwargs.get("title"), "artist": kwargs.get("artist"), "album": kwargs.get("album")},
        }

    monkeypatch.setattr("app.main.add_song_to_playlist", fake_add)
    added = client.post(
        "/api/navidrome/playlist",
        json={
            "track": "One More Time",
            "artist": "Daft Punk",
            "album": "Discovery",
            "playlist_id": "pl-1",
        },
    )
    assert added.status_code == 200
    payload = added.get_json()
    assert payload["song"]["title"] == "One More Time"
    assert seen["title"] == "One More Time"
    assert seen["album"] == "Discovery"
    assert seen["playlist_id"] == "pl-1"
    assert "navidrome-secret" not in added.get_data(as_text=True)


def test_navidrome_missing_song_returns_german_error(tmp_path, monkeypatch):
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path))
    app = create_app()
    client = app.test_client()
    _setup_admin(client)
    client.post(
        "/api/settings",
        json={
            "indexer_preset": "treasure-maps",
            "navidrome_url": "http://192.168.1.20:4533",
            "navidrome_user": "paul",
            "navidrome_password": "navidrome-secret",
        },
    )

    def fake_add(*_args, **_kwargs):
        from app.navidrome import NavidromeError

        raise NavidromeError(
            "«One More Time» ist in der Navidrome-Bibliothek nicht vorhanden. "
            "Zuerst herunterladen und in Navidrome einlesen, danach das Lied zur Playlist hinzufügen."
        )

    monkeypatch.setattr("app.main.add_song_to_playlist", fake_add)
    response = client.post(
        "/api/navidrome/playlist",
        json={"track": "One More Time", "artist": "Daft Punk", "album": "Discovery", "playlist_id": "pl-1"},
    )
    assert response.status_code == 400
    error = response.get_json()["error"]
    assert "nicht vorhanden" in error
    assert "Album" not in error or "Lied" in error


def test_playlist_ui_keeps_choice_visible(tmp_path, monkeypatch):
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path))
    app = create_app()
    client = app.test_client()
    _setup_admin(client)
    css = client.get("/static/styles.css").get_data(as_text=True)
    js = client.get("/static/app.js").get_data(as_text=True)
    assert ".playlist-option" in css
    assert "playlist-option-name" in css
    assert ".playlist-option.selected" in css
    assert "playlist-option" in js
    assert "playlist-option-name" in js
    assert "playlist-option-count" in js
    assert "Für Download merken" in js
    assert "An SABnzbd senden" in js
    assert "Playlist danach:" in js
    assert "wurde an SABnzbd gesendet und wird heruntergeladen" in js
    assert "preview-grab-status" in js
    assert "playlist-tag" in js
    assert 'class="checkline"' not in js.split("playlist-list")[1][:800]


def test_grab_stores_chosen_playlist(tmp_path, monkeypatch):
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path))
    app = create_app()
    client = app.test_client()
    _setup_admin(client)
    monkeypatch.setattr("app.main.download_nzb", lambda _url, _key: (b"<nzb />", "song.nzb"))
    monkeypatch.setattr("app.main.add_nzbs", lambda *_args, **_kwargs: {"nzo_ids": ["nzo-1"]})
    grabbed = client.post(
        "/api/grab",
        json={
            "items": [
                {
                    "guid": "music-1",
                    "title": "Daft Punk - Discovery",
                    "artist": "Daft Punk",
                    "album": "Discovery",
                    "media": "music",
                    "nzb_url": "http://example/song.nzb",
                    "playlist_id": "pl-2015",
                    "playlist_name": "2015",
                }
            ]
        },
    )
    assert grabbed.status_code == 200
    history = client.get("/api/history").get_json()["items"]
    assert history[0]["playlist_name"] == "2015"
    assert history[0]["playlist_id"] == "pl-2015"
    assert history[0]["album"] == "Discovery"
