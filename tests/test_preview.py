from app.main import create_app
from app.preview import (
    album_tracks_from_lookup,
    parse_search_results,
    pick_apple_album,
    pick_apple_preview,
    preview_query,
    rank_preview_items,
    resolve_preview_target,
)


SEARCH_HTML = """
<html><script>
var ytInitialData = {"contents":{"twoColumnSearchResultsRenderer":{"primaryContents":{"sectionListRenderer":{"contents":[{"itemSectionRenderer":{"contents":[
{"videoRenderer":{"videoId":"aaaaaaaaaaa","title":{"runs":[{"text":"Karaoke Discovery"}]},"ownerText":{"runs":[{"text":"Sing Along"}]}}},
{"videoRenderer":{"videoId":"bbbbbbbbbbb","title":{"runs":[{"text":"Daft Punk - Discovery (Full Album)"}]},"ownerText":{"runs":[{"text":"Daft Punk"}]}}},
{"videoRenderer":{"videoId":"ccccccccccc","title":{"runs":[{"text":"Random Mix"}]},"ownerText":{"runs":[{"text":"Someone"}]}}}
]}}]}}}}}};
</script></html>
"""

APPLE_RESULTS = [
    {
        "kind": "song",
        "artistName": "Sub Zero Project",
        "collectionName": "Contagion",
        "trackName": "Patient Zero",
        "previewUrl": "https://audio-ssl.itunes.apple.com/itunes-assets/other.m4a",
        "collectionId": 1458556008,
        "trackId": 1458556009,
        "country": "CHE",
        "trackViewUrl": "https://music.apple.com/ch/album/patient-zero/1458556008?i=1458556009",
        "artworkUrl100": "https://is1-ssl.mzstatic.com/image/thumb/other/100x100bb.jpg",
    },
    {
        "kind": "song",
        "artistName": "Piano Seasons",
        "collectionName": "Patient Zero - EP",
        "trackName": "Patient Zero (Piano Cover)",
        "previewUrl": "https://audio-ssl.itunes.apple.com/itunes-assets/cover.m4a",
        "collectionId": 1,
        "trackId": 2,
        "country": "CHE",
        "trackViewUrl": "https://music.apple.com/ch/album/cover/1?i=2",
        "artworkUrl100": "https://is1-ssl.mzstatic.com/image/thumb/cover/100x100bb.jpg",
    },
    {
        "kind": "song",
        "artistName": "Taylor Swift",
        "collectionName": "The Life of a Showgirl: The Encore",
        "trackName": "Patient Zero",
        "previewUrl": "https://audio-ssl.itunes.apple.com/itunes-assets/patient-zero.m4a",
        "collectionId": 6814997249,
        "trackId": 6814997425,
        "country": "CHE",
        "trackViewUrl": "https://music.apple.com/ch/album/patient-zero/6814997249?i=6814997425",
        "artworkUrl100": "https://is1-ssl.mzstatic.com/image/thumb/swift/100x100bb.jpg",
        "collectionExplicitness": "explicit",
    },
]


def test_preview_query_prefers_artist_and_album():
    assert preview_query("Daft Punk - Discovery (2013)", "Daft Punk", "Discovery") == "Daft Punk Discovery"
    assert preview_query("", "Nina Beispiel", "", "Nachtlied") == "Nina Beispiel Nachtlied"
    assert preview_query("ABBA - The Visitors in DTS-HD- HRA ( OV )", "ABBA", "The Visitors in DTS HD HRA ( OV )") == "ABBA The Visitors"


def test_parse_and_rank_prefers_matching_artist():
    items = parse_search_results(SEARCH_HTML)
    assert [item["id"] for item in items] == ["aaaaaaaaaaa", "bbbbbbbbbbb", "ccccccccccc"]
    ranked = rank_preview_items(items, artist="Daft Punk", album="Discovery")
    assert ranked[0]["id"] == "bbbbbbbbbbb"
    assert ranked[0]["embed"].startswith("https://www.youtube-nocookie.com/embed/bbbbbbbbbbb")
    mixed = rank_preview_items(
        [
            {"id": "ddddddddddd", "title": "Discovery - Daft Punk Show Live", "channel": "Discovery - Daft Punk Show"},
            {"id": "eeeeeeeeeee", "title": "Daft Punk - Discovery (Full Album)", "channel": "DJ Diablo"},
        ],
        artist="Daft Punk",
        album="Discovery",
    )
    assert mixed[0]["id"] == "eeeeeeeeeee"
    album_hits = rank_preview_items(
        [
            {"id": "fffffffffff", "title": "ABBA - Head Over Heels (Video)", "channel": "ABBA"},
            {"id": "ggggggggggg", "title": "ABBA - The Visitors (Lyrics)", "channel": "lyrics4life"},
            {"id": "hhhhhhhhhhh", "title": "The Visitors", "channel": "ABBA - Topic"},
        ],
        artist="ABBA",
        album="The Visitors",
    )
    assert album_hits[0]["id"] in {"ggggggggggg", "hhhhhhhhhhh"}
    assert album_hits[-1]["id"] == "fffffffffff"
    namesake = rank_preview_items(
        [
            {"id": "iiiiiiiiiii", "title": "Digimon - Wir werden siegen", "channel": "Kontrollverlust"},
            {"id": "jjjjjjjjjjj", "title": "Kontrollverlust - Wir drehen auf Tour 2024 Live", "channel": "Zeit Für Anime"},
        ],
        artist="Kontrollverlust",
        album="Wir Drehen Auf Die Finale Form",
    )
    assert namesake[0]["id"] == "jjjjjjjjjjj"


