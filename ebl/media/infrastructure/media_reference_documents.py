from typing import Mapping, Optional, Sequence, Union

from ebl.media.domain import MediaReference

ReferenceDetails = dict[str, str]


def reference_details_document(reference: MediaReference) -> ReferenceDetails:
    details: ReferenceDetails = {}
    if reference.pages is not None:
        details["pages"] = reference.pages
    if reference.notes is not None:
        details["notes"] = reference.notes
    return details


def references_document(
    references: Sequence[MediaReference],
) -> dict[str, Union[list[str], list[ReferenceDetails]]]:
    details = [reference_details_document(reference) for reference in references]
    document: dict[str, Union[list[str], list[ReferenceDetails]]] = {
        "references": [reference.bibliography_id for reference in references]
    }
    if any(details):
        document["referenceDetails"] = details
    return document


def _reference_ids(document: Mapping[str, object]) -> list[str]:
    ids = document["references"]
    if not isinstance(ids, list) or not all(isinstance(id_, str) for id_ in ids):
        raise ValueError("references must be a list of bibliography ids.")
    return ids


def _reference_details(
    document: Mapping[str, object], count: int
) -> list[Mapping[str, object]]:
    details = document.get("referenceDetails")
    if details is None:
        return [{} for _ in range(count)]
    if (
        not isinstance(details, list)
        or len(details) != count
        or not all(isinstance(detail, dict) for detail in details)
    ):
        raise ValueError(
            "referenceDetails must be a list of objects matching references one to one."
        )
    return details


def _detail(detail: Mapping[str, object], key: str) -> Optional[str]:
    value = detail.get(key)
    if value is not None and not isinstance(value, str):
        raise ValueError(f"referenceDetails {key} must be a string.")
    return value


def load_references(document: Mapping[str, object]) -> tuple[MediaReference, ...]:
    ids = _reference_ids(document)
    details = _reference_details(document, len(ids))
    return tuple(
        MediaReference(
            bibliography_id,
            pages=_detail(details[index], "pages"),
            notes=_detail(details[index], "notes"),
        )
        for index, bibliography_id in enumerate(ids)
    )
