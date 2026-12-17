"""Opt-in paired API benchmark. See the eBL backend guide on positional search."""

from collections import defaultdict
import json
from math import ceil
import os
from pathlib import Path
import random
from statistics import median
from time import perf_counter


from pymongo.database import Database

from ebl.common.domain.scopes import Scope
from ebl.errors import NotFoundError
from ebl.fragmentarium.infrastructure.canonical_signs import (
    CODES,
    INDEX,
    QUERY_COLLATION,
    candidate_stages,
    stored_with_signs,
)
from ebl.io.fragments.canonical_index import set_guard
from ebl.signs.infrastructure.mongo_sign_repository import MongoSignRepository
from ebl.transliteration.application.text_schema import TextSchema
from ebl.transliteration.application.transliteration_query_factory import (
    TransliterationQueryFactory as Factory,
)
from ebl.transliteration.domain import transliteration_query as tq
from ebl.transliteration.domain.atf_parsers.lark_parser import parse_atf_lark
from ebl.transliteration.domain.sign import Sign, SignName
from ebl.transliteration.domain.standardization import Standardization, is_splittable
from ebl.transliteration.domain.tokens import SignsCollectingVisitor

# Expected (documents, hits) for Library and (chapters, variants) for Corpus.
# Enumerated from the eight templates independently of the query implementation.
EXPECTED = {
    "*": ((1455, 5820), (96, 384)),
    "?": ((1455, 5820), (96, 384)),
    "KUR": ((182, 182), (24, 24)),
    "[ma|ti] šu": ((909, 909), (72, 108)),
    "[ud|ta|nu] ma": ((545, 545), (60, 72)),
    "[ud|ta|nu] ma\nki * ba": ((182, 182), (24, 48)),
    "an": ((546, 546), (60, 72)),
    "ana ma šu": ((181, 181), (24, 24)),
    "ba ? ta": ((546, 546), (72, 72)),
    "ba ma ba ma": ((181, 181), (24, 24)),
    "dingir": ((546, 546), (60, 72)),
    "gid₂": ((364, 364), (36, 36)),
    "gi₆": ((182, 182), (24, 24)),
    "ki * ba": ((363, 363), (48, 48)),
    "ki du u ba": ((363, 363), (48, 48)),
    "kur": ((182, 182), (24, 24)),
    "ma": ((1273, 2363), (96, 240)),
    "ma\nma": ((363, 363), (48, 96)),
    "ma ma ma": ((182, 182), (24, 24)),
    "ma šu\nba": ((545, 545), (48, 108)),
    "ma-ta": ((182, 182), (24, 24)),
    "ma/ti šu": ((0, 0), (0, 0)),
    "mu ta ma": ((181, 181), (24, 24)),
    "na na na": ((182, 182), (24, 24)),
    "ti ba na": ((182, 182), (24, 24)),
    "ti₂": ((182, 182), (24, 24)),
    "tu₂": ((364, 364), (48, 48)),
    "u₄": ((364, 364), (48, 48)),
    "|U.BA|": ((545, 545), (60, 72)),
    "še": ((364, 364), (36, 48)),
    "šu": ((1091, 1091), (84, 132)),
}

TEMPLATES = [
    ["ana ma šu", "ba ma ba ma", "ki du u ba", "mu ta ma"],
    ["ma ma ma", "ta ma", "ki du u ba", "ti ba na"],
    ["an dingir še", "gi₆ u₄ tu₂", "mu gid₂ ta", "ma šu"],
    ["na na na", "ma/ti šu", "ba mu ta", "ti₂ ma"],
    ["ki ma nu ma", "u ba", "ma-ta", "an ti"],
    ["ma šu", "ba nu ta", "an še gid₂", "na ta mu"],
    ["kur ma", "u₄ ta", "ti šu", "ma ma"],
    ["nu ta en", "ti ta mu", "ba šu ta", "ki du"],
]


def _seed(db: Database, repo: MongoSignRepository) -> None:
    factory = Factory(repo)
    docs = []
    for lines in TEMPLATES:
        text = TextSchema().dump(
            parse_atf_lark(
                "\n".join(f"{i + 1}. {line}" for i, line in enumerate(lines))
            )
        )
        compiled = factory.create("\n".join(lines)).lines
        stream = "\n".join(" ".join(step.text for step in row) for row in compiled)
        docs.append(stored_with_signs({"signs": stream, "text": text}))
    for start in range(0, 1536, 128):
        db.fragments.insert_many(
            [
                {
                    **docs[i % len(docs)],
                    "_id": f"X.{i + 1}",
                    "museumNumber": {"prefix": "X", "number": str(i + 1), "suffix": ""},
                    "_sortKey": i,
                    "authorizedScopes": (
                        [str(Scope.READ_CAIC_FRAGMENTS)] if i % 19 == 0 else []
                    ),
                }
                for i in range(start, start + 128)
            ]
        )
    db.fragments.create_index(CODES, name=INDEX, collation=QUERY_COLLATION)
    set_guard(db.fragments, False)
    set_guard(db.fragments, True)
    assert candidate_stages(db.fragments, factory.create("ma").lines)
    lines = [
        {
            "variants": [
                {
                    "manuscripts": [
                        {"manuscriptId": j, "line": {"type": "TextLine"}}
                        for j in (1, 2)
                    ]
                }
            ]
        }
        for _ in range(4)
    ]
    db.chapters.insert_many(
        [
            {
                "_id": i,
                "textId": {"genre": "L", "category": 1, "index": i + 1},
                "name": f"Tablet {i + 1}",
                "stage": "Old Babylonian",
                "lines": lines,
                "manuscripts": [{"id": 1}, {"id": 2}],
                "signs": [
                    docs[i % len(docs)]["signs"],
                    docs[(i + 3) % len(docs)]["signs"],
                ],
            }
            for i in range(96)
        ]
    )


