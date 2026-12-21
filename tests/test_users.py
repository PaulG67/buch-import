from app.users import authenticate, create_user, find_for_oidc, update_user


def test_oidc_match_and_password_flag(tmp_path, monkeypatch):
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path))
    admin = create_user(username="admin", password="geheim123", is_admin=True, allow_password=True)
    user = create_user(
        username="paul",
        password="geheim123",
        email="paul@example.com",
        allow_password=True,
    )
    assert authenticate("paul", "geheim123")["id"] == user["id"]
    update_user(user["id"], {"allow_password": False}, actor_id=admin["id"])
    try:
        authenticate("paul", "geheim123")
        raise AssertionError("Passwort-Login hätte scheitern müssen")
    except ValueError as exc:
        assert "Pocket ID" in str(exc)
    matched = find_for_oidc("", "paul@example.com", "")
    assert matched["username"] == "paul"
