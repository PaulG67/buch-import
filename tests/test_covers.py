from app.covers import (
    _slug_variants,
    _song_matches_query,
    lookup_music_album_for_track,
    lookup_music_cover,
    lookup_publication_cover,
    lookup_publication_info,
    names_match,
    parse_release_title,
    pick_shopify_image,
)


def test_parse_magazine_and_newspaper_titles():
    magazine = parse_release_title("Mach.mal.Pause.-.2026-12-22.GERMAN.MAGAZIN.ePaper-CALiBREATED")
    assert magazine["name"] == "Mach mal Pause"
    assert magazine["date"].isoformat() == "2026-12-22"

    paper = parse_release_title("taz.die.tageszeitung.-.2026-12-22.GERMAN.ZEITUNG.ePaper-CALiBREATED")
    assert paper["name"] == "taz die tageszeitung"
    assert paper["date"].isoformat() == "2026-12-22"
    newspaper = parse_release_title("Neue.Rhein.Zeitung.-.2026-12-22.GERMAN.ZEITUNG.ePaper-CALiBREATED")
    assert newspaper["name"] == "Neue Rhein Zeitung"

    monthly = parse_release_title("Lift.-.2027-01.GERMAN.MAGAZIN.ePaper-CALiBREATED")
    assert monthly["name"] == "Lift"
    assert monthly["year"] == "2027"
    assert monthly["month"] == "01"

    numbered = parse_release_title("Blinker.-.2027.-.Nr.001.GERMAN.MAGAZIN.ePaper-CALiBREATED")
    assert numbered["name"] == "Blinker"
    assert numbered["year"] == "2027"
    assert numbered["issue"] == "1"

    comic = parse_release_title("Die.Sennpuppe.(Fuchs.&.Hase).German.Comics")
    assert comic["name"] == "Die Sennpuppe"
    assert comic["comic"] is True
    ranged = parse_release_title("Die.kleine.Gruftschlampe.01-02.(NPE).German.Comics")
    assert ranged["name"] == "Die kleine Gruftschlampe"
    dashed = parse_release_title("Falk.–.Das.Schlangennest.(Comics.etc.).German.Comics")
    assert dashed["name"] == "Falk Das Schlangennest"


def test_names_match_requires_same_publication():
    assert names_match("Mach mal Pause", "Mach mal Pause")
    assert names_match("Freizeit Spass", "Freizeit Spass")
    assert names_match("Blinker", "Blinker")
    assert not names_match("Blinker", "Blinker Spezial")
    assert not names_match("Lift", "Manager Magazin")
    assert not names_match("taz die tageszeitung", "FuturZwei")


def test_pick_shopify_image_prefers_matching_issue_date():
    images = [
        {"src": "https://cdn.shopify.com/files/Freizeit-Spass-20261216011840.jpg"},
        {"src": "https://cdn.shopify.com/files/Freizeit-Spass-20261209123847.jpg"},
        {"src": "https://cdn.shopify.com/files/nopic_abc.jpg"},
    ]
    parsed = parse_release_title("Freizeit.Spass.-.2026-12-16.GERMAN.MAGAZIN.ePaper-CALiBREATED")
    assert pick_shopify_image(images, parsed).endswith("Freizeit-Spass-20261216011840.jpg")


def test_slug_variants_restore_common_umlauts():
    assert "goettinger-tageblatt" in _slug_variants("Gottinger Tageblatt")
    assert "bergische-morgenpost" in _slug_variants("Bergische Morgenpost")


def test_lookup_uses_shopify_handle(monkeypatch, tmp_path):
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path))

    def fake_json(url):
        if url.endswith("/products/mach-mal-pause.json"):
            return {
                "product": {
                    "title": "Mach mal Pause",
                    "images": [{"src": "https://cdn.shopify.com/files/Mach-mal-Pause-20261216120512.jpg"}],
                }
            }
        return {}

    monkeypatch.setattr("app.covers._get_json", fake_json)
    monkeypatch.setattr("app.covers._get_text", lambda url: "")
    monkeypatch.setattr("app.covers._get_page", lambda url: ("", url))
    monkeypatch.setattr("app.covers._url_is_image", lambda url: False)
    cover = lookup_publication_cover("Mach.mal.Pause.-.2026-12-22.GERMAN.MAGAZIN.ePaper-CALiBREATED")
    assert cover.endswith("Mach-mal-Pause-20261216120512.jpg")


