import pytest

from ebl.tests.fragmentarium.annotation_support import Editor, box, disable_legacy


@pytest.fixture
def database(transactional_database):
    return transactional_database


@pytest.fixture
def editor(database, context, monkeypatch):
    disable_legacy(context, monkeypatch)
    editor = Editor(database, context)
    assert editor.post([box(), box("second", 40)]).status_code == 200
    database["annotations"].update_one(
        {},
        {
            "$set": {
                "annotations.0.pcaClustering": {
                    "clusterId": "cluster",
                    "clusterRank": 0,
                    "form": "canonical",
                    "isCentroid": True,
                    "clusterSize": 1,
                    "isMain": True,
                },
                "provenance": "site",
            }
        },
    )
    return editor


def test_signs_get_centroids_and_unclustered(editor):
    result = editor.client.simulate_get("/signs/KU/images?centroids_only=true")
    assert result.status_code == 200
    assert result.headers["cache-control"] == "private, no-store"
    [item] = result.json
    assert item["mediaId"] == str(editor.target.media_id)
    assert item["revision"] == editor.target.revision
    assert item["annotationId"] == "one"
    assert item["provenance"] == "site"
    assert item["fragmentNumber"] == "K.1"
    assert item["label"] == "1"
    assert item["image"]
    assert item["pcaClustering"]["clusterId"] == "cluster"
    both = editor.client.simulate_get(
        "/signs/KU/images?centroids_only=true&include_unclustered=true"
    )
    assert len(both.json) == 2
    assert "pcaClustering" not in both.json[1]


def test_signs_get_cluster_without_script_returns_bad_request(client):
    result = client.simulate_get("/signs/KU/images/cluster/cluster")
    assert result.status_code == 400
    assert "script" in result.json["error"].lower()


@pytest.mark.parametrize("script_param", ["long_name", "abbreviation"])
def test_signs_get_cluster_with_script(editor, database, script_param):
    def get():
        return editor.client.simulate_get(
            "/signs/KU/images/cluster/cluster",
            params={"script": getattr(editor.fragment.script.period, script_param)},
        )

    result = get()
    assert result.status_code == 200
    assert result.json[0]["annotationId"] == "one"
    database["media"].update_one(
        {}, {"$set": {"authorizedScopes": ["read:ARNAUD-media"]}}
    )
    assert get().json == []


def test_stale_media_and_cross_photo_references_hidden(editor, database):
    database["cropped_sign_images"].update_one({}, {"$set": {"mediaId": "other"}})
    assert len(editor.client.simulate_get("/signs/KU/images").json) == 1
    database["media"].update_one({}, {"$set": {"state": "deleted"}})
    assert editor.client.simulate_get("/signs/KU/images").json == []


@pytest.mark.parametrize("reason", ["restricted", "missing", "misbound"])
def test_overview_keeps_public_variant_when_centroid_unavailable(
    editor, database, reason
):
    from ebl.tests.fragmentarium.annotation_support import seed
    from ebl.tests.media.factories import SECOND_PHOTO_MEDIA_ID

    second = seed(
        editor.repository, editor.runtime, editor.number, SECOND_PHOTO_MEDIA_ID, "blue"
    )
    assert editor.post([box("variant")], target=second).status_code == 200
    cluster = database["annotations"].find_one(editor.target.key)["annotations"][0][
        "pcaClustering"
    ]
    database["annotations"].update_one(
        second.key,
        {"$set": {"annotations.0.pcaClustering": {**cluster, "isCentroid": False}}},
    )

    def overview():
        return editor.client.simulate_get(
            "/signs/KU/images?centroids_only=true&include_unclustered=true&offset=0"
        ).json["items"]

    assert {row["annotationId"] for row in overview()} == {"one", "second"}
    if reason == "restricted":
        database["media"].update_one(
            {"_id": str(editor.target.media_id)},
            {"$set": {"authorizedScopes": ["read:ARNAUD-media"]}},
        )
    else:
        entries = database["annotations"].find_one(editor.target.key)["annotations"]
        key = {"_id": entries[0]["croppedSign"]["imageId"]}
        if reason == "missing":
            database["cropped_sign_images"].delete_one(key)
        else:
            database["cropped_sign_images"].update_one(
                key, {"$set": {"mediaId": "other"}}
            )
        assert [
            row["annotationId"] for row in overview() if "pcaClustering" not in row
        ] == ["second"]
    [visible] = [row for row in overview() if "pcaClustering" in row]
    assert visible["annotationId"] == "variant"
    assert visible["pcaClustering"]["isCentroid"] is False
    assert visible["mediaId"] == SECOND_PHOTO_MEDIA_ID


def test_sign_pages_resume_at_first_unreturned_image(editor, monkeypatch):
    from ebl.fragmentarium.application import cropped_annotations_service as service

    url = "/signs/KU/images"
    first, second = editor.client.simulate_get(url).json
    monkeypatch.setattr(
        service, "MAX_IMAGE_BYTES", max(len(row["image"]) for row in (first, second))
    )
    assert editor.client.simulate_get(url).status_code in (400, 422)
    assert editor.client.simulate_get(url + "?offset=-1").status_code == 400
    assert editor.client.simulate_get(url + "?offset=0").json == {
        "items": [first],
        "nextOffset": 1,
    }
    assert editor.client.simulate_get(url + "?offset=1").json == {
        "items": [second],
        "nextOffset": None,
    }
    monkeypatch.setattr(service, "MAX_IMAGE_BYTES", 1_000_000)
    monkeypatch.setattr(service, "PAGE_SIZE", 1)
    assert editor.client.simulate_get(url + "?offset=0").json == {
        "items": [first],
        "nextOffset": 1,
    }
    assert editor.client.simulate_get(url + "?offset=2").json == {
        "items": [],
        "nextOffset": None,
    }
