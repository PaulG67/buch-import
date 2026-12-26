from pathlib import Path
import xml.etree.ElementTree as ET

from app.newznab import (
    allowed_cover_url,
    artist_search_names,
    categories_for,
    detect_isbn,
    fetch_caps,
    languages_from_categories,
    fetch_item_details,
    parse_feed,
    parse_item,
    parse_music_release,
    primary_music_artist,
    resolve_cover_url,
    search_books,
    music_item_is_single,
    music_results_match,
    prefer_song_releases,
    search_music,
    sort_items,
)

FIXTURES = Path(__file__).parent / "fixtures"


def test_detect_isbn():
    assert detect_isbn("978-3-16-148410-0") == "9783161484100"
    assert detect_isbn("316148410X") == "316148410X"
    assert detect_isbn("Ina Beispiel") == ""


def test_caps_languages_and_german_ebooks(monkeypatch):
    xml = (FIXTURES / "caps.xml").read_bytes()

    def fake_xml(url, params):
        return ET.fromstring(xml)

    monkeypatch.setattr("app.newznab._get_xml", fake_xml)
    caps = fetch_caps("https://treasure-maps.com")
    langs = {item["id"] for item in caps["languages"]}
    assert {"all", "de", "en", "fr"} <= langs
    assert categories_for(caps, "de", "ebook") == ["7120"]
    assert categories_for(caps, "fr", "ebook") == ["7320"]
    assert categories_for(caps, "en", "ebook") == ["7020"]
    assert "7100" in categories_for(caps, "de", "all")


def test_parse_and_sort_books():
    root = ET.parse(FIXTURES / "books.xml").getroot()
    parsed = parse_feed(root)
    assert parsed["total"] == 2
    assert parsed["items"][0]["pubdate"]
    listed = sort_items(parsed["items"], "listed")
    assert listed[0]["guid"] == "guid-new"
    published = sort_items(parsed["items"], "published")
    assert published[0]["guid"] == "guid-old"


def test_search_uses_isbn_and_german_category(monkeypatch):
    caps_xml = ET.fromstring((FIXTURES / "caps.xml").read_bytes())
    books_xml = ET.fromstring((FIXTURES / "books.xml").read_bytes())
    seen = []

    def fake_xml(url, params):
        seen.append(params)
        if params.get("t") == "caps":
            return caps_xml
        return books_xml

    monkeypatch.setattr("app.newznab._get_xml", fake_xml)
    caps = fetch_caps("http://indexer.test", "key")
    result = search_books(
        "http://indexer.test",
        "key",
        caps,
        query="978-3-16-148410-0",
        language="de",
        kind="ebook",
        sort="listed",
    )
    assert result["isbn"] == "9783161484100"
    book_calls = [params for params in seen if params.get("t") == "book"]
    assert book_calls
    assert book_calls[0]["cat"] == "7120"
    assert book_calls[0].get("isbn_13") == "9783161484100" or book_calls[0].get("q") == "9783161484100"
    assert result["items"][0]["guid"] == "guid-new"


def test_cover_urls_from_cdn_and_relative_paths():
    assert resolve_cover_url("//picbit.io/cover.jpg", "https://treasure-maps.com") == "https://picbit.io/cover.jpg"
    assert resolve_cover_url("/covers/book.jpg", "https://treasure-maps.com") == "https://treasure-maps.com/covers/book.jpg"
    assert allowed_cover_url("https://cdn.treasure-maps.com/covers/book.jpg", "https://treasure-maps.com")
    assert allowed_cover_url("https://picbit.io/cover.jpg", "https://treasure-maps.com")
    assert allowed_cover_url("https://i.imgur.com/abc.jpg", "https://treasure-maps.com")
    assert not allowed_cover_url("http://192.168.1.20/secret.jpg", "https://treasure-maps.com")
    xml = """
    <item xmlns:newznab="http://www.newznab.com/DTD/2010/feeds/attributes/">
      <title>Test</title>
      <description><![CDATA[<img src="https://picbit.io/from-desc.jpg" />]]></description>
      <newznab:attr name="coverurl" value="https://i.imgur.com/from-attr.jpg"/>
    </item>
    """
    item = parse_item(ET.fromstring(xml))
    assert item["cover"] == "https://i.imgur.com/from-attr.jpg"


