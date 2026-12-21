import argparse
import json
import runpy
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import List

import pytest

from ebl import app
from ebl.errors import ConflictError
from ebl.fragmentarium import retrieve_annotations, retrieve_annotations_helpers
from ebl.fragmentarium.application.annotation_target import AnnotationTarget
from ebl.fragmentarium.domain.annotation import AnnotationValueType
from ebl.tests.media.factories import DEFAULT_MEDIA_ID
from ebl.transliteration.domain.museum_number import MuseumNumber

ANNOTATIONS_JSON = Path("ebl/fragmentarium/annotations.json")
MODULE = "ebl.fragmentarium.retrieve_annotations"


class _Recorder:
    def __init__(self) -> None:
        self.collections: List[list] = []
        self.filters: List[list] = []

    def create_annotations(self, collection, _oa, _oi, _photos, to_filter=()) -> None:
        self.collections.append(list(collection))
        self.filters.append(list(to_filter))


@pytest.fixture
def cli(monkeypatch, database, annotations_repository):
    recorder = _Recorder()
    finished = json.loads(ANNOTATIONS_JSON.read_text(encoding="utf-8"))["finished"]
    annotations = [
        AnnotationTarget.parse(MuseumNumber.of(number), DEFAULT_MEDIA_ID, "rev")
        for number in (finished[0], "TEST.2")
    ]
    database["annotations"].insert_many(
        [
            {**target.key, "revision": target.revision, "annotations": [{}]}
            for target in annotations
        ]
    )
    context = SimpleNamespace(
        annotations_repository=annotations_repository, media=object()
    )
    monkeypatch.setattr(app, "create_context", lambda: context)
    monkeypatch.setattr(retrieve_annotations, "create_context", lambda: context)
    for module in (retrieve_annotations, retrieve_annotations_helpers):
        monkeypatch.setattr(
            module, "create_annotations", recorder.create_annotations, raising=False
        )
        monkeypatch.setattr(
            module, "write_fragment_numbers", lambda *a, **k: None, raising=False
        )
        monkeypatch.setattr(
            module, "create_directory", lambda *a, **k: None, raising=False
        )
    return recorder, annotations


def test_the_finished_filter_keeps_only_listed_fragments(cli) -> None:
    recorder, annotations = cli

    retrieve_annotations.main(["-oa", "/out/a", "-oi", "/out/i", "-f", "finished"])

    assert recorder.collections == [[annotations[0]]]


def test_the_unfinished_filter_keeps_only_unlisted_fragments(cli) -> None:
    recorder, annotations = cli

    retrieve_annotations.main(["-oa", "/out/a", "-oi", "/out/i", "-f", "unfinished"])

    assert recorder.collections == [[annotations[1]]]


def test_an_unknown_filter_is_rejected(cli) -> None:
    with pytest.raises(argparse.ArgumentError, match="Filter has to be either"):
        retrieve_annotations.main(["-oa", "/out/a", "-oi", "/out/i", "-f", "bogus"])


@pytest.mark.parametrize("name", ["finished", "selected", "unfinished"])
def test_filter_precedes_historical_binding_checks(
    cli, database, tmp_path, monkeypatch, name
) -> None:
    recorder, annotations = cli
    monkeypatch.chdir(tmp_path)
    ANNOTATIONS_JSON.parent.mkdir(parents=True)
    first = str(annotations[0].number)
    config = {"finished": [first], "selected": [first]}
    ANNOTATIONS_JSON.write_text(json.dumps(config), encoding="utf-8")
    expected, unresolved = annotations[::-1] if name == "unfinished" else annotations
    database["annotations"].update_one(unresolved.key, {"$unset": {"mediaId": ""}})
    retrieve_annotations.main(["-f", name])
    assert recorder.collections == [[expected]]
    with pytest.raises(ConflictError):
        retrieve_annotations.main([])
    database["annotations"].update_one(expected.key, {"$unset": {"revision": ""}})
    with pytest.raises(ConflictError):
        retrieve_annotations.main(["-f", name])
    assert recorder.collections == [[expected]]


def test_empty_or_missing_selection_never_exports_all(cli, tmp_path, monkeypatch):
    recorder, _ = cli
    monkeypatch.chdir(tmp_path)
    ANNOTATIONS_JSON.parent.mkdir(parents=True)
    ANNOTATIONS_JSON.write_text("{}", encoding="utf-8")
    with pytest.raises(argparse.ArgumentError, match="selected"):
        retrieve_annotations.main(["-f", "selected"])
    for selected in ([], ["ABSENT.1"]):
        ANNOTATIONS_JSON.write_text(
            json.dumps({"selected": selected}), encoding="utf-8"
        )
        retrieve_annotations.main(["-f", "selected"])
    assert recorder.collections == [[], []]


def test_classification_filters_more_annotation_types(cli) -> None:
    recorder, _ = cli

    retrieve_annotations.main(["-oa", "/out/a", "-oi", "/out/i", "-c"])
    classification = recorder.filters[-1]

    retrieve_annotations.main(["-oa", "/out/a", "-oi", "/out/i"])
    detection = recorder.filters[-1]

    assert AnnotationValueType.SURFACE_AT_LINE in classification
    assert AnnotationValueType.SURFACE_AT_LINE not in detection
    assert set(detection) < set(classification)


def test_no_mongo_fallback_when_configuration_is_missing(monkeypatch, cli) -> None:
    monkeypatch.delenv("MONGODB_URI", raising=False)
    monkeypatch.setattr(
        retrieve_annotations,
        "create_context",
        lambda: (_ for _ in ()).throw(KeyError("EBL_AI_API")),
    )

    with pytest.raises(KeyError, match="EBL_AI_API"):
        retrieve_annotations.main(["-oa", "/out/a", "-oi", "/out/i"])


def test_running_the_module_as_a_script_invokes_main(monkeypatch, cli) -> None:
    recorder, annotations = cli
    monkeypatch.setattr(sys, "argv", [MODULE, "-oa", "/out/a", "-oi", "/out/i"])

    runpy.run_module(MODULE, run_name="__main__")

    assert recorder.collections[-1] == annotations
