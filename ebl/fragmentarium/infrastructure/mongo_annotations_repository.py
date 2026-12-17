import re
from typing import Any, Dict, List, Optional, Sequence

import pymongo
from marshmallow import EXCLUDE
from pymongo.database import Database

from ebl.changelog import Changelog
from ebl.errors import ConflictError, DataError
from ebl.fragmentarium.application.annotation_target import HISTORICAL, AnnotationTarget
from ebl.fragmentarium.application.annotations_repository import (
    AnnotationSnapshot,
    AnnotationsRepository,
    SignMatch,
)
from ebl.fragmentarium.application.annotations_schema import (
    AnnotationsWithScriptSchema,
)
from ebl.fragmentarium.application.cropped_sign_image import CroppedSignImage
from ebl.fragmentarium.infrastructure import mongo_annotation_publication as publication
from ebl.mongo_collection import MongoCollection
from ebl.transliteration.domain.museum_number import MuseumNumber

COLLECTION = "annotations"


class MongoAnnotationsRepository(AnnotationsRepository):
    def __init__(self, database: Database) -> None:
        self._database = database
        self._collection = MongoCollection(database, COLLECTION)

    def create_indexes(self) -> None:
        self._collection.create_index([("fragmentNumber", pymongo.ASCENDING)])
        # Media retention checks references independently of the fragment.
        self._collection.create_index([("mediaId", pymongo.ASCENDING)])
        self._database[COLLECTION].create_index(
            [("fragmentNumber", 1), ("mediaId", 1)],
            unique=True,
            partialFilterExpression={"mediaId": {"$type": "string"}},
        )
        self._collection.create_index(
            [("annotations.data.signName", pymongo.ASCENDING)]
        )
        self._collection.create_index(
            [("annotations.pcaClustering.clusterId", pymongo.ASCENDING)]
        )

    def current(
        self, target: AnnotationTarget, *, historical: bool = False
    ) -> dict | None:
        return publication.current(self._database, target, historical=historical)

    def fragment(self, number: MuseumNumber) -> dict:
        return publication.fragment(self._database, number)

    def publish(
        self,
        snapshot: AnnotationSnapshot,
        document: dict,
        crops: Sequence[CroppedSignImage],
        changelog: Changelog,
        profile: dict,
    ) -> None:
        publication.publish(
            self._database, snapshot, document, crops, changelog, profile
        )

    def export_targets(self) -> Sequence[AnnotationTarget]:
        rows = self._database[COLLECTION].find(
            {"annotations.0": {"$exists": True}},
            {"fragmentNumber": 1, "mediaId": 1, "revision": 1},
        )
        try:
            return [
                AnnotationTarget.parse(
                    MuseumNumber.of(row["fragmentNumber"]),
                    row["mediaId"],
                    row["revision"],
                )
                for row in rows
            ]
        except (KeyError, DataError) as error:
            raise ConflictError(HISTORICAL) from error

    def find_by_sign(
        self,
        sign: str,
        centroids_only: bool = False,
        include_unclustered: bool = False,
        cluster_id: Optional[str] = None,
        script_filter: Optional[str] = None,
    ) -> Sequence[SignMatch]:
        query: Dict[str, str] = {"$regex": re.escape(sign), "$options": "i"}

        match_conditions: Dict[str, Any] = {
            "annotations.data.signName": query,
            "frame": "upright-percent-v1",
            "annotationRevision": {"$gte": 1},
        }

        annotation_filter_conditions: List[Dict[str, Any]] = [
            {"$eq": ["$$annotation.data.signName", {"$literal": sign}]}
        ]

        if centroids_only:
            centroid_condition = {
                "$eq": ["$$annotation.pcaClustering.isCentroid", True]
            }

            if include_unclustered:
                annotation_filter_conditions.append(
                    {
                        "$or": [
                            centroid_condition,
                            {
                                "$eq": [
                                    {"$ifNull": ["$$annotation.pcaClustering", None]},
                                    None,
                                ]
                            },
                        ]
                    }
                )
            else:
                annotation_filter_conditions.append(centroid_condition)

        if cluster_id:
            annotation_filter_conditions.append(
                {
                    "$eq": [
                        "$$annotation.pcaClustering.clusterId",
                        {"$literal": cluster_id},
                    ]
                }
            )

        lookup_stages = [
            {
                "$lookup": {
                    "from": "fragments",
                    "localField": "fragmentNumber",
                    "foreignField": "_id",
                    "as": "fragment",
                }
            },
            {"$unwind": "$fragment"},
        ]

        if script_filter:
            match_conditions["fragment.script.period"] = script_filter
            pipeline = [
                *lookup_stages,
                {"$match": match_conditions},
            ]
        else:
            pipeline = [
                {"$match": match_conditions},
                *lookup_stages,
            ]

        pipeline.append(
            {
                "$project": {
                    "fragmentNumber": 1,
                    "mediaId": 1,
                    "revision": 1,
                    "annotationRevision": 1,
                    "annotations": {
                        "$filter": {
                            "input": "$annotations",
                            "as": "annotation",
                            "cond": {"$and": annotation_filter_conditions},
                        }
                    },
                    "script": "$fragment.script",
                    "provenance": {
                        "$ifNull": ["$provenance", "$fragment.archaeology.site"]
                    },
                }
            }
        )

        result = self._collection.aggregate(pipeline)
        matches = []
        schema = AnnotationsWithScriptSchema()
        for row in result:
            if not row["annotations"]:
                continue
            group = schema.load(row, unknown=EXCLUDE)
            target = AnnotationTarget.parse(
                group.fragment_number, row["mediaId"], row["revision"]
            )
            matches.append(
                SignMatch(
                    fragment_number=group.fragment_number,
                    annotations=group.annotations,
                    script=group.script,
                    provenance=group.provenance,
                    target=target,
                    version=row["annotationRevision"],
                )
            )
        return matches
