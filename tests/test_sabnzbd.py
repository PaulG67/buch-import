import zipfile
from io import BytesIO

from app.sabnzbd import zip_nzbs


def test_zip_contains_all_nzbs():
    payload = zip_nzbs(
        [
            ("Buch Eins.nzb", b"<nzb></nzb>"),
            ("Buch Eins.nzb", b"<nzb>2</nzb>"),
        ]
    )
    with zipfile.ZipFile(BytesIO(payload)) as archive:
        names = archive.namelist()
    assert len(names) == 2
    assert all(name.endswith(".nzb") for name in names)
