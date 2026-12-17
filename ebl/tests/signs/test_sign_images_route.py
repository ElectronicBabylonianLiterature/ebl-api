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
