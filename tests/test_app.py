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
