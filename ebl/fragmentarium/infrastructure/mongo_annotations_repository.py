from typing import Iterable, Any, Dict, List, Sequence, cast

import pymongo
from marshmallow import EXCLUDE
from pymongo.database import Database

from ebl.changelog import Changelog
from ebl.errors import ConflictError, DataError
from ebl.fragmentarium.application.annotation_target import HISTORICAL, AnnotationTarget
from ebl.fragmentarium.application.annotation_readings import ReadingLabel
from ebl.fragmentarium.application.annotations_repository import (
    ALL_SIGNS,
    AnnotationSnapshot,
    AnnotationsRepository,
    SignFilters,
    SignMatch,
)
from ebl.fragmentarium.application.annotations_schema import (
    AnnotationsWithScriptSchema,
)
from ebl.fragmentarium.application.cropped_sign_image import CroppedSignImage
from ebl.fragmentarium.domain.annotation import Annotations
from ebl.fragmentarium.infrastructure import mongo_annotation_reads
from ebl.fragmentarium.infrastructure.mongo_annotation_publication import (
    AnnotationPublication,
)
from ebl.fragmentarium.infrastructure.mongo_sign_visibility import visible_signs
from ebl.fragmentarium.infrastructure.sign_image_cursor import (
    SIGN_ORDER,
    encode_cursor,
    page_rows,
)
from ebl.media.application.media_runtime import MediaRuntime
from ebl.mongo_collection import MongoCollection
from ebl.transliteration.domain.museum_number import MuseumNumber
from ebl.users.domain.user import User

COLLECTION = "annotations"


class MongoAnnotationsRepository(AnnotationsRepository):
    def __init__(self, database: Database) -> None:
        self._database = database.with_options(
            read_preference=pymongo.ReadPreference.PRIMARY
        )
        self._collection = MongoCollection(self._database, COLLECTION)

    def create_indexes(self) -> None:
        self._collection.create_index([("fragmentNumber", pymongo.ASCENDING)])
        self._collection.create_index([("mediaId", pymongo.ASCENDING)])
        self._collection.create_index(list(SIGN_ORDER.items()))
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

    def verify_readings(self, readings: set[ReadingLabel]) -> None:
        records = self._database["signs"].find(
            {"_id": {"$in": list({item.sign_name for item in readings})}},
            {"values": 1},
        )
        known = {
            ReadingLabel(record["_id"], value["value"], value.get("subIndex"))
            for record in records
            for value in record["values"]
        }
        if readings - known:
            raise DataError(
                "Sign name does not match the selected reading and subindex."
            )

    def visible_signs(
        self, groups: Sequence[SignMatch], user: User, runtime: MediaRuntime
    ) -> dict[AnnotationTarget, dict]:
        return visible_signs(self._database, groups, user, runtime)

    def current(
        self, target: AnnotationTarget, *, historical: bool = False
    ) -> dict | None:
        return mongo_annotation_reads.current(
            self._database, target, historical=historical
        )

    def fragment(self, number: MuseumNumber) -> dict:
        return mongo_annotation_reads.fragment(self._database, number)

    def publish(
        self,
        snapshot: AnnotationSnapshot,
        document: dict,
        crops: Iterable[CroppedSignImage],
        changelog: Changelog,
        profile: dict,
    ) -> None:
        AnnotationPublication(snapshot, document, crops, changelog, profile).publish(
            self._database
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
        filters: SignFilters = ALL_SIGNS,
        *,
        cursor: str | None = None,
        selected_clusters: set[str] | None = None,
    ) -> Iterable[SignMatch]:
        entry = {"data.signName": sign, "data.type": "HasSign"}
        match_conditions: Dict[str, Any] = {
            "annotations": {"$elemMatch": entry},
            "frame": "upright-percent-v1",
            "annotationRevision": {"$gte": 1},
        }

        annotation_filter_conditions: List[Dict[str, Any]] = [
            {"$eq": ["$$annotation.data.signName", {"$literal": sign}]},
            {"$eq": ["$$annotation.data.type", "HasSign"]},
        ]

        if filters.centroids_only:
            centroid_condition = {
                "$eq": ["$$annotation.pcaClustering.isCentroid", True]
            }

            if filters.include_unclustered:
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

        cluster_id = filters.cluster_id
        if cluster_id:
            entry["pcaClustering.clusterId"] = cluster_id
            annotation_filter_conditions.append(
                {
                    "$eq": [
                        "$$annotation.pcaClustering.clusterId",
                        {"$literal": cluster_id},
                    ]
                }
            )

        pipeline: list[dict] = [
            {"$match": match_conditions},
            *([{"$sort": {"_id": 1}}] if cursor is None else []),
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

        script_filter = filters.script_filter
        if script_filter:
            pipeline.append(
                {
                    "$match": {
                        "fragment.script.period": (
                            {"$in": [script_filter, None]}
                            if script_filter == "None"
                            else script_filter
                        )
                    }
                }
            )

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

        result = (
            page_rows(self._collection, pipeline, cursor, selected_clusters)
            if cursor is not None
            else self._collection.aggregate(pipeline)
        )
        schema = AnnotationsWithScriptSchema()
        for row in result:
            if not row["annotations"]:
                continue
            group = cast(Annotations, schema.load(row, unknown=EXCLUDE))
            target = AnnotationTarget.parse(
                group.fragment_number, row["mediaId"], row["revision"]
            )
            yield SignMatch(
                fragment_number=group.fragment_number,
                annotations=group.annotations,
                script=group.script,
                provenance=group.provenance,
                target=target,
                version=row["annotationRevision"],
                cursor=encode_cursor(row["pageKey"]) if cursor is not None else None,
            )
