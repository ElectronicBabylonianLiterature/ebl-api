import pytest
from falcon import testing

from ebl.fragmentarium.application import cropped_annotations_service
from ebl.fragmentarium.infrastructure import sign_image_cursor
from ebl.mongo_collection import MongoCollection
from ebl.tests.fragmentarium.annotation_support import Editor, box, ku_lines
from ebl.tests.media.web.helpers import body


@pytest.fixture
def database(transactional_database):
    return transactional_database


def test_overview_resumes_past_missing_centroid_and_earlier_cluster_members(
    database, context, monkeypatch
):
    monkeypatch.setattr(sign_image_cursor, "CLUSTER_WINDOW", 1)
    monkeypatch.setattr(cropped_annotations_service, "PAGE_SIZE", 1)
    editor = Editor(database, context, atf=ku_lines(6))
    names = ["z", "a", "missing", "b", "centroid", "c"]
    boxes = [box(name, line=index) for index, name in enumerate(names)]
    assert editor.post(boxes).status_code == 200
    stored = database["annotations"].find_one()
    entries = stored["annotations"]
    for index, identifier in enumerate(["first", "first", "first", "second", "second"]):
        entries[index]["pcaClustering"] = {
            "clusterId": identifier,
            "clusterRank": index,
            "form": "canonical",
            "isCentroid": index in (2, 4),
            "clusterSize": 3 if index < 3 else 2,
            "isMain": True,
        }
    database["annotations"].replace_one({"_id": stored["_id"]}, stored)
    database["cropped_sign_images"].delete_one(
        {"_id": entries[2]["croppedSign"]["imageId"]}
    )
    params = {
        "centroids_only": "true",
        "include_unclustered": "true",
        "cursor": "start",
    }
    for expected in ["a", "centroid", "c"]:
        response = editor.client.simulate_get("/signs/KU/images", params=params)
        assert isinstance(response, testing.Result)
        assert response.status_code == 200
        page = body(response)
        assert [row["annotationId"] for row in page["items"]] == [expected]
        params["cursor"] = page["nextCursor"]
    assert params["cursor"] is None


@pytest.mark.parametrize("missing", [False, True])
def test_overview_stops_scanning_once_a_cluster_has_a_readable_crop(
    database, context, monkeypatch, missing
):
    monkeypatch.setattr(sign_image_cursor, "CLUSTER_WINDOW", 2)
    monkeypatch.setattr(cropped_annotations_service, "CROP_BATCH", 2)
    editor = Editor(database, context, atf=ku_lines(12))
    boxes = [box(f"box-{index:02}", line=index) for index in range(12)]
    assert editor.post(boxes).status_code == 200
    stored = database["annotations"].find_one()
    for index, entry in enumerate(stored["annotations"]):
        entry["pcaClustering"] = {
            "clusterId": "one",
            "clusterRank": index,
            "form": "canonical",
            "isCentroid": index == 0,
            "clusterSize": len(boxes),
            "isMain": True,
        }
        if missing and index < 2:
            database["cropped_sign_images"].delete_one(
                {"_id": entry["croppedSign"]["imageId"]}
            )
    database["annotations"].replace_one({"_id": stored["_id"]}, stored)
    aggregate = MongoCollection.aggregate
    windows = []

    def observe(collection, pipeline, **kwargs):
        if pipeline[-1] == {"$limit": 2}:
            windows.append(pipeline)
        return aggregate(collection, pipeline, **kwargs)

    monkeypatch.setattr(MongoCollection, "aggregate", observe)
    result = editor.client.simulate_get(
        "/signs/KU/images",
        params={
            "centroids_only": "true",
            "include_unclustered": "true",
            "cursor": "start",
        },
    )
    assert isinstance(result, testing.Result)
    assert result.status_code == 200
    [item] = body(result)["items"]
    assert item["annotationId"] == ("box-02" if missing else "box-00")
    assert len(windows) == (3 if missing else 2)
