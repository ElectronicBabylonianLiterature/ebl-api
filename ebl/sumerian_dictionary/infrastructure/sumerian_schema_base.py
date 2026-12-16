from typing import Callable, ClassVar, Mapping

from marshmallow import EXCLUDE, Schema, post_load

LANGUAGES = ("SUMERIAN", "EMESAL")
ATTINGER_SOURCE = ("attinger",)
BORGER_SOURCE = ("borger",)
SIGN_LISTS = ("ebl", "ogsl")
OPTIONAL_SIGN_LISTS = ("", *SIGN_LISTS)
UNRENDERED_REASONS = ("unread", "unresolved", "gap", "noCharacter")
CROSS_REFERENCE_RELATIONS = ("see", "compare")
ALIAS_RELATIONS = ("see", "equals")
SIGN_POSITION_KINDS = ("sign", "grammar", "unread", "gap", "unresolved", "gloss")
SIGN_NUMBER_LISTS = ("MZL", "LAK")
DIVISIONS = ("", "intransitive", "transitive")
EDITIONS = ("etcsl", "attingerOnly", "uncatalogued")
SENSE_PARTS = ("qualifier", "gloss", "context", "separator")
ATTESTATION_PARTS = ("context", "work", "passage", "comment", "separator")
FORM_PARTS = ("spelling", "attestations")
NOTE_FIELDS = ("headword", "definition", "variants", "notes", "entry")


def _freeze(value: object) -> object:
    return tuple(value) if isinstance(value, list) else value


def undeclared_model(**data: object) -> object:
    raise NotImplementedError("The schema declares no model.")


class AttrsSchema(Schema):
    model: ClassVar[Callable[..., object]] = undeclared_model

    class Meta:
        unknown = EXCLUDE

    @post_load
    def make_object(self, data: Mapping[str, object], **kwargs) -> object:
        return type(self).model(**{key: _freeze(value) for key, value in data.items()})