LETTERS = frozenset("aāâbdeēêfgĝhiīîyklmnpqrsṣštṭuūûwzḫ")
SUBSCRIPTS = str.maketrans("0123456789", "₀₁₂₃₄₅₆₇₈₉")
parse_literal = tq._literal


class TrialLexicon(MongoSignRepository):
    """Fixed test snapshot. Only the benchmark injects it into a query factory."""

    def __init__(self, database: Database) -> None:
        super().__init__(database)
        self.names = {sign.name: sign for sign in self.find_many({})}
        self.readings: dict[tuple[str, int | None], dict[SignName, Sign]] = {}
        for sign in self.names.values():
            for value in sign.values:
                key = (value.value, value.sub_index)
                self.readings.setdefault(key, {})[sign.name] = sign

        self.compiled: dict[str, tq.Step] = {}
        for (text, index), options in self.readings.items():
            if len(options) != 1 or not text or not set(text) <= LETTERS:
                continue
            sign = next(iter(options.values()))
            if index is None or index < 1 or is_splittable(sign.name):
                continue
            suffix = "" if index == 1 else str(index).translate(SUBSCRIPTS)
            self.compiled[text + suffix] = tq.Step(
                "sign", Standardization.of_sign(sign).deep
            )

    def find(self, name: SignName) -> Sign:
        if name not in self.names:
            raise NotFoundError()
        return self.names[name]

    def search(self, reading: str, sub_index: int | None = None) -> Sign | None:
        signs = self.readings.get((reading, sub_index), {})
        # MongoDB distinguishes omitted subIndex from explicit null.
        if sub_index is None or len(signs) > 1:
            return super().search(reading, sub_index)
        return next(iter(signs.values()), None)

    def compile_literal(
        self, text: str, visitor: SignsCollectingVisitor
    ) -> tq.LinePattern:
        stripped = text.strip(" -.\t")
        if not stripped:
            return ()
        words = stripped.split(" ")
        if all(word in self.compiled for word in words):
            return tuple(self.compiled[word] for word in words)
        return parse_literal(text, visitor)


def _signs(database: Database) -> TrialLexicon:
    path = Path(__file__).parents[1] / "atf_importer/test_data/signs.json"
    fields = {"_id", "values", "lists", "unicode"}
    database.signs.insert_many(
        [
            {k: v for k, v in row.items() if k in fields}
            for row in json.loads(path.read_text(encoding="utf-8"))
        ]
    )
    if os.environ.get("LEXICON_CREATE_INDEX") == "1":
        database.signs.create_index([("values.value", 1), ("values.subIndex", 1)])
    print("Sign indexes:", database.signs.index_information())
    return TrialLexicon(database)


def test_lexicon_api(database, client, guest_client, monkeypatch):
    """Use a disposable pytest database and measure warm requests serially."""
    rounds = int(os.environ.get("LEXICON_ROUNDS", "5"))
    assert rounds >= 0
    repo = MongoSignRepository(database)
    lexicon = _signs(database)
    assert {"ma", "gi₆", "še"} <= lexicon.compiled.keys()
    assert "ti₂" not in lexicon.compiled
    _seed(database, repo)
    print(f"{len(lexicon.compiled)} precompiled readings")
    endpoints = [
        (guest_client, "/fragments/query", "totalDocuments"),
        (client, "/corpus/query", "totalChapters"),
    ]
    engines = {
        "positional": (Factory(repo), parse_literal),
        "production": (Factory(repo, use_lexicon=True), parse_literal),
        "lookup": (Factory(lexicon), parse_literal),
        "compiled": (Factory(lexicon), lexicon.compile_literal),
    }
    rng = random.Random(416)
    reference = {}
    timings = defaultdict(list)
    for iteration in range(rounds + 1):
        order = [
            (query, route) for query in EXPECTED for route in range(len(endpoints))
        ]
        rng.shuffle(order)
        for query, route in order:
            api, path, total_key = endpoints[route]
            versions = list(engines)
            if iteration:
                rng.shuffle(versions)
            for version in versions:
                factory, literal = engines[version]
                # Bind the original method before replacing it on the class.
                with monkeypatch.context() as patch:
                    patch.setattr(tq, "_literal", literal)
                    patch.setattr(Factory, "create", factory.create)
                    start = perf_counter()
                    response = api.simulate_get(
                        path, params={"transliteration": query, "limit": "10"}
                    )
                    duration = (perf_counter() - start) * 1000
                assert response.status_code == 200, (query, path, version)
                body = response.json
                assert body["isMatchCountTotalExact"]
                assert (body[total_key], body["matchCountTotal"]) == EXPECTED[query][
                    route
                ], (query, path, version)
                if route == 0:
                    assert all(
                        (int(item["museumNumber"]["number"]) - 1) % 19
                        for item in body["items"]
                    )
                assert reference.setdefault((query, path), body) == body, (
                    query,
                    path,
                    version,
                )
                if iteration:
                    family = "wildcard" if query in ("*", "?") else "other"
                    timings[path, version, family].append(duration)
        print(f"Finished round {iteration} (round 0 is warm-up)")
    for (path, version, family), samples in sorted(timings.items()):
        p95 = sorted(samples)[ceil(len(samples) * 0.95) - 1]
        print(
            f"{path} {version} {family} p50 {median(samples):.2f} ms "
            f"p95 {p95:.2f} ms across {len(samples)} requests"
        )
