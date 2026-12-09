from typing import Any, Dict, List, Optional

from ebl.corpus.infrastructure.manuscript_lemma_filter import (
    filter_manuscripts_by_lemma,
)
from ebl.corpus.infrastructure.queries import (
    MANUSCRIPT_LINE_LEMMA_PATH,
    RECONSTRUCTION_LEMMA_PATH,
    join_text_title,
)
from ebl.transliteration.domain.genre import Genre
from ebl.transliteration.infrastructure.collections import CHAPTERS_COLLECTION

LEMMA_SEARCH_LIMIT_PER_GENRE = 10


def lemma_search_query(lemma: str, genre: Optional[Genre] = None) -> Dict[str, Any]:
    query: Dict[str, Any] = {
        "$or": [
            {RECONSTRUCTION_LEMMA_PATH: lemma},
            {MANUSCRIPT_LINE_LEMMA_PATH: lemma},
        ],
    }
    if genre is not None:
        query["textId.genre"] = genre.value
    return query


def _variant_manuscript_ids() -> Dict:
    return {
        "$reduce": {
            "input": "$lines.variants.manuscripts.manuscriptId",
            "initialValue": [],
            "in": {"$setUnion": ["$$value", {"$ifNull": ["$$this", []]}]},
        }
    }


def keep_manuscripts_of_line() -> Dict:
    return {
        "$set": {
            "manuscripts": {
                "$let": {
                    "vars": {"ids": _variant_manuscript_ids()},
                    "in": {
                        "$filter": {
                            "input": {"$ifNull": ["$manuscripts", []]},
                            "as": "manuscript",
                            "cond": {"$in": ["$$manuscript.id", "$$ids"]},
                        }
                    },
                }
            }
        }
    }


def _genre_pipeline(lemma: str, genre: Genre) -> List[Dict]:
    query = lemma_search_query(lemma, genre)
    return [
        {"$match": query},
        {
            "$project": {
                "_id": False,
                "lines": True,
                "name": True,
                "stage": True,
                "textId": True,
                "manuscripts": True,
            }
        },
        {"$unwind": "$lines"},
        {"$match": query},
        {"$limit": LEMMA_SEARCH_LIMIT_PER_GENRE},
        filter_manuscripts_by_lemma(lemma),
        keep_manuscripts_of_line(),
        join_text_title(),
        {
            "$project": {
                "textId": True,
                "textName": {"$first": "$textName.name"},
                "chapterName": "$name",
                "stage": True,
                "line": "$lines",
                "manuscripts": True,
            }
        },
    ]


def lemma_search_pipeline(lemma: str, genre: Optional[Genre] = None) -> List[Dict]:
    """Up to LEMMA_SEARCH_LIMIT_PER_GENRE lines for the genre, or for each genre.

    Each genre is a separate indexed, limited branch, so the search stops
    reading chapters as soon as a genre has enough lines.
    """
    if genre is not None:
        return _genre_pipeline(lemma, genre)
    first, *others = list(Genre)
    return [
        *_genre_pipeline(lemma, first),
        *(
            {
                "$unionWith": {
                    "coll": CHAPTERS_COLLECTION,
                    "pipeline": _genre_pipeline(lemma, other),
                }
            }
            for other in others
        ),
    ]
