from typing import List, Dict
from ebl.common.query.query_result import LemmaQueryType
from ebl.common.query.util import drop_duplicates, flatten_field
from ebl.corpus.infrastructure.corpus_phrase_matcher import phrase_matches_variant


class CorpusLemmaMatcher:
    reconstruction_lemma_path = "lines.variants.reconstruction.uniqueLemma"
    manuscriptlines_lemma_path = "lines.variants.manuscripts.line.content.uniqueLemma"

    def __init__(
        self,
        pattern: List[str],
        query_type: LemmaQueryType,
    ):
        self.pattern = pattern
        self.query_type = query_type

    def build_pipeline(self, count_matches_per_item=True) -> List[Dict]:
        if len(self.pattern) == 1 and self.query_type == LemmaQueryType.AND:
            # A single term needs no chapter-level vocabulary union. Matching
            # a variant directly also avoids multiplying it by manuscript count.
            return [
                {"$match": self._create_chapter_prefilter()},
                {
                    "$project": {
                        self.reconstruction_lemma_path: 1,
                        self.manuscriptlines_lemma_path: 1,
                        "textId": 1,
                        "stage": 1,
                        "name": 1,
                    }
                },
                *self._unwind_lines(),
                {"$unwind": {"path": "$variants", "includeArrayIndex": "variantIndex"}},
                {
                    "$match": {
                        "$or": [
                            {"variants.reconstruction.uniqueLemma": self.pattern[0]},
                            {
                                "variants.manuscripts.line.content.uniqueLemma": self.pattern[
                                    0
                                ]
                            },
                        ]
                    }
                },
                *self._rejoin_lines(count_matches_per_item),
            ]
        _dispatcher = {
            LemmaQueryType.AND: self._and,
            LemmaQueryType.OR: self._or,
            LemmaQueryType.LINE: self._line,
            LemmaQueryType.PHRASE: self._phrase,
        }
        return _dispatcher[self.query_type](count_matches_per_item)

    def _rejoin_lines(self, count_matches_per_item=True) -> List[Dict]:
        return [
            {
                "$group": {
                    "_id": {
                        "stage": "$stage",
                        "name": "$name",
                        "textId": "$textId",
                        "lineIndex": "$lineIndex",
                        "variantIndex": "$variantIndex",
                    },
                }
            },
            {"$replaceRoot": {"newRoot": "$_id"}},
            {"$sort": {"lineIndex": 1, "variantIndex": 1}},
            {
                "$group": {
                    "_id": {
                        "stage": "$stage",
                        "name": "$name",
                        "textId": "$textId",
                    },
                    "lines": {"$push": "$lineIndex"},
                    "variants": {"$push": "$variantIndex"},
                    **({"matchCount": {"$sum": 1}} if count_matches_per_item else {}),
                }
            },
            {
                "$project": {
                    "_id": False,
                    "stage": "$_id.stage",
                    "name": "$_id.name",
                    "textId": "$_id.textId",
                    "lines": True,
                    "variants": True,
                    **({"matchCount": True} if count_matches_per_item else {}),
                }
            },
        ]

    def _join_vocabulary(self) -> List[dict]:
        return [
            {
                "$addFields": {
                    "reconstructionVocabulary": flatten_field(
                        "$lines.variants.reconstruction.uniqueLemma", depth=3
                    ),
                    "manuscriptLineVocabulary": flatten_field(
                        "$lines.variants.manuscripts.line.content.uniqueLemma", depth=4
                    ),
                }
            },
            {
                "$addFields": {
                    "fullVocabulary": drop_duplicates(
                        {
                            "$concatArrays": [
                                "$reconstructionVocabulary",
                                "$manuscriptLineVocabulary",
                            ]
                        }
                    )
                }
            },
        ]

    def _unwind_lines(self) -> List[dict]:
        return [
            {"$unwind": {"path": "$lines", "includeArrayIndex": "lineIndex"}},
            {
                "$project": {
                    "variants": "$lines.variants",
                    "textId": 1,
                    "stage": 1,
                    "name": 1,
                    "lineIndex": 1,
                }
            },
        ]

    def _unwind_variants(self) -> List[dict]:
        return [
            {"$unwind": {"path": "$variants", "includeArrayIndex": "variantIndex"}},
            {
                "$project": {
                    "reconstruction": "$variants.reconstruction.uniqueLemma",
                    "flatReconstruction": flatten_field(
                        "$variants.reconstruction.uniqueLemma"
                    ),
                    "manuscripts": "$variants.manuscripts",
                    "textId": 1,
                    "stage": 1,
                    "name": 1,
                    "lineIndex": 1,
                    "variantIndex": 1,
                }
            },
        ]

    def _unwind_manuscripts(self) -> List[dict]:
        return [
            {
                "$unwind": {
                    "path": "$manuscripts",
                    "includeArrayIndex": "manuscriptLineIndex",
                    "preserveNullAndEmptyArrays": True,
                }
            },
            {
                "$project": {
                    "reconstruction": 1,
                    "flatReconstruction": 1,
                    "manuscriptLine": "$manuscripts.line.content.uniqueLemma",
                    "flatManuscriptLine": flatten_field(
                        "$manuscripts.line.content.uniqueLemma"
                    ),
                    "textId": 1,
                    "stage": 1,
                    "name": 1,
                    "lineIndex": 1,
                    "variantIndex": 1,
                    "manuscriptLineIndex": 1,
                }
            },
        ]

    def _create_match_pipeline(
        self,
        chapter_query: Dict,
        line_query: Dict,
        count_matches_per_item=True,
    ) -> List[Dict]:
        return [
            {"$match": self._create_chapter_prefilter()},
            *self._join_vocabulary(),
            {"$match": chapter_query},
            {
                "$project": {
                    self.reconstruction_lemma_path: 1,
                    self.manuscriptlines_lemma_path: 1,
                    "textId": 1,
                    "stage": 1,
                    "name": 1,
                }
            },
            *self._unwind_lines(),
            *self._unwind_variants(),
            *self._unwind_manuscripts(),
            {"$match": line_query},
            *self._rejoin_lines(count_matches_per_item),
        ]

    @property
    def _flat_lemma_paths(self) -> List[str]:
        return ["flatReconstruction", "flatManuscriptLine"]

    def _create_chapter_prefilter(self) -> Dict:
        lemma_paths = [self.reconstruction_lemma_path, self.manuscriptlines_lemma_path]

        if self.query_type == LemmaQueryType.OR:
            return {"$or": [{path: {"$in": self.pattern}} for path in lemma_paths]}

        return {
            "$and": [
                {"$or": [{path: lemma} for path in lemma_paths]}
                for lemma in self.pattern
            ]
        }

    def _lemma_path_combinations(self) -> List[dict]:
        return [
            {path: lemma} for lemma in self.pattern for path in self._flat_lemma_paths
        ]

    def _and(self, count_matches_per_item=True) -> List[Dict]:
        return self._create_match_pipeline(
            {"fullVocabulary": {"$all": self.pattern}},
            {"$or": self._lemma_path_combinations()},
            count_matches_per_item,
        )

    def _or(self, count_matches_per_item=True) -> List[Dict]:
        return self._create_match_pipeline(
            {"$or": [{"fullVocabulary": lemma} for lemma in self.pattern]},
            {"$or": self._lemma_path_combinations()},
            count_matches_per_item,
        )

    def _line(self, count_matches_per_item=True) -> List[Dict]:
        return self._create_match_pipeline(
            {"fullVocabulary": {"$all": self.pattern}},
            {
                "$or": [
                    {"flatReconstruction": {"$all": self.pattern}},
                    {"flatManuscriptLine": {"$all": self.pattern}},
                ]
            },
            count_matches_per_item,
        )

    def _phrase(self, count_matches_per_item: bool = True) -> List[Dict]:
        if not self.pattern:
            return [{"$match": {"$expr": False}}]

        return [
            {"$match": self._create_chapter_prefilter()},
            *self._unwind_lines(),
            {"$unwind": {"path": "$variants", "includeArrayIndex": "variantIndex"}},
            {"$match": {"$expr": phrase_matches_variant(self.pattern)}},
            *self._rejoin_lines(count_matches_per_item),
        ]
