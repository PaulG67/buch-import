from pathlib import Path
import xml.etree.ElementTree as ET

from app.newznab import (
    allowed_cover_url,
    categories_for,
    detect_isbn,
    fetch_caps,
    languages_from_categories,
    parse_feed,
    parse_item,
    resolve_cover_url,
    search_books,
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
    assert seen[-1]["cat"] == "7120"
    assert seen[-1].get("isbn_13") == "9783161484100" or seen[-1].get("q") == "9783161484100"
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


def test_language_list_from_unlabeled_books():
    languages = languages_from_categories(
        [{"id": "7000", "name": "Books", "subcats": [{"id": "7020", "name": "Ebook"}]}]
    )
    ids = [item["id"] for item in languages]
    assert "en" in ids
    assert "all" in ids
