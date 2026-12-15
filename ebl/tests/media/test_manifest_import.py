import io
from pathlib import Path
from typing import Iterable, Optional

import pytest
from PIL import Image

from ebl.common.domain.scopes import Scope
import attr

from ebl.media.domain import MediaImportSource, MediaType
from ebl.media.infrastructure.manifest_import import ManifestImport
from ebl.media.infrastructure.manifest_outcomes import ManifestBlocked, summary
from ebl.media.infrastructure.manifest_parsing import (
    ManifestError,
    media_id_for,
    parse_manifest,
)
from ebl.tests.media.factories import association, photo_media, stored_media
from ebl.tests.media.in_memory_media import (
    InMemoryMediaRepository,
    InMemoryRepresentationStore,
)
from ebl.transliteration.domain.museum_number import MuseumNumber

SYSTEM = "arnaud-emar-vi-copies"


def write_image(
    path: Path, size: tuple[int, int] = (400, 300), mode: str = "L", fmt: str = "JPEG"
) -> None:
    buffer = io.BytesIO()
    Image.new(mode, size, 255).save(buffer, format=fmt)
    path.write_bytes(buffer.getvalue())


def item(
    file_id: str = "p23/Msk.7222",
    fragments: Iterable[str] = ("Msk.7222",),
    **kwargs: object,
) -> dict[str, object]:
    return {
        "file": kwargs.pop("file", "Msk.7222_p23.jpg"),
        "fileId": file_id,
        "type": "COPY",
        "fragments": list(fragments),
        "caption": "Copy: Emar 6/1, p. 23",
        "attribution": "D. Arnaud",
        "references": [{"id": "arnaud1985textes"}],
        "authorizedScopes": ["read:ARNAUD-media"],
        **kwargs,
    }


def importer(
    images: Path,
    repository: Optional[InMemoryMediaRepository] = None,
    missing: Iterable[str] = (),
    missing_refs: Iterable[str] = (),
    pending: Iterable[str] = (),
) -> tuple[ManifestImport, InMemoryMediaRepository, InMemoryRepresentationStore]:
    repository = repository or InMemoryMediaRepository()
    store = InMemoryRepresentationStore()
    missing_fragments = set(missing)
    missing_references = set(missing_refs)
    pending_ids = set(pending)
    return (
        ManifestImport(
            repository,
            store,
            images,
            missing_fragments=lambda numbers: {
                number for number in numbers if str(number) in missing_fragments
            },
            missing_references=lambda ids: set(ids) & missing_references,
            pending_deletion=lambda media_id, _: str(media_id) in pending_ids,
        ),
        repository,
        store,
    )


def test_parse_manifest() -> None:
    manifest = parse_manifest({"system": SYSTEM, "items": [item()]})
    parsed = manifest.items[0]
    assert manifest.system == SYSTEM
    assert parsed.media_type is MediaType.COPY
    assert parsed.fragments == [MuseumNumber.of("Msk.7222")]
    assert parsed.authorized_scopes == [Scope.READ_ARNAUD_MEDIA]


@pytest.mark.parametrize(
    "document",
    [
        {"items": [item()]},
        {"system": SYSTEM, "items": []},
        {"system": SYSTEM, "items": [item(), item()]},
        {"system": SYSTEM, "items": [item(fragments=("Msk.7222", "Msk.7222"))]},
        {"system": SYSTEM, "items": [item(authorizedScopes=["read:NOPE-media"])]},
        {"system": SYSTEM, "items": [item(authorizedScopes="read:ARNAUD-media")]},
        {"system": SYSTEM, "items": [{"fileId": "x", "fragments": ["Msk.1"]}]},
        {"system": SYSTEM, "items": [item(fragments=())]},
        {"system": SYSTEM, "items": [item(fileId="")]},
        {"system": SYSTEM, "items": [item(authorizedScopes=[])]},
        {"system": SYSTEM, "items": ["not an object"]},
        {"system": SYSTEM, "items": [item(references=[{"pages": "23"}])]},
        {"system": SYSTEM, "items": [item(references=[{"id": "x", "pages": ""}])]},
        {"system": SYSTEM, "items": [item(references=[42])]},
        {"system": SYSTEM, "items": [item(references="arnaud1985textes")]},
        {"system": SYSTEM, "items": [item(references=["arnaud1985textes"])]},
        {"system": SYSTEM, "items": [item(authorizedScopes=["read:ARNAUD"])]},
        {"system": SYSTEM, "items": [item(fileId="p23\nMsk.7222")]},
        {"system": "a\nb", "items": [item()]},
        {"system": SYSTEM, "items": [item(type="DRAWING")]},
        ["not", "an", "object"],
    ],
)
def test_parse_manifest_rejects_invalid_documents(document: object) -> None:
    with pytest.raises(ManifestError):
        parse_manifest(document)


def test_dry_run_writes_nothing(tmp_path: Path) -> None:
    write_image(tmp_path / "Msk.7222_p23.jpg")
    run, repository, store = importer(tmp_path)
    outcomes = run.run(parse_manifest({"system": SYSTEM, "items": [item()]}))
    assert [outcome.outcome for outcome in outcomes] == ["would-create"]
    assert not repository.find_by_fragment(MuseumNumber.of("Msk.7222"))
    assert store.written_originals == []