def test_pick_apple_preview_matches_chosen_song():
    picked = pick_apple_preview(
        APPLE_RESULTS,
        artist="Taylor Swift",
        album="The Life of a Showgirl: The Encore",
        track="Patient Zero",
        query="Taylor Swift Patient Zero",
    )
    assert picked is not None
    assert picked["source"] == "apple"
    assert picked["title"] == "Patient Zero"
    assert picked["artist"] == "Taylor Swift"
    assert picked["preview_url"].endswith("patient-zero.m4a")
    assert picked["embed"] == "https://embed.music.apple.com/ch/album/6814997249?i=6814997425"
    assert "300x300bb" in picked["artwork"]


def test_pick_apple_preview_rejects_wrong_artist_and_covers():
    picked = pick_apple_preview(
        APPLE_RESULTS[:2],
        artist="Taylor Swift",
        track="Patient Zero",
        query="Taylor Swift Patient Zero",
    )
    assert picked is None


def test_music_preview_api(tmp_path, monkeypatch):
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path))
    app = create_app()
    client = app.test_client()
    client.post("/setup", data={"username": "admin", "password": "geheim123", "display_name": "Admin"})

    monkeypatch.setattr(
        "app.main.find_music_preview",
        lambda **_kwargs: {
            "source": "apple",
            "query": "Taylor Swift Patient Zero",
            "title": "Patient Zero",
            "artist": "Taylor Swift",
            "album": "The Life of a Showgirl: The Encore",
            "preview_url": "https://audio-ssl.itunes.apple.com/itunes-assets/patient-zero.m4a",
            "embed": "https://embed.music.apple.com/ch/album/6814997249?i=6814997425",
            "url": "https://music.apple.com/ch/album/patient-zero/6814997249?i=6814997425",
            "items": [],
        },
    )
    response = client.get("/api/music/preview?artist=Taylor+Swift&track=Patient+Zero")
    assert response.status_code == 200
    data = response.get_json()
    assert data["source"] == "apple"
    assert data["title"] == "Patient Zero"
    assert data["artist"] == "Taylor Swift"
    assert "itunes.apple.com" in data["preview_url"]


def test_resolve_preview_target_uses_album_when_track_missing():
    artist, album, track, inferred = resolve_preview_target(
        "Nina Sofie - Wellerman Sea Shanty (TikTok Classics Version)",
        "Nina Sofie",
        "Wellerman Sea Shanty (TikTok Classics Version)",
        "",
    )
    assert artist == "Nina Sofie"
    assert "Wellerman" in album
    assert "Wellerman" in track
    assert inferred is True
    _artist, _album, song, inferred_song = resolve_preview_target("", "Taylor Swift", "", "Patient Zero")
    assert song == "Patient Zero"
    assert inferred_song is False


def test_pick_apple_preview_from_album_title():
    picked = pick_apple_preview(
        [
            {
                "kind": "song",
                "artistName": "Conrad Oleak, Nina Sofie",
                "collectionName": "Wellerman Sea Shanty (TikTok Classics Version) - Single",
                "trackName": "Wellerman Sea Shanty (TikTok Classics Version)",
                "previewUrl": "https://audio-ssl.itunes.apple.com/itunes-assets/wellerman.m4a",
                "collectionId": 1636671911,
                "trackId": 1636671914,
                "country": "CHE",
                "trackViewUrl": "https://music.apple.com/ch/album/wellerman-sea-shanty-tiktok-classics-version/1636671911?i=1636671914",
                "artworkUrl100": "https://is1-ssl.mzstatic.com/image/thumb/wellerman/100x100bb.jpg",
            }
        ],
        artist="Nina Sofie",
        album="Wellerman Sea Shanty (TikTok Classics Version)",
        track="Wellerman Sea Shanty (TikTok Classics Version)",
        query="Nina Sofie Wellerman Sea Shanty (TikTok Classics Version)",
        strict_track=False,
    )
    assert picked is not None
    assert "Wellerman" in picked["title"]
    assert "Nina Sofie" in picked["artist"]


