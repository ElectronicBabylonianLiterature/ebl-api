import pytest

from ebl.fragmentarium.application import cropped_annotations_service as service
from ebl.tests.fragmentarium.annotation_support import Editor, box, disable_legacy


@pytest.fixture
def database(transactional_database):
    return transactional_database


@pytest.fixture
def editor(database, context, monkeypatch):
    disable_legacy(context, monkeypatch)
    editor = Editor(database, context, atf="1. ku\n2. ku\n3. ku")
    assert editor.post([box(), box("second", 40, line=1)]).status_code == 200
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
@pytest.mark.parametrize("paging", ["offset=0", "cursor=start"])
def test_overview_keeps_public_variant_when_centroid_unavailable(
    editor, database, reason, paging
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
            f"/signs/KU/images?centroids_only=true&include_unclustered=true&{paging}"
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


def test_cursor_survives_annotation_removal_and_insertion(editor, monkeypatch):
    monkeypatch.setattr(service, "PAGE_SIZE", 1)
    url = "/signs/KU/images"
    first = editor.client.simulate_get(url, params={"cursor": "start"}).json
    assert [row["annotationId"] for row in first["items"]] == ["one"]
    assert first["nextCursor"]
    assert (
        editor.post([box("second", 40, line=1), box("before")], version=1).status_code
        == 200
    )
    last = editor.client.simulate_get(url, params={"cursor": first["nextCursor"]}).json
    assert [row["annotationId"] for row in last["items"]] == ["second"]
    assert last["nextCursor"] is None


def test_overview_cursor_groups_members_and_resumes_after_size_limit(
    editor, database, monkeypatch
):
    url = "/signs/KU/images"
    entries = [box("variant"), box("one", 40, line=1), box("z", 70, line=2)]
    assert editor.post(entries, version=1).status_code == 200
    cluster = {
        "clusterId": "a",
        "clusterRank": 0,
        "form": "canonical",
        "clusterSize": 2,
        "isMain": True,
    }
    database["annotations"].update_one(
        {},
        {
            "$set": {
                "annotations.0.pcaClustering": dict(cluster, isCentroid=False),
                "annotations.1.pcaClustering": dict(cluster, isCentroid=True),
            }
        },
    )
    params = {
        "cursor": "start",
        "centroids_only": "true",
        "include_unclustered": "true",
    }
    rows = editor.client.simulate_get(url, params=params).json["items"]
    assert sorted(row["annotationId"] for row in rows) == ["one", "z"]
    monkeypatch.setattr(
        service, "MAX_IMAGE_BYTES", max(len(row["image"]) for row in rows)
    )
    first = editor.client.simulate_get(url, params=params).json
    assert first["items"] == rows[:1]
    params["cursor"] = first["nextCursor"]
    assert editor.client.simulate_get(url, params=params).json == {
        "items": rows[1:],
        "nextCursor": None,
    }

    def variants_page(cursor):
        return editor.client.simulate_get(
            url + "/cluster/a",
            params={
                "cursor": cursor,
                "script": editor.fragment.script.period.long_name,
            },
        ).json

    variants = variants_page("start")
    second = variants_page(variants["nextCursor"])
    assert [row["annotationId"] for row in variants["items"] + second["items"]] == [
        "one",
        "variant",
    ]
    assert second["nextCursor"] is None


@pytest.mark.parametrize(
    "params",
    [
        {"cursor": "start", "offset": 1},
        {"cursor": "!"},
        {"cursor": "e30="},
        {"cursor": "WyJhIiwiYiIsIlx1ZDgwMCJd"},
    ],
)
def test_bad_sign_image_cursor(editor, params):
    assert editor.client.simulate_get(
        "/signs/KU/images", params=params
    ).status_code in (400, 422)
