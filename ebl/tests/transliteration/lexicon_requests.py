from collections.abc import Callable
from dataclasses import dataclass
from time import perf_counter

from falcon import testing
import pytest

from ebl.tests.transliteration.lexicon_cases import EXPECTED
from ebl.transliteration.application.transliteration_query_factory import (
    TransliterationQueryFactory as Factory,
)
from ebl.transliteration.domain import transliteration_query as tq
from ebl.transliteration.domain.tokens import SignsCollectingVisitor

Reference = dict[tuple[str, str], dict]
Timings = dict[tuple[str, str, str], list[float]]


@dataclass(frozen=True)
class Engine:
    factory: Factory
    literal: Callable[[str, SignsCollectingVisitor], tq.LinePattern]


@dataclass(frozen=True)
class Endpoint:
    client: testing.TestClient
    path: str
    total_key: str
    route: int


@dataclass(frozen=True)
class Measurement:
    response: testing.Result
    duration: float


@dataclass(frozen=True)
class Request:
    query: str
    endpoint: Endpoint

    def measure(self, engine: Engine, monkeypatch: pytest.MonkeyPatch) -> Measurement:
        with monkeypatch.context() as patch:
            patch.setattr(tq, "_literal", engine.literal)
            patch.setattr(Factory, "create", engine.factory.create)
            start = perf_counter()
            response = self.endpoint.client.simulate_get(
                self.endpoint.path,
                params={"transliteration": self.query, "limit": "10"},
            )
            duration = (perf_counter() - start) * 1000
        assert isinstance(response, testing.Result)
        return Measurement(response, duration)

    def check(
        self, response: testing.Result, version: str, reference: Reference
    ) -> None:
        case = (self.query, self.endpoint.path, version)
        assert response.status_code == 200, case
        body = response.json
        assert isinstance(body, dict) and body["isMatchCountTotalExact"]
        counts = (body[self.endpoint.total_key], body["matchCountTotal"])
        assert counts == EXPECTED[self.query][self.endpoint.route], case
        if self.endpoint.route == 0:
            assert all(
                (int(item["museumNumber"]["number"]) - 1) % 19 for item in body["items"]
            )
        key = (self.query, self.endpoint.path)
        assert reference.setdefault(key, body) == body, case