def test_music_preview_uses_album_when_track_missing(tmp_path, monkeypatch):
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path))
    app = create_app()
    client = app.test_client()
    client.post("/setup", data={"username": "admin", "password": "geheim123", "display_name": "Admin"})
    monkeypatch.setattr(
        "app.main.find_music_preview",
        lambda **kwargs: {
            "source": "apple",
            "query": "Nina Sofie Wellerman Sea Shanty",
            "title": "Wellerman Sea Shanty (TikTok Classics Version)",
            "artist": "Nina Sofie",
            "album": kwargs.get("album") or "",
            "preview_url": "https://audio-ssl.itunes.apple.com/itunes-assets/wellerman.m4a",
            "embed": "https://embed.music.apple.com/ch/album/1636671911?i=1636671914",
            "url": "https://music.apple.com/ch/album/wellerman/1636671911?i=1636671914",
            "items": [],
        },
    )
    response = client.get(
        "/api/music/preview?artist=Nina+Sofie&album=Wellerman+Sea+Shanty+(TikTok+Classics+Version)"
    )
    assert response.status_code == 200
    data = response.get_json()
    assert data["source"] == "apple"
    assert "Wellerman" in data["title"]


def test_pick_apple_album_prefers_matching_release():
    picked = pick_apple_album(
        [
            {
                "wrapperType": "collection",
                "artistName": "Daft Punk",
                "collectionName": "Homework",
                "collectionId": 1,
                "trackCount": 16,
            },
            {
                "wrapperType": "collection",
                "artistName": "Daft Punk",
                "collectionName": "Discovery",
                "collectionId": 697194953,
                "trackCount": 14,
            },
        ],
        artist="Daft Punk",
        album="Discovery",
        query="Daft Punk Discovery",
    )
    assert picked is not None
    assert picked["collectionId"] == 697194953


def test_album_tracks_from_lookup_lists_all_songs_and_highlights_search():
    collection, tracks = album_tracks_from_lookup(
        [
            {
                "wrapperType": "collection",
                "collectionName": "Discovery",
                "artistName": "Daft Punk",
                "collectionId": 697194953,
            },
            {
                "wrapperType": "track",
                "kind": "song",
                "trackName": "Aerodynamic",
                "artistName": "Daft Punk",
                "collectionId": 697194953,
                "trackId": 2,
                "trackNumber": 2,
                "discNumber": 1,
                "previewUrl": "https://audio-ssl.itunes.apple.com/itunes-assets/aerodynamic.m4a",
                "trackViewUrl": "https://music.apple.com/ch/album/aerodynamic/697194953?i=2",
                "country": "CHE",
            },
            {
                "wrapperType": "track",
                "kind": "song",
                "trackName": "One More Time",
                "artistName": "Daft Punk",
                "collectionId": 697194953,
                "trackId": 1,
                "trackNumber": 1,
                "discNumber": 1,
                "previewUrl": "https://audio-ssl.itunes.apple.com/itunes-assets/one-more-time.m4a",
                "trackViewUrl": "https://music.apple.com/ch/album/one-more-time/697194953?i=1",
                "country": "CHE",
            },
        ],
        highlight="One More Time",
        country="ch",
    )
    assert collection["collectionName"] == "Discovery"
    assert [item["title"] for item in tracks] == ["One More Time", "Aerodynamic"]
    assert tracks[0]["highlight"] is True
    assert tracks[1]["highlight"] is False
    assert tracks[0]["preview_url"].endswith("one-more-time.m4a")


def test_music_preview_album_api(tmp_path, monkeypatch):
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path))
    app = create_app()
    client = app.test_client()
    client.post("/setup", data={"username": "admin", "password": "geheim123", "display_name": "Admin"})
    monkeypatch.setattr(
        "app.main.find_music_preview",
        lambda **_kwargs: {
            "source": "apple",
            "kind": "album",
            "title": "Discovery",
            "artist": "Daft Punk",
            "album": "Discovery",
            "selected": 0,
            "tracks": [
                {"number": 1, "title": "One More Time", "preview_url": "https://audio-ssl.itunes.apple.com/itunes-assets/one-more-time.m4a"},
                {"number": 2, "title": "Aerodynamic", "preview_url": "https://audio-ssl.itunes.apple.com/itunes-assets/aerodynamic.m4a"},
            ],
        },
    )
    response = client.get("/api/music/preview?artist=Daft+Punk&album=Discovery")
    assert response.status_code == 200
    data = response.get_json()
    assert data["kind"] == "album"
    assert [item["title"] for item in data["tracks"]] == ["One More Time", "Aerodynamic"]
