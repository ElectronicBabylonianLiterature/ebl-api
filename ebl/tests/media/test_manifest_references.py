from pathlib import Path

from ebl.media.domain import MediaReference
from ebl.media.infrastructure.manifest_parsing import media_id_for, parse_manifest
from ebl.tests.media.manifest_import_helpers import SYSTEM, importer, item, write_image


def test_references_with_pages_and_notes(tmp_path: Path) -> None:
    write_image(tmp_path / "Msk.7222_p23.jpg")
    manifest = parse_manifest(
        {
            "system": SYSTEM,
            "items": [
                item(
                    references=[
                        {"id": "arnaud1985textes", "pages": "23", "notes": "copy"},
                        {"id": "rutz2013"},
                    ]
                )
            ],
        }
    )
    run, repository, _ = importer(tmp_path)
    run.run(manifest, dry_run=False)
    created = repository.find_by_id(media_id_for(SYSTEM, "p23/Msk.7222"))
    assert created is not None
    assert created.references == (
        MediaReference("arnaud1985textes", pages="23", notes="copy"),
        MediaReference("rutz2013"),
    )
