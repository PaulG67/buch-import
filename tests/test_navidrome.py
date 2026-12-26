import json

from app.navidrome import (
    NavidromeError,
    add_song_to_playlist,
    best_song,
    find_song,
    get_playlists,
    ping,
    rest_url,
)


def test_rest_url_adds_subsonic_path():
    assert rest_url("http://192.168.1.10:4533", "ping") == "http://192.168.1.10:4533/rest/ping.view"
    assert rest_url("http://192.168.1.10:4533/rest", "getPlaylists") == "http://192.168.1.10:4533/rest/getPlaylists.view"


def test_best_song_keeps_only_the_chosen_title():
    songs = [
        {"id": "1", "title": "One More Time", "artist": "Daft Punk", "album": "Discovery"},
        {"id": "2", "title": "Digital Love", "artist": "Daft Punk", "album": "Discovery"},
        {"id": "3", "title": "One More Time", "artist": "Other Band", "album": "Hits"},
    ]
    found = best_song(songs, "One More Time", "Daft Punk", "Discovery")
    assert found["id"] == "1"
    assert best_song(songs, "Aerodynamic", "Daft Punk", "Discovery") is None


def test_get_playlists_accepts_single_playlist(monkeypatch):
    def fake_call(_url, _user, _password, method, params=None):
        assert method == "getPlaylists"
        return {"playlists": {"playlist": {"id": "p1", "name": "Abend", "songCount": 4, "owner": "paul"}}}

    monkeypatch.setattr("app.navidrome._call", fake_call)
    items = get_playlists("http://navidrome.local", "paul", "secret")
    assert items == [{"id": "p1", "name": "Abend", "song_count": 4, "owner": "paul"}]


def test_find_song_rejects_album_without_matching_track(monkeypatch):
    def fake_call(_url, _user, _password, method, params=None):
        assert method in {"search3", "search2"}
        return {
            "searchResult3": {
                "song": [
                    {"id": "a", "title": "Aerodynamic", "artist": "Daft Punk", "album": "Discovery"},
                    {"id": "b", "title": "Digital Love", "artist": "Daft Punk", "album": "Discovery"},
                ]
            }
        }

    monkeypatch.setattr("app.navidrome._call", fake_call)
    try:
        find_song("http://navidrome.local", "paul", "secret", "One More Time", "Daft Punk", "Discovery")
        raise AssertionError("expected NavidromeError")
    except NavidromeError as exc:
        assert "nicht vorhanden" in str(exc)


def test_add_song_to_existing_playlist_sends_only_one_song(monkeypatch):
    calls = []

    def fake_call(_url, _user, _password, method, params=None):
        calls.append((method, dict(params or {})))
        if method == "search3":
            return {
                "searchResult3": {
                    "song": [
                        {"id": "song-1", "title": "One More Time", "artist": "Daft Punk", "album": "Discovery"},
                        {"id": "song-2", "title": "Digital Love", "artist": "Daft Punk", "album": "Discovery"},
                    ]
                }
            }
        if method == "updatePlaylist":
            return {}
        if method == "getPlaylists":
            return {"playlists": {"playlist": [{"id": "pl-1", "name": "Favoriten", "songCount": 2}]}}
        raise AssertionError(method)

    monkeypatch.setattr("app.navidrome._call", fake_call)
    result = add_song_to_playlist(
        "http://navidrome.local",
        "paul",
        "secret",
        title="One More Time",
        artist="Daft Punk",
        album="Discovery",
        playlist_id="pl-1",
    )
    assert result["ok"] is True
    assert result["song"]["id"] == "song-1"
    updates = [params for method, params in calls if method == "updatePlaylist"]
    assert updates == [{"playlistId": "pl-1", "songIdToAdd": "song-1"}]
    assert all(params.get("songIdToAdd") != "song-2" for _method, params in calls)


def test_create_playlist_adds_only_the_chosen_song(monkeypatch):
    calls = []

    def fake_call(_url, _user, _password, method, params=None):
        calls.append((method, dict(params or {})))
        if method == "search3":
            return {
                "searchResult3": {
                    "song": {"id": "song-9", "title": "Nightcall", "artist": "Kavinsky", "album": "OutRun"}
                }
            }
        if method == "createPlaylist":
            return {"playlist": {"id": "new-1", "name": "Nachtfahrt"}}
        if method == "getPlaylist":
            return {"playlist": {"id": "new-1", "entry": [{"id": "song-9", "title": "Nightcall"}]}}
        raise AssertionError(method)

    monkeypatch.setattr("app.navidrome._call", fake_call)
    result = add_song_to_playlist(
        "http://navidrome.local",
        "paul",
        "secret",
        title="Nightcall",
        artist="Kavinsky",
        playlist_name="Nachtfahrt",
    )
    assert result["created"] is True
    assert result["playlist_id"] == "new-1"
    created = [params for method, params in calls if method == "createPlaylist"]
    assert created == [{"name": "Nachtfahrt", "songId": "song-9"}]


def test_ping_reads_server_version(monkeypatch):
    def fake_open(request):
        assert "/rest/ping.view?" in request.full_url
        assert "t=" in request.full_url
        assert "secret" not in request.full_url
        payload = {"subsonic-response": {"status": "ok", "version": "1.16.1", "type": "navidrome", "serverVersion": "0.54.5"}}
        return json.dumps(payload).encode("utf-8")

    monkeypatch.setattr("app.navidrome._open", fake_open)
    result = ping("http://navidrome.local:4533", "paul", "secret")
    assert result["ok"] is True
    assert result["version"] == "0.54.5"
