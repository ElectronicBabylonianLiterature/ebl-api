from pathlib import Path

import attr
import pytest

from ebl.common.domain.scopes import Scope
from ebl.media.domain import MediaImportSource, MediaType
from ebl.media.infrastructure.manifest_outcomes import ManifestBlocked
from ebl.media.infrastructure.manifest_parsing import (
    media_id_for,
    parse_manifest,
)
from ebl.tests.media.factories import association, photo_media, stored_media
from ebl.tests.media.in_memory_media import InMemoryMediaRepository
from ebl.tests.media.manifest_import_helpers import SYSTEM, importer, item, write_image


def test_rerun_reports_the_existing_media_id(tmp_path: Path) -> None:
    existing = attr.evolve(
        photo_media(
            associations=(association(fragment_id="Msk.7222", is_primary=False),),
            import_source=MediaImportSource(SYSTEM, "p23/Msk.7222"),
        ),
        type=MediaType.COPY,
        authorized_scopes=(Scope.READ_ARNAUD_MEDIA,),
    )
    repository = InMemoryMediaRepository([stored_media(existing)])
    run, _, store = importer(tmp_path, repository)
    outcomes = run.run(parse_manifest({"system": SYSTEM, "items": [item()]}))
    assert [(o.outcome, o.media_id) for o in outcomes] == [
        ("conflicting", str(existing.id))
    ]
    assert "media id" in outcomes[0].reason
    assert store.written_originals == []


@pytest.mark.parametrize(
    "changes, difference",
    [
        ({"authorizedScopes": ["read:CAIC-fragments"]}, "authorized scopes"),
        ({"fragments": ["Msk.7223"]}, "fragment associations"),
        ({"type": "PHOTO"}, "type COPY"),
    ],
)
def test_existing_media_that_differs_is_conflicting(
    tmp_path: Path, changes: dict[str, object], difference: str
) -> None:
    write_image(tmp_path / "Msk.7222_p23.jpg")
    run, repository, _ = importer(tmp_path)
    run.run(parse_manifest({"system": SYSTEM, "items": [item()]}), dry_run=False)
    changed = parse_manifest({"system": SYSTEM, "items": [{**item(), **changes}]})
    rerun, _, store = importer(tmp_path, repository)
    with pytest.raises(ManifestBlocked) as raised:
        rerun.run(changed, dry_run=False)
    outcome = raised.value.outcomes[0]
    assert outcome.outcome == "conflicting"
    assert difference in outcome.reason
    assert store.written_originals == []


def test_existing_media_with_another_import_source_is_conflicting(
    tmp_path: Path,
) -> None:
    existing = attr.evolve(
        photo_media(
            associations=(association(fragment_id="Msk.7222", is_primary=False),),
            import_source=MediaImportSource("another-system", "p23/Msk.7222"),
        ),
        id=media_id_for(SYSTEM, "p23/Msk.7222"),
        type=MediaType.COPY,
        authorized_scopes=(Scope.READ_ARNAUD_MEDIA,),
    )
    repository = InMemoryMediaRepository([stored_media(existing)])
    run, _, store = importer(tmp_path, repository)
    outcomes = run.run(parse_manifest({"system": SYSTEM, "items": [item()]}))
    assert outcomes[0].outcome == "conflicting"
    assert outcomes[0].reason == "existing media differs in import source"
    assert store.written_originals == []


@pytest.mark.parametrize(
    "changes, difference",
    [
        (
            {"references": [{"id": "RN1001", "pages": "pl. 2"}]},
            "references (ids, pages or notes)",
        ),
        ({"caption": "Obverse"}, "caption"),
        ({"attribution": "Copy by D. Arnaud"}, "attribution"),
    ],
)
def test_changed_descriptive_metadata_is_reported_without_blocking(
    tmp_path: Path, changes: dict[str, object], difference: str
) -> None:
    write_image(tmp_path / "Msk.7222_p23.jpg")
    write_image(tmp_path / "Msk.7223_p24.jpg")
    run, repository, _ = importer(tmp_path)
    run.run(parse_manifest({"system": SYSTEM, "items": [item()]}), dry_run=False)
    second = item("p24/Msk.7223", ("Msk.7223",), file="Msk.7223_p24.jpg")
    changed = parse_manifest(
        {"system": SYSTEM, "items": [{**item(), **changes}, second]}
    )
    rerun, _, store = importer(tmp_path, repository)
    outcomes = rerun.run(changed, dry_run=False)
    assert [outcome.outcome for outcome in outcomes] == ["outdated", "created"]
    assert difference in outcomes[0].reason
    assert "create-only" in outcomes[0].reason
    assert len(store.written_originals) == 1