def test_magazine_and_comic_covers_from_indexer_fields():
    magazine = parse_item(ET.fromstring("""
    <item xmlns:newznab="http://www.newznab.com/DTD/2010/feeds/attributes/" xmlns:media="http://search.yahoo.com/mrss/">
      <title>Magazin 12 German</title>
      <description><![CDATA[Cover: <img src="https://cdn.treasure-maps.com/covers/mag.jpg" />]]></description>
      <newznab:attr name="poster" value="poster@usenet"/>
    </item>
    """))
    comic = parse_item(ET.fromstring("""
    <item xmlns:newznab="http://www.newznab.com/DTD/2010/feeds/attributes/" xmlns:media="http://search.yahoo.com/mrss/">
      <title>Comic 01 German</title>
      <media:thumbnail url="https://picbit.io/comic.jpg"/>
      <newznab:attr name="poster" value="poster@usenet"/>
    </item>
    """))
    nested = parse_item(ET.fromstring("""
    <item>
      <title>Comic 02</title>
      <description><img src="https://i.imgur.com/nested.jpg"/></description>
    </item>
    """))
    assert magazine["cover"] == "https://cdn.treasure-maps.com/covers/mag.jpg"
    assert comic["cover"] == "https://picbit.io/comic.jpg"
    assert nested["cover"] == "https://i.imgur.com/nested.jpg"
    assert magazine["description"] == "Cover:"
    assert resolve_cover_url("poster@usenet", "https://treasure-maps.com") == ""


def test_fetch_item_details_reads_description(monkeypatch):
    xml = ET.fromstring("""
    <rss version="2.0" xmlns:newznab="http://www.newznab.com/DTD/2010/feeds/attributes/">
      <channel>
        <item>
          <title>Ina Beispiel - Ein Fall fuer Teststadt</title>
          <guid>guid-new</guid>
          <description><![CDATA[<p>Ein ruhiger Fall in Teststadt.</p>]]></description>
          <newznab:attr name="author" value="Ina Beispiel"/>
          <newznab:attr name="isbn" value="9783161484100"/>
        </item>
      </channel>
    </rss>
    """)

    monkeypatch.setattr("app.newznab._get_xml", lambda url, params: xml)
    item = fetch_item_details("https://treasure-maps.com", "key", "guid-new")
    assert item["author"] == "Ina Beispiel"
    assert item["isbn"] == "9783161484100"
    assert item["description"] == "Ein ruhiger Fall in Teststadt."
    assert "nzb_url" not in item


def test_fetch_item_details_uses_id_from_details_url(monkeypatch):
    seen = {}
    xml = ET.fromstring("""
    <rss version="2.0">
      <channel>
        <item>
          <title>Test</title>
          <guid>https://treasure-maps.com/details/abc123</guid>
          <description>Kurz</description>
        </item>
      </channel>
    </rss>
    """)

    def fake_xml(url, params):
        seen.update(params)
        return xml

    monkeypatch.setattr("app.newznab._get_xml", fake_xml)
    item = fetch_item_details("https://treasure-maps.com", "key", "https://treasure-maps.com/details/abc123")
    assert seen["id"] == "abc123"
    assert item["description"] == "Kurz"


def test_magazine_search_uses_search_covers_when_book_search_has_none(monkeypatch):
    caps_xml = ET.fromstring((FIXTURES / "caps.xml").read_bytes())
    empty_cover = ET.fromstring("""
    <rss version="2.0" xmlns:newznab="http://www.newznab.com/DTD/2010/feeds/attributes/">
      <channel>
        <item>
          <title>Magazin 12 German</title>
          <guid>guid-mag</guid>
          <newznab:attr name="category" value="7110"/>
          <newznab:attr name="poster" value="poster@usenet"/>
          <newznab:attr name="language" value="German"/>
        </item>
      </channel>
    </rss>
    """)
    with_cover = ET.fromstring("""
    <rss version="2.0" xmlns:newznab="http://www.newznab.com/DTD/2010/feeds/attributes/">
      <channel>
        <item>
          <title>Magazin 12 German</title>
          <guid>guid-mag</guid>
          <newznab:attr name="category" value="7110"/>
          <newznab:attr name="coverurl" value="https://cdn.treasure-maps.com/covers/mag.jpg"/>
          <newznab:attr name="language" value="German"/>
        </item>
      </channel>
    </rss>
    """)

    def fake_xml(url, params):
        if params.get("t") == "caps":
            return caps_xml
        if params.get("t") == "search":
            return with_cover
        return empty_cover

    monkeypatch.setattr("app.newznab._get_xml", fake_xml)
    caps = fetch_caps("https://treasure-maps.com", "key")
    result = search_books(
        "https://treasure-maps.com",
        "key",
        caps,
        query="",
        language="de",
        kind="mags",
        sort="listed",
    )
    assert result["items"][0]["cover"] == "https://cdn.treasure-maps.com/covers/mag.jpg"