def test_apply_creates_restricted_copy_with_previews(tmp_path: Path) -> None:
    write_image(tmp_path / "Msk.7222_p23.jpg")
    write_image(tmp_path / "Msk.7223_p24.png", fmt="PNG")
    manifest = parse_manifest(
        {
            "system": SYSTEM,
            "items": [
                item(),
                item(
                    "p24/Msk.7223",
                    ("Msk.7223", "Msk.7223.A"),
                    file="Msk.7223_p24.png",
                ),
            ],
        }
    )
    run, repository, store = importer(tmp_path)
    outcomes = run.run(manifest, dry_run=False)

    assert summary(outcomes) == {"created": 2}
    created = repository.find_by_id(media_id_for(SYSTEM, "p24/Msk.7223"))
    assert created is not None
    assert created.type is MediaType.COPY
    assert created.authorized_scopes == (Scope.READ_ARNAUD_MEDIA,)
    assert [str(a.fragment_id) for a in created.associations] == [
        "Msk.7223",
        "Msk.7223.A",
    ]
    assert all(not a.is_primary for a in created.associations)
    assert created.representations.display is not None
    assert len(created.representations.thumbnails) == 3
    assert created.original_filename == "Msk.7223_p24.png"
    assert [r.bibliography_id for r in created.references] == ["arnaud1985textes"]


def test_rerun_skips_imported_items(tmp_path: Path) -> None:
    write_image(tmp_path / "Msk.7222_p23.jpg")
    manifest = parse_manifest({"system": SYSTEM, "items": [item()]})
    run, repository, _ = importer(tmp_path)
    run.run(manifest, dry_run=False)
    rerun, _, store = importer(tmp_path, repository)
    assert summary(rerun.run(manifest, dry_run=False)) == {"already-present": 1}
    assert store.written_originals == []


def test_copies_are_ordered_after_existing_media(tmp_path: Path) -> None:
    write_image(tmp_path / "Msk.7222_p23.jpg")
    write_image(tmp_path / "Msk.7222_p24.jpg")
    existing = photo_media(
        associations=(association(fragment_id="Msk.7222", sort_order=4),)
    )
    repository = InMemoryMediaRepository([stored_media(existing)])
    manifest = parse_manifest(
        {
            "system": SYSTEM,
            "items": [item(), item("p24/Msk.7222", file="Msk.7222_p24.jpg")],
        }
    )
    run, repository, _ = importer(tmp_path, repository)
    run.run(manifest, dry_run=False)
    orders = [
        media.associations[0].sort_order
        for media in repository.find_by_fragment(MuseumNumber.of("Msk.7222"))
    ]
    assert sorted(orders) == [4, 5, 6]
    primary = repository.find_primary_media(MuseumNumber.of("Msk.7222"))
    assert primary is not None and primary.id == existing.id


def test_unrestricted_items_need_explicit_permission() -> None:
    document = {"system": SYSTEM, "items": [item(authorizedScopes=[])]}
    manifest = parse_manifest(document, allow_unrestricted=True)
    assert manifest.items[0].authorized_scopes == []


def test_items_with_missing_fragment_reference_or_file_are_blocked(
    tmp_path: Path,
) -> None:
    write_image(tmp_path / "Msk.7222_p23.jpg")
    manifest = parse_manifest(
        {
            "system": SYSTEM,
            "items": [
                item(),
                item("p24/Msk.9", ("Msk.9",), file="Msk.7222_p23.jpg"),
                item("p25/Msk.7222", file="absent.jpg"),
            ],
        }
    )
    run, repository, store = importer(
        tmp_path, missing={"Msk.9"}, missing_refs={"arnaud1985textes"}
    )
    with pytest.raises(ManifestBlocked) as raised:
        run.run(manifest, dry_run=False)
    outcomes = raised.value.outcomes
    assert summary(outcomes) == {"blocked": 3}
    assert "bibliography arnaud1985textes not found" in outcomes[0].reason
    assert "fragment Msk.9 not found" in outcomes[1].reason
    assert "file absent.jpg not found" in outcomes[2].reason
    assert store.written_originals == []


def test_one_blocked_item_stops_the_whole_apply(tmp_path: Path) -> None:
    write_image(tmp_path / "Msk.7222_p23.jpg")
    (tmp_path / "bad.jpg").write_bytes(b"not an image")
    manifest = parse_manifest(
        {"system": SYSTEM, "items": [item(), item("p2/x", file="bad.jpg")]}
    )
    run, repository, store = importer(tmp_path)
    with pytest.raises(ManifestBlocked) as raised:
        run.run(manifest, dry_run=False)
    assert [o.outcome for o in raised.value.outcomes] == ["would-create", "blocked"]
    assert "unreadable image" in raised.value.outcomes[1].reason
    assert store.written_originals == []


def test_media_ids_are_deterministic() -> None:
    assert media_id_for(SYSTEM, "p23/Msk.7222") == media_id_for(SYSTEM, "p23/Msk.7222")
    assert media_id_for(SYSTEM, "p23/Msk.7222") != media_id_for(SYSTEM, "p24/Msk.7222")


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


def test_items_pending_deletion_are_blocked(tmp_path: Path) -> None:
    write_image(tmp_path / "Msk.7222_p23.jpg")
    media_id = str(media_id_for(SYSTEM, "p23/Msk.7222"))
    run, _, store = importer(tmp_path, pending={media_id})
    outcomes = run.run(parse_manifest({"system": SYSTEM, "items": [item()]}))
    assert outcomes[0].outcome == "blocked"
    assert "pending deletion" in outcomes[0].reason
    assert store.written_originals == []