def test_lookup_uses_united_kiosk_for_magazines(monkeypatch, tmp_path):
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path))
    html = """
    <title>Blinker als Abo und epaper bei United Kiosk</title>
    <img src="https://www.united-kiosk.de/coverg/blinker-00001-2027-2105905.jpg" />
    """
    monkeypatch.setattr("app.covers._get_page", lambda url: (html, url))
    monkeypatch.setattr("app.covers._get_json", lambda url: {})
    monkeypatch.setattr("app.covers._get_text", lambda url: "")
    monkeypatch.setattr("app.covers._url_is_image", lambda url: False)
    cover = lookup_publication_cover("Blinker.-.2027.-.Nr.001.GERMAN.MAGAZIN.ePaper-CALiBREATED")
    assert cover.endswith("blinker-00001-2027-2105905.jpg")


def test_lookup_uses_comics_org_for_comics(monkeypatch, tmp_path):
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path))

    def fake_json(url):
        if "/api/series/name/" in url:
            return {
                "results": [
                    {
                        "name": "Die Sennpuppe",
                        "language": "de",
                        "active_issues": ["https://www.comics.org/api/issue/1731719/"],
                        "issue_descriptors": [""],
                    }
                ]
            }
        if url.endswith("/api/issue/1731719/"):
            return {"cover": "https://files1.comics.org/img/gcd/covers_by_id/1339/w400/1339517.jpg"}
        return {}

    monkeypatch.setattr("app.covers._get_json", fake_json)
    monkeypatch.setattr("app.covers._get_text", lambda url: "")
    monkeypatch.setattr("app.covers._get_page", lambda url: ("", url))
    cover = lookup_publication_cover("Die.Sennpuppe.(Fuchs.&.Hase).German.Comics")
    assert cover.endswith("1339517.jpg")


def test_lookup_publication_info_reads_openlibrary(monkeypatch):
    def fake_json(url):
        if "/isbn/9783161484100.json" in url:
            return {
                "publishers": ["Beispiel Verlag"],
                "publish_date": "2024",
                "number_of_pages": 240,
                "works": [{"key": "/works/OL1W"}],
            }
        if url.endswith("/works/OL1W.json"):
            return {"description": {"value": "Ein Fall in Teststadt."}, "subjects": ["Krimi"], "authors": [{"author": {"key": "/authors/OL1A"}}]}
        if url.endswith("/authors/OL1A.json"):
            return {"name": "Ina Beispiel"}
        return {}

    monkeypatch.setattr("app.covers._get_json", fake_json)
    info = lookup_publication_info("Ina Beispiel - Ein Fall fuer Teststadt", "9783161484100")
    assert info["publisher"] == "Beispiel Verlag"
    assert info["pages"] == "240"
    assert info["description"] == "Ein Fall in Teststadt."
    assert info["authors"] == ["Ina Beispiel"]
    assert info["subjects"] == ["Krimi"]


def test_lookup_music_cover_uses_cover_art_archive(monkeypatch, tmp_path):
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr(
        "app.covers._musicbrainz_release",
        lambda artist, album, title: {"id": "rel-1", "title": album or title, "release-group": {"id": "grp-1"}},
    )
    monkeypatch.setattr("app.covers._url_is_image", lambda url: "front-500" in url)
    cover = lookup_music_cover("Daft Punk - Discovery", "Daft Punk", "Discovery")
    assert cover == "https://coverartarchive.org/release/rel-1/front-500"


def test_lookup_music_cover_uses_itunes_when_musicbrainz_misses(monkeypatch, tmp_path):
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr("app.covers._musicbrainz_cover", lambda *_args, **_kwargs: "")
    monkeypatch.setattr(
        "app.covers._get_json",
        lambda url: {
            "results": [
                {
                    "artistName": "Piano Covers",
                    "collectionName": "Taylor Swift - The Life of a Showgirl - Piano Covers",
                    "artworkUrl100": "https://example.test/piano/100x100bb.jpg",
                },
                {
                    "artistName": "Taylor Swift",
                    "collectionName": "The Life of a Showgirl: The Encore",
                    "artworkUrl100": "https://example.test/encore/100x100bb.jpg",
                },
            ]
        }
        if "itunes.apple.com" in url
        else {},
    )
    monkeypatch.setattr("app.covers._url_is_image", lambda url: "encore/600x600bb.jpg" in url)
    cover = lookup_music_cover(
        "Taylor Swift-The Life of a Showgirl  The Encore-WEB-2026-MyMom",
        "Taylor Swift",
        "The Life of a Showgirl The Encore",
    )
    assert cover == "https://example.test/encore/600x600bb.jpg"