def test_search_books_does_not_wait_for_details_covers(monkeypatch):
    caps_xml = ET.fromstring((FIXTURES / "caps.xml").read_bytes())
    books_xml = ET.fromstring((FIXTURES / "books.xml").read_bytes())
    seen = []

    def fake_xml(url, params):
        seen.append(params.get("t"))
        if params.get("t") == "caps":
            return caps_xml
        return books_xml

    monkeypatch.setattr("app.newznab._get_xml", fake_xml)
    caps = fetch_caps("https://treasure-maps.com", "key")
    result = search_books(
        "https://treasure-maps.com",
        "key",
        caps,
        query="",
        language="de",
        kind="ebook",
        sort="listed",
    )
    assert result["items"]
    assert "details" not in seen


def test_parse_music_release_reads_artist_album_and_year():
    parsed = parse_music_release("Daft Punk - Random Access Memories (2013) FLAC")
    assert parsed["artist"] == "Daft Punk"
    assert parsed["album"] == "Random Access Memories"
    assert parsed["year"] == "2013"
    single = parse_music_release("Daft Punk - Aerodynamic SINGLE WEB FLAC")
    assert single["track"] == "Aerodynamic"
    assert music_item_is_single(
        {"title": "Daft Punk - Aerodynamic SINGLE WEB FLAC", "artist": "Daft Punk", "album": "Aerodynamic", "track": "Aerodynamic"},
        "Aerodynamic",
    )
    assert not music_item_is_single(
        {"title": "Daft Punk - Discovery WEB FLAC", "artist": "Daft Punk", "album": "Discovery"},
        "Aerodynamic",
    )
    picked, kind = prefer_song_releases(
        [
            {"title": "Daft Punk - Discovery WEB FLAC", "artist": "Daft Punk", "album": "Discovery"},
            {"title": "Daft Punk - Aerodynamic SINGLE WEB FLAC", "artist": "Daft Punk", "album": "Aerodynamic", "track": "Aerodynamic"},
        ],
        "Aerodynamic",
    )
    assert kind == "single"
    assert len(picked) == 1
    assert picked[0]["album"] == "Aerodynamic"
    dotted = parse_music_release("DaftPunk-Discovery-WEB-FLAC")
    assert dotted["artist"] == "DaftPunk"
    assert dotted["album"] == "Discovery"
    scene = parse_music_release("VA.-.Serious.Beats.Sampler-(SB018)-Vinyl-2010-HB")
    assert scene["artist"] == "VA"
    assert scene["album"] == "Serious Beats Sampler"
    flac = parse_music_release("VA.-.Atmosfera.Cocktail.Lounge.(La.Magia.dell'Aperitivo.Italiano).(2026).[FLAC].(16bit-44.1kHz)")
    assert "[]" not in flac["album"]
    assert "FLAC" not in flac["album"]
    assert "kHz" not in flac["album"]
    assert "44" not in flac["album"]
    assert flac["album"].startswith("Atmosfera Cocktail Lounge")


def test_music_search_uses_fields_and_skips_audiobooks(monkeypatch):
    caps_xml = ET.fromstring((FIXTURES / "caps.xml").read_bytes())
    music_xml = ET.fromstring((FIXTURES / "music.xml").read_bytes())
    seen = []

    def fake_xml(url, params):
        seen.append(params)
        if params.get("t") == "caps":
            return caps_xml
        return music_xml

    monkeypatch.setattr("app.newznab._get_xml", fake_xml)
    caps = fetch_caps("https://treasure-maps.com", "key")
    assert caps["music_search"] is True
    assert "3010" in (caps["music_categories"][0]["subcats"][0]["id"],)
    result = search_music(
        "https://treasure-maps.com",
        "key",
        caps,
        artist="Daft Punk",
        album="Discovery",
        genre="Electronic",
        audio_format="lossless",
    )
    music_calls = [params for params in seen if params.get("t") == "music"]
    assert music_calls
    assert music_calls[0]["artist"] == "Daft Punk"
    assert music_calls[0]["album"] == "Discovery"
    assert music_calls[0]["genre"] == "Electronic"
    assert music_calls[0]["cat"] == "3040"
    titles = [item["title"] for item in result["items"]]
    assert "Ein Hoerbuch Beispiel" not in titles
    assert result["items"][0]["artist"] == "Daft Punk"
    assert result["items"][0]["album"].startswith("Random Access Memories")
    assert result["items"][0]["media"] == "music"


