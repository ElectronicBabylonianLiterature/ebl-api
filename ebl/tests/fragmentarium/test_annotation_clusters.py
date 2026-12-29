from ebl.common.domain.period import Period
from ebl.fragmentarium.application.annotations_repository import SignFilters
from ebl.fragmentarium.application.annotations_schema import (
    AnnotationsWithScriptSchema,
)
from ebl.fragmentarium.domain.annotation import PcaClustering
from ebl.tests.factories.annotation import (
    AnnotationDataFactory,
    AnnotationFactory,
    AnnotationsFactory,
)
from ebl.tests.factories.fragment import FragmentFactory, ScriptFactory
from ebl.transliteration.domain.museum_number import MuseumNumber

from ebl.tests.fragmentarium.annotation_support import insert_bound


def test_find_by_sign_with_centroids_only(
    database, annotations_repository, fragment_repository
):
    sign_query = "test-sign"

    centroid_annotation = AnnotationFactory.build(
        data=AnnotationDataFactory.build(sign_name=sign_query),
        pca_clustering=PcaClustering(
            cluster_id="cluster-1",
            cluster_rank=0,
            form="canonical1",
            is_centroid=True,
            cluster_size=10,
            is_main=True,
        ),
    )
    non_centroid_annotation = AnnotationFactory.build(
        data=AnnotationDataFactory.build(sign_name=sign_query),
        pca_clustering=PcaClustering(
            cluster_id="cluster-1",
            cluster_rank=0,
            form="canonical1",
            is_centroid=False,
            cluster_size=10,
            is_main=True,
        ),
    )

    annotations = [
        AnnotationsFactory.build(
            fragment_number=MuseumNumber("X", "100"),
            annotations=[centroid_annotation],
        ),
        AnnotationsFactory.build(
            fragment_number=MuseumNumber("X", "101"),
            annotations=[non_centroid_annotation],
        ),
    ]

    scripts = ScriptFactory.build_batch(2)
    for i, annotation_group in enumerate(annotations):
        fragment = FragmentFactory.build(
            number=annotation_group.fragment_number,
            script=scripts[i],
        )
        fragment_repository.create(fragment)

    insert_bound(database, AnnotationsWithScriptSchema(many=True).dump(annotations))

    filters = SignFilters(centroids_only=True)
    results = list(annotations_repository.find_by_sign(sign_query, filters))

    assert len(results) >= 1
    for result in results:
        for annotation in result.annotations:
            assert annotation.data.sign_name == sign_query
            assert annotation.pca_clustering is not None
            assert annotation.pca_clustering.is_centroid is True


def test_find_by_sign_with_centroids_only_and_include_unclustered(
    database, annotations_repository, fragment_repository
):
    sign_query = "test-sign"

    centroid_annotation = AnnotationFactory.build(
        data=AnnotationDataFactory.build(sign_name=sign_query),
        pca_clustering=PcaClustering(
            cluster_id="cluster-1",
            cluster_rank=0,
            form="canonical1",
            is_centroid=True,
            cluster_size=10,
            is_main=True,
        ),
    )
    unclustered_annotation = AnnotationFactory.build(
        data=AnnotationDataFactory.build(sign_name=sign_query),
        pca_clustering=None,
    )
    non_centroid_annotation = AnnotationFactory.build(
        data=AnnotationDataFactory.build(sign_name=sign_query),
        pca_clustering=PcaClustering(
            cluster_id="cluster-1",
            cluster_rank=0,
            form="variant1",
            is_centroid=False,
            cluster_size=10,
            is_main=True,
        ),
    )

    annotations = [
        AnnotationsFactory.build(
            fragment_number=MuseumNumber("X", "300"),
            annotations=[centroid_annotation],
        ),
        AnnotationsFactory.build(
            fragment_number=MuseumNumber("X", "301"),
            annotations=[unclustered_annotation],
        ),
        AnnotationsFactory.build(
            fragment_number=MuseumNumber("X", "302"),
            annotations=[non_centroid_annotation],
        ),
    ]

    scripts = ScriptFactory.build_batch(3)
    for i, annotation_group in enumerate(annotations):
        fragment_repository.create(
            FragmentFactory.build(
                number=annotation_group.fragment_number,
                script=scripts[i],
            )
        )

    insert_bound(database, AnnotationsWithScriptSchema(many=True).dump(annotations))

    results = list(
        annotations_repository.find_by_sign(
            sign_query,
            SignFilters(centroids_only=True, include_unclustered=True),
        )
    )

    returned_annotations = [
        annotation for result in results for annotation in result.annotations
    ]

    assert centroid_annotation in returned_annotations
    assert unclustered_annotation in returned_annotations
    assert non_centroid_annotation not in returned_annotations


