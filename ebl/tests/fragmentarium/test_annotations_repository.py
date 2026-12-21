import pytest

from ebl.common.domain.period import Period
from ebl.errors import ConflictError
from ebl.fragmentarium.application.annotation_target import AnnotationTarget
from ebl.fragmentarium.application.annotations_repository import SignFilters
from ebl.fragmentarium.application.annotations_schema import (
    AnnotationsSchema,
    AnnotationsWithScriptSchema,
)
from ebl.fragmentarium.domain.annotation import Annotations
from ebl.tests.factories.annotation import (
    AnnotationsFactory,
)
from ebl.tests.factories.fragment import FragmentFactory, ScriptFactory
from ebl.tests.media.factories import DEFAULT_MEDIA_ID
from ebl.transliteration.domain.museum_number import MuseumNumber

from ebl.tests.fragmentarium.annotation_support import insert_bound

COLLECTION = "annotations"


def test_create_indexes(database, annotations_repository):
    annotations_repository.create_indexes()

    index_keys = [
        index["key"] for index in database[COLLECTION].index_information().values()
    ]

    assert [("fragmentNumber", 1)] in index_keys
    assert [("mediaId", 1)] in index_keys
    assert [("fragmentNumber", 1), ("mediaId", 1)] in index_keys
    assert [("annotations.data.signName", 1)] in index_keys
    assert [("annotations.pcaClustering.clusterId", 1)] in index_keys


def test_find_by_sign(database, annotations_repository, fragment_repository):
    annotations = AnnotationsFactory.build_batch(3)
    scripts = ScriptFactory.build_batch(3)
    expected_scripts = {}
    for i, annotation in enumerate(annotations):
        fragment = FragmentFactory.build(
            number=annotation.fragment_number, script=scripts[i]
        )
        fragment_repository.create(fragment)
        expected_scripts[str(annotation.fragment_number)] = scripts[i]

    sign_query = annotations[0].annotations[0].data.sign_name
    insert_bound(database, AnnotationsWithScriptSchema(many=True).dump(annotations))

    results = list(annotations_repository.find_by_sign(sign_query))

    assert len(results) >= 1
    for result in results:
        for annotation in result.annotations:
            assert annotation.data.sign_name == sign_query
        assert result.script == expected_scripts[str(result.fragment_number)]


def test_find_by_sign_with_script_filter(
    database, annotations_repository, fragment_repository
):
    annotations = AnnotationsFactory.build_batch(3)
    scripts = [
        ScriptFactory.build(period=Period.NEO_ASSYRIAN),
        ScriptFactory.build(period=Period.NEO_BABYLONIAN),
        ScriptFactory.build(period=Period.MIDDLE_ASSYRIAN),
    ]

    for i, annotation in enumerate(annotations):
        fragment = FragmentFactory.build(
            number=annotation.fragment_number, script=scripts[i]
        )
        fragment_repository.create(fragment)

    sign_query = annotations[0].annotations[0].data.sign_name
    target_script = scripts[0]

    insert_bound(database, AnnotationsWithScriptSchema(many=True).dump(annotations))

    results = list(
        annotations_repository.find_by_sign(
            sign_query, SignFilters(script_filter=target_script.period.long_name)
        )
    )

    assert len(results) >= 1
    for result in results:
        assert result.script.period == target_script.period
        for annotation in result.annotations:
            assert annotation.data.sign_name == sign_query


def test_only_bound_nonempty_sets_exported(database, annotations_repository):
    number = MuseumNumber.of("X.1")
    group = AnnotationsFactory.build(fragment_number=number)
    insert_bound(
        database,
        AnnotationsSchema(many=True).dump([group, Annotations(MuseumNumber.of("X.2"))]),
    )
    target = AnnotationTarget.parse(number, DEFAULT_MEDIA_ID, "a" * 64)
    assert annotations_repository.export_targets() == [target]
    assert annotations_repository.current(target)["annotationRevision"] == 1
    database[COLLECTION].insert_one(AnnotationsSchema().dump(group))
    with pytest.raises(ConflictError):
        annotations_repository.export_targets()
    with pytest.raises(ConflictError):
        annotations_repository.current(target)


def test_same_id_changed_revision_never_rebound(database, annotations_repository):
    number = MuseumNumber.of("X.1")
    insert_bound(database, [AnnotationsSchema().dump(Annotations(number))])
    with pytest.raises(ConflictError):
        annotations_repository.current(
            AnnotationTarget.parse(number, DEFAULT_MEDIA_ID, "b" * 64)
        )
