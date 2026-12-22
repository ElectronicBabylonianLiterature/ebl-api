from dataclasses import dataclass
from typing import Any, Callable, Dict, FrozenSet, Mapping, Optional, Sequence, cast

from marshmallow import Schema

from ebl.corpus.application.schemas import ChapterSchema
from ebl.fragmentarium.application.fragment_fields_schemas import (
    IntroductionSchema,
    NotesSchema,
)
from ebl.io.sparse_tokens.token_keys import dropped_keys, needs_sparse_rewrite
from ebl.provenance.application.provenance_service import ProvenanceService
from ebl.transliteration.application.storage_serialization import (
    storage_serialization,
)
from ebl.transliteration.application.text_schema import TextSchema

STORED_SIZE = "__storedSize"
PRIVATE_FIELDS = frozenset(("_id", "_cacheRevision", STORED_SIZE))


@dataclass(frozen=True)
class TokenFields:
    collection: str
    fields: Sequence[str]
    load: Callable[[Mapping[str, Any]], object]
    dump: Callable[[object], Dict[str, Any]]
    whole_document: bool
    fields_may_be_missing: bool
    guard_fields: Sequence[str] = ()
    guard_written_fields: bool = False


class MissingFields(ValueError):
    pass


@dataclass(frozen=True)
class Rewrite:
    fields: Dict[str, Any]
    lossless: bool
    dropped_keys: FrozenSet[str]


FRAGMENT_FIELD_SCHEMAS: Mapping[str, Callable[[], Schema]] = {
    "text": TextSchema,
    "notes": NotesSchema,
    "introduction": IntroductionSchema,
}


def load_fragment_fields(document: Mapping[str, Any]) -> object:
    return {
        key: schema().load(document[key])
        for key, schema in FRAGMENT_FIELD_SCHEMAS.items()
        if document.get(key) is not None
    }


def dump_fragment_fields(loaded: object) -> Dict[str, Any]:
    return {
        key: FRAGMENT_FIELD_SCHEMAS[key]().dump(value)
        for key, value in cast(Dict[str, Any], loaded).items()
    }


def dump_chapter_lines(chapter: object) -> Dict[str, Any]:
    return cast(
        Dict[str, Any], ChapterSchema(only=["lines", "manuscripts"]).dump(chapter)
    )


def fragment_token_fields() -> TokenFields:
    return TokenFields(
        collection="fragments",
        fields=tuple(FRAGMENT_FIELD_SCHEMAS),
        load=load_fragment_fields,
        dump=dump_fragment_fields,
        whole_document=False,
        fields_may_be_missing=True,
        guard_written_fields=True,
    )


def chapter_token_fields(provenance_service: ProvenanceService) -> TokenFields:
    def load(document: Mapping[str, Any]) -> object:
        return ChapterSchema(context={"provenance_service": provenance_service}).load(
            document
        )

    return TokenFields(
        collection="chapters",
        fields=("lines", "manuscripts"),
        load=load,
        dump=dump_chapter_lines,
        whole_document=True,
        fields_may_be_missing=False,
        guard_fields=("_cacheRevision",),
    )


def canonical(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: sorted(item)
            if key == "enclosureType" and isinstance(item, list)
            else canonical(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [canonical(item) for item in value]
    return value


def stored_fields(
    token_fields: TokenFields, document: Mapping[str, Any]
) -> Dict[str, Any]:
    return {key: document[key] for key in token_fields.fields if key in document}


def has_token_fields(token_fields: TokenFields, document: Mapping[str, Any]) -> bool:
    missing = [key for key in token_fields.fields if key not in document]
    if missing and not token_fields.fields_may_be_missing:
        raise MissingFields(f"missing {', '.join(missing)}")
    return len(missing) < len(token_fields.fields)


def changed_fields(
    original: Mapping[str, Any], rewritten: Mapping[str, Any]
) -> Dict[str, Any]:
    return {
        key: value
        for key, value in rewritten.items()
        if canonical(value) != canonical(original.get(key))
    }


def loadable(document: Mapping[str, Any]) -> Dict[str, Any]:
    return {key: value for key, value in document.items() if key not in PRIVATE_FIELDS}


def rewrite_document(
    token_fields: TokenFields, document: Mapping[str, Any], full_check: bool = False
) -> Optional[Rewrite]:
    if not has_token_fields(token_fields, document):
        return None
    original = stored_fields(token_fields, document)
    if not (full_check or needs_sparse_rewrite(original)):
        return None
    source = loadable(document)
    loaded = token_fields.load(source)
    with storage_serialization():
        rewritten = changed_fields(original, token_fields.dump(loaded))
    if not rewritten:
        return None
    return Rewrite(
        fields=rewritten,
        lossless=token_fields.load({**source, **rewritten}) == loaded,
        dropped_keys=dropped_keys(
            {key: original[key] for key in rewritten if key in original}, rewritten
        ),
    )
