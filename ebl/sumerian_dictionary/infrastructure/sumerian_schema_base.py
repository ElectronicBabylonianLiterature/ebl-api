from typing import Callable, ClassVar, FrozenSet, List, Mapping, Tuple, Type

from marshmallow import EXCLUDE, Schema, ValidationError, post_load, pre_load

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
FOREIGN_FIELD = "Field belongs to another type."

_NESTED_SCHEMAS: List[Type[Schema]] = []
_recognized: Tuple[int, FrozenSet[str]] = (0, frozenset())


def _freeze(value: object) -> object:
    return tuple(value) if isinstance(value, list) else value


def _data_keys(schema: Type[Schema]) -> FrozenSet[str]:
    return frozenset(
        field.data_key or name for name, field in schema._declared_fields.items()
    )


def recognized_keys() -> FrozenSet[str]:
    """Every key that some nested Sumerian type declares."""
    global _recognized
    if _recognized[0] != len(_NESTED_SCHEMAS):
        keys = frozenset().union(*map(_data_keys, _NESTED_SCHEMAS))
        _recognized = (len(_NESTED_SCHEMAS), keys)
    return _recognized[1]


def undeclared_model(**data: object) -> object:
    raise NotImplementedError("The schema declares no model.")


class AttrsSchema(Schema):
    """Loads one stored type into its attrs model.

    A key no Sumerian type declares is an extension and is dropped. A key that
    another nested type declares means one type's field sits on another: the
    load fails, so it becomes a 422 rather than a silent coercion. Schemas of
    whole documents set `top_level`; their own extension keys (`searchKeys`)
    and legacy keys stay dropped.
    """

    model: ClassVar[Callable[..., object]] = undeclared_model
    top_level: ClassVar[bool] = False

    class Meta:
        unknown = EXCLUDE

    def __init_subclass__(cls, **kwargs) -> None:
        super().__init_subclass__(**kwargs)
        if not cls.top_level:
            _NESTED_SCHEMAS.append(cls)

    @pre_load
    def reject_foreign_fields(self, data: object, **kwargs) -> object:
        if type(self).top_level or not isinstance(data, Mapping):
            return data
        own = _data_keys(type(self))
        foreign = sorted(set(data) & recognized_keys() - own)
        if foreign:
            raise ValidationError({key: [FOREIGN_FIELD] for key in foreign})
        return data

    @post_load
    def make_object(self, data: Mapping[str, object], **kwargs) -> object:
        return type(self).model(**{key: _freeze(value) for key, value in data.items()})
