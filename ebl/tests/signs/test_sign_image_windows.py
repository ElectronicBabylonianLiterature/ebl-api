import pytest
from falcon import testing

from ebl.fragmentarium.application import cropped_annotations_service
from ebl.fragmentarium.infrastructure import sign_image_cursor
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