def test_latest_music_uses_music_feed(monkeypatch):
    caps_xml = ET.fromstring((FIXTURES / "caps.xml").read_bytes())
    music_xml = ET.fromstring((FIXTURES / "music.xml").read_bytes())
    seen = []

    def fake_xml(url, params):
        seen.append(params)
        if params.get("t") == "caps":
            return caps_xml
        return music_xml

    monkeypatch.setattr("app.newznab._get_xml", fake_xml)
    caps = fetch_caps("https://treasure-maps.com", "key")
    result = search_music("https://treasure-maps.com", "key", caps, audio_format="all")
    latest = [params for params in seen if params.get("t") == "music"]
    assert latest
    assert "3030" not in latest[0]["cat"]
    assert "3010" in latest[0]["cat"]
    assert "3040" in latest[0]["cat"]
    assert all(item["media"] == "music" for item in result["items"])


def test_music_results_match_requires_artist_and_track():
    items = [{"title": "Offish-Patient Zero EP", "artist": "Offish", "album": "Patient Zero EP"}]
    assert music_results_match(items, query="Patient Zero")
    assert not music_results_match(items, query="Taylor Swift Patient Zero")
    assert not music_results_match(items, query="patient zero taylor")
    assert not music_results_match([], query="Taylor Swift Patient Zero")
    album = [{"title": "Taylor Swift-The Life of a Showgirl The Encore", "artist": "Taylor Swift", "album": "The Life of a Showgirl The Encore"}]
    assert music_results_match(album, artist="Taylor Swift", album="The Life of a Showgirl: The Encore")
    assert music_results_match(
        [{"title": "Betty Booom-Booombastic", "artist": "Betty Booom", "album": "Booombastic"}],
        artist="Betty Booom & J Fitz",
        album="Booombastic",
    )
    assert music_results_match(
        [{"title": "Taco-Puttin On The Ritz", "artist": "Taco", "album": "Puttin On The Ritz"}],
        query="puttin on the ritz von taco",
    )


def test_artist_search_names_keeps_main_artist():
    assert artist_search_names("Betty Booom & J Fitz") == ["Betty Booom & J Fitz", "Betty Booom"]
    assert artist_search_names("Betty Booom, J Fitz") == ["Betty Booom, J Fitz", "Betty Booom"]
    assert primary_music_artist("Betty Booom & J Fitz") == "Betty Booom"
    assert primary_music_artist("Earth, Wind & Fire") == "Earth, Wind"


def test_music_search_retries_main_artist(monkeypatch):
    caps_xml = ET.fromstring((FIXTURES / "caps.xml").read_bytes())
    music_xml = ET.fromstring((FIXTURES / "music.xml").read_bytes())
    seen = []

    def fake_xml(url, params):
        seen.append(params)
        if params.get("t") == "caps":
            return caps_xml
        if params.get("artist") == "Betty Booom & J Fitz" or "J Fitz" in (params.get("q") or ""):
            return ET.fromstring("<rss><channel></channel></rss>")
        return music_xml

    monkeypatch.setattr("app.newznab._get_xml", fake_xml)
    caps = fetch_caps("https://treasure-maps.com", "key")
    result = search_music(
        "https://treasure-maps.com",
        "key",
        caps,
        artist="Betty Booom & J Fitz",
        album="Booombastic",
    )
    artists = [params.get("artist") for params in seen if params.get("t") == "music"]
    assert "Betty Booom & J Fitz" in artists
    assert "Betty Booom" in artists
    assert result["items"]


def test_language_list_from_unlabeled_books():
    languages = languages_from_categories(
        [{"id": "7000", "name": "Books", "subcats": [{"id": "7020", "name": "Ebook"}]}]
    )
    ids = [item["id"] for item in languages]
    assert "en" in ids
    assert "all" in ids
