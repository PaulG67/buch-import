from app.history import add_history, already_known, isbn_key, known_match, load_history, mark_known
from app.main import create_app


def test_history_file_with_bom_loads(tmp_path, monkeypatch):
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path))
    path = tmp_path / "history.json"
    path.write_bytes(b'\xef\xbb\xbf[{"guid":"abc","title":"Buch","isbn":"9783866801929","when":"2026-12-21T12:00:00+00:00"}]')
    rows = load_history()
    assert rows and rows[0]["guid"] == "abc"


def test_isbn10_matches_isbn13():
    assert isbn_key("3-86680-192-9") == isbn_key("9783866801929")


def test_known_match_by_isbn_and_title(tmp_path, monkeypatch):
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path))
    add_history(
        [
            {
                "guid": "old-guid",
                "title": "Autor - Titel",
                "booktitle": "Der Titel",
                "author": "Ada Autor",
                "isbn": "9783866801929",
                "category": "books",
                "when": "2026-12-21T12:00:00+00:00",
            }
        ]
    )
    by_isbn = known_match({"guid": "new-guid", "isbn": "3-86680-192-9", "title": "anderer Name"})
    assert by_isbn is not None
    by_title = known_match({"guid": "x", "booktitle": "Der Titel", "author": "Ada Autor"})
    assert by_title is not None
    unknown = known_match({"guid": "z", "booktitle": "Anderes Buch", "author": "Ada Autor"})
    assert unknown is None
    add_history(
        [
            {
                "guid": "music-guid",
                "title": "Daft Punk - Discovery",
                "artist": "Daft Punk",
                "album": "Discovery",
                "media": "music",
                "when": "2026-12-24T12:00:00+00:00",
            }
        ]
    )
    assert known_match({"guid": "other", "media": "music", "artist": "Daft Punk", "album": "Discovery"})
    assert known_match({"guid": "book-guid", "booktitle": "Discovery", "author": "Daft Punk"}) is None
    marked = mark_known({"guid": "new-guid", "isbn": "9783866801929", "title": "Neu"})
    assert marked["grabbed"] is True
    assert already_known([{"guid": "new-guid", "isbn": "9783866801929"}])
    add_history(
        [
            {
                "guid": "music-playlist",
                "title": "One More Time",
                "artist": "Daft Punk",
                "album": "Discovery",
                "media": "music",
                "playlist_id": "pl-2015",
                "playlist_name": "2015",
                "when": "2026-12-26T12:00:00+00:00",
            }
        ]
    )
    stored = load_history()[0]
    assert stored["playlist_name"] == "2015"
    assert stored["playlist_id"] == "pl-2015"


def test_grab_warns_before_repeat(tmp_path, monkeypatch):
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path))
    app = create_app()
    client = app.test_client()
    client.post("/setup", data={"username": "admin", "password": "geheim123"})
    add_history(
        [
            {
                "guid": "abc",
                "title": "Bekanntes Buch",
                "booktitle": "Bekanntes Buch",
                "author": "Autor",
                "isbn": "9783866801929",
                "when": "2026-12-21T12:00:00+00:00",
            }
        ]
    )
    warned = client.post(
        "/api/grab",
        json={"items": [{"guid": "neu", "title": "Bekanntes Buch", "isbn": "9783866801929", "nzb_url": "http://example"}]},
    )
    assert warned.status_code == 409
    data = warned.get_json()
    assert data["confirm"] is True
    assert data["already"]
