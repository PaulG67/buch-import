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
