from typing import Any, Dict, List, Mapping, cast

from ebl.corpus.application.id_schemas import ChapterIdSchema
from ebl.corpus.application.line_schemas import LineSchema
from ebl.corpus.domain.chapter import ChapterId
from ebl.corpus.infrastructure.chapter_lines import LINE_INDEX

CHAPTER_ID_KEYS = ("textId", "stage", "name")
CHAPTER_PROJECTION = dict.fromkeys((*CHAPTER_ID_KEYS, "lines"), 1)
MESSAGE_LENGTH = 500


class ChapterProblem(ValueError):
    pass


def describe_error(error: Exception) -> str:
    return f"{type(error).__name__}: {error}"[:MESSAGE_LENGTH]


def chapter_label(chapter: Mapping[str, Any]) -> str:
    text_id = chapter.get("textId")
    if not isinstance(text_id, Mapping):
        text_id = {}
    return (
        f"{chapter.get('_id')} ({text_id.get('genre')} "
        f"{text_id.get('category')}.{text_id.get('index')} "
        f"{chapter.get('stage')} {chapter.get('name')})"
    )


def chapter_id_of(chapter: Mapping[str, Any]) -> ChapterId:
    try:
        return cast(
            ChapterId,
            ChapterIdSchema().load({key: chapter.get(key) for key in CHAPTER_ID_KEYS}),
        )
    except Exception as error:
        raise ChapterProblem(f"invalid chapter id: {describe_error(error)}") from error


def stored_lines(chapter: Mapping[str, Any]) -> List[Dict[str, Any]]:
    lines = chapter.get("lines")
    if not isinstance(lines, list):
        raise ChapterProblem("the chapter has no lines array")
    for index, line in enumerate(lines):
        if not isinstance(line, Mapping):
            raise ChapterProblem(f"line {index} is not a document")
    return lines


def chapter_id_document(chapter_id: ChapterId) -> Dict[str, Any]:
    return cast(Dict[str, Any], ChapterIdSchema().dump(chapter_id))


def expected_line_documents(chapter: Mapping[str, Any]) -> List[Dict[str, Any]]:
    chapter_id = chapter_id_document(chapter_id_of(chapter))
    return [
        {**chapter_id, LINE_INDEX: index, **line}
        for index, line in enumerate(stored_lines(chapter))
    ]


def check_lines_load(chapter: Mapping[str, Any]) -> None:
    schema = LineSchema()
    for index, line in enumerate(stored_lines(chapter)):
        try:
            schema.load(line)
        except Exception as error:
            raise ChapterProblem(
                f"line {index} cannot be read: {describe_error(error)}"
            ) from error


def checked_line_documents(chapter: Mapping[str, Any]) -> List[Dict[str, Any]]:
    documents = expected_line_documents(chapter)
    check_lines_load(chapter)
    return documents
