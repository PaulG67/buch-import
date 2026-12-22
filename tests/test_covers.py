from app.covers import _slug_variants, lookup_publication_cover, names_match, parse_release_title, pick_shopify_image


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
    monkeypatch.setattr("app.covers._url_is_image", lambda url: False)
    cover = lookup_publication_cover("Mach.mal.Pause.-.2026-12-22.GERMAN.MAGAZIN.ePaper-CALiBREATED")
    assert cover.endswith("Mach-mal-Pause-20261216120512.jpg")