def test_find_by_sign_with_cluster_id_and_script_filter(
    database, annotations_repository, fragment_repository
):
    sign_query = "test-sign"
    target_cluster_id = "target-cluster"
    other_cluster_id = "other-cluster"

    target_annotation = AnnotationFactory.build(
        data=AnnotationDataFactory.build(sign_name=sign_query),
        pca_clustering=PcaClustering(
            cluster_id=target_cluster_id,
            cluster_rank=0,
            form="canonical1",
            is_centroid=True,
            cluster_size=10,
            is_main=True,
        ),
    )
    other_cluster_same_script = AnnotationFactory.build(
        data=AnnotationDataFactory.build(sign_name=sign_query),
        pca_clustering=PcaClustering(
            cluster_id=other_cluster_id,
            cluster_rank=1,
            form="variant1",
            is_centroid=False,
            cluster_size=8,
            is_main=True,
        ),
    )
    target_cluster_other_script = AnnotationFactory.build(
        data=AnnotationDataFactory.build(sign_name=sign_query),
        pca_clustering=PcaClustering(
            cluster_id=target_cluster_id,
            cluster_rank=0,
            form="canonical1",
            is_centroid=False,
            cluster_size=10,
            is_main=True,
        ),
    )

    annotation_group_1 = AnnotationsFactory.build(
        fragment_number=MuseumNumber("X", "200"),
        annotations=[target_annotation],
    )
    annotation_group_2 = AnnotationsFactory.build(
        fragment_number=MuseumNumber("X", "201"),
        annotations=[other_cluster_same_script],
    )
    annotation_group_3 = AnnotationsFactory.build(
        fragment_number=MuseumNumber("X", "202"),
        annotations=[target_cluster_other_script],
    )

    scripts = [
        ScriptFactory.build(period=Period.NEO_ASSYRIAN),
        ScriptFactory.build(period=Period.NEO_BABYLONIAN),
        ScriptFactory.build(period=Period.MIDDLE_ASSYRIAN),
    ]

    fragment_repository.create(
        FragmentFactory.build(
            number=annotation_group_1.fragment_number, script=scripts[0]
        )
    )
    fragment_repository.create(
        FragmentFactory.build(
            number=annotation_group_2.fragment_number, script=scripts[0]
        )
    )
    fragment_repository.create(
        FragmentFactory.build(
            number=annotation_group_3.fragment_number, script=scripts[1]
        )
    )

    insert_bound(
        database,
        AnnotationsWithScriptSchema(many=True).dump(
            [annotation_group_1, annotation_group_2, annotation_group_3]
        ),
    )

    filters = SignFilters(
        cluster_id=target_cluster_id, script_filter=scripts[0].period.long_name
    )
    results = list(annotations_repository.find_by_sign(sign_query, filters))

    assert len(results) >= 1
    for result in results:
        assert result.script.period == scripts[0].period
        for annotation in result.annotations:
            assert annotation.data.sign_name == sign_query
            assert annotation.pca_clustering is not None
            assert annotation.pca_clustering.cluster_id == target_cluster_id