def test_lookup_music_album_for_track_uses_itunes_when_musicbrainz_misses(monkeypatch):
    def fake_json(url):
        if "musicbrainz.org" in url:
            return {}
        if "itunes.apple.com" in url:
            return {
                "results": [
                    {
                        "artistName": "Piano Seasons",
                        "trackName": "Patient Zero (Piano Cover)",
                        "collectionName": "Patient Zero - EP",
                    },
                    {
                        "artistName": "Taylor Swift",
                        "trackName": "Patient Zero",
                        "collectionName": "The Life of a Showgirl: The Encore",
                    },
                ]
            }
        return {}

    monkeypatch.setattr("app.covers._get_json", fake_json)
    found = lookup_music_album_for_track(query="Taylor Swift Patient Zero")
    assert found["artist"] == "Taylor Swift"
    assert found["track"] == "Patient Zero"
    assert found["album"] == "The Life of a Showgirl: The Encore"
    assert found["source"] == "iTunes"


def test_lookup_music_album_for_track_ignores_other_patient_zero_artists(monkeypatch):
    def fake_json(url):
        if "musicbrainz.org" in url:
            return {
                "recordings": [
                    {
                        "title": "Patient Zero",
                        "artist-credit": [{"name": "Still Silent"}],
                        "releases": [{"title": "Sick World"}],
                    },
                    {
                        "title": "Taylor Swift",
                        "artist-credit": [{"name": "Austin Kyle"}],
                        "releases": [{"title": "Stuck In Your Head"}],
                    },
                    {
                        "title": "Patient Zero Escapism (Taylor Swift vs. RAYE)",
                        "artist-credit": [{"name": "Bruno P."}],
                        "releases": [{"title": "Bootie Mashup Top 10 October 2026"}],
                    },
                ]
            }
        if "itunes.apple.com" in url:
            return {
                "results": [
                    {
                        "artistName": "Aimee Mann",
                        "trackName": "Patient Zero",
                        "collectionName": "Mental Illness",
                    },
                    {
                        "artistName": "Taylor Swift",
                        "trackName": "Patient Zero",
                        "collectionName": "The Life of a Showgirl: The Encore",
                    },
                    {
                        "artistName": "Epic Symphonic Orchestra",
                        "trackName": "Patient Zero (Taylor Swift)",
                        "collectionName": "Patient Zero (Taylor Swift) - Single",
                    },
                ]
            }
        return {}

    monkeypatch.setattr("app.covers._get_json", fake_json)
    found = lookup_music_album_for_track(query="patient zero taylor")
    assert found["artist"] == "Taylor Swift"
    assert found["track"] == "Patient Zero"
    assert found["album"] == "The Life of a Showgirl: The Encore"
    assert found["albums"] == ["The Life of a Showgirl: The Encore"]
    assert found["source"] == "iTunes"

    found = lookup_music_album_for_track(query="Taylor Swift Patient Zero")
    assert found["artist"] == "Taylor Swift"
    assert found["album"] == "The Life of a Showgirl: The Encore"

    found = lookup_music_album_for_track(artist="Taylor", track="Patient Zero")
    assert found["artist"] == "Taylor Swift"
    assert found["album"] == "The Life of a Showgirl: The Encore"


def test_song_matches_query_allows_von_and_near_title_typo():
    artist = "Betty Booom & J Fitz"
    track = "Puttin' On the Ritz (Electro Swing Mix)"
    assert _song_matches_query("Puttin' On The Ritz (Electro Swing Mix)", artist, track)
    assert _song_matches_query(
        "puttin' on the ritz (electro swing mix) von betty booom & j fitz",
        artist,
        track,
    )
    assert _song_matches_query(
        "puttin' on the riz (electro swing mix) von betty booom & j fitz",
        artist,
        track,
    )
    assert not _song_matches_query("puttin' on the riz", artist, track)
    assert not _song_matches_query("patient zero taylor", "Still Silent", "Patient Zero")


def test_lookup_music_album_for_track_accepts_user_query_with_von_and_riz(monkeypatch):
    def fake_json(url):
        if "musicbrainz.org" in url:
            return {}
        if "itunes.apple.com" in url:
            return {
                "results": [
                    {
                        "artistName": "Betty Booom & J Fitz",
                        "trackName": "Puttin' On the Ritz (Electro Swing Mix)",
                        "collectionName": "Booombastic",
                    },
                    {
                        "artistName": "Postmodern Jukebox",
                        "trackName": "Puttin' On The Rizz",
                        "collectionName": "Puttin' On The Rizz",
                    },
                ]
            }
        return {}

    monkeypatch.setattr("app.covers._get_json", fake_json)
    found = lookup_music_album_for_track(
        query="puttin' on the riz (electro swing mix) von betty booom & j fitz"
    )
    assert found["artist"] == "Betty Booom & J Fitz"
    assert found["track"] == "Puttin' On the Ritz (Electro Swing Mix)"
    assert found["album"] == "Booombastic"
