from app.main import create_app
from app.preview import parse_search_results, preview_query, rank_preview_items


SEARCH_HTML = """
<html><script>
var ytInitialData = {"contents":{"twoColumnSearchResultsRenderer":{"primaryContents":{"sectionListRenderer":{"contents":[{"itemSectionRenderer":{"contents":[
{"videoRenderer":{"videoId":"aaaaaaaaaaa","title":{"runs":[{"text":"Karaoke Discovery"}]},"ownerText":{"runs":[{"text":"Sing Along"}]}}},
{"videoRenderer":{"videoId":"bbbbbbbbbbb","title":{"runs":[{"text":"Daft Punk - Discovery (Full Album)"}]},"ownerText":{"runs":[{"text":"Daft Punk"}]}}},
{"videoRenderer":{"videoId":"ccccccccccc","title":{"runs":[{"text":"Random Mix"}]},"ownerText":{"runs":[{"text":"Someone"}]}}}
]}}]}}}}}};
</script></html>
"""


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


def test_music_preview_api(tmp_path, monkeypatch):
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path))
    app = create_app()
    client = app.test_client()
    client.post("/setup", data={"username": "admin", "password": "geheim123", "display_name": "Admin"})

    monkeypatch.setattr(
        "app.main.find_music_preview",
        lambda **_kwargs: {
            "query": "Daft Punk Discovery",
            "search_url": "https://www.youtube.com/results?search_query=Daft+Punk+Discovery",
            "items": [
                {
                    "id": "bbbbbbbbbbb",
                    "title": "Daft Punk - Discovery (Full Album)",
                    "channel": "Daft Punk",
                    "embed": "https://www.youtube-nocookie.com/embed/bbbbbbbbbbb?autoplay=1&rel=0",
                    "url": "https://www.youtube.com/watch?v=bbbbbbbbbbb",
                }
            ],
        },
    )
    response = client.get("/api/music/preview?artist=Daft+Punk&album=Discovery")
    assert response.status_code == 200
    data = response.get_json()
    assert data["items"][0]["id"] == "bbbbbbbbbbb"
    assert "youtube-nocookie.com/embed/" in data["items"][0]["embed"]
