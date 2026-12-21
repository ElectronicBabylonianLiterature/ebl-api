from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from itertools import islice

from ebl.errors import DataError
from ebl.fragmentarium.application.annotations_repository import SignMatch


def representatives(groups: Iterable[SignMatch]) -> Iterator[SignMatch]:
    """Prefer a readable centroid. Keep one fallback per script and cluster."""
    emitted: set[tuple[str, str]] = set()
    fallback: dict[tuple[str, str], SignMatch] = {}
    for group in groups:
        cluster = group.annotations[0].pca_clustering
        if not cluster:
            yield group
            continue
        key = (str(group.script), cluster.cluster_id)
        if key in emitted:
            continue
        if cluster.is_centroid:
            emitted.add(key)
            fallback.pop(key, None)
            yield group
        else:
            fallback.setdefault(key, group)
    yield from fallback.values()


@dataclass(frozen=True)
class SignImagePage:
    offset: int | None
    cursor: str | None
    limit: int
    max_bytes: int

    def __post_init__(self) -> None:
        if self.cursor is not None and self.offset is not None:
            raise DataError("Choose either cursor or offset.")

    def select(self, candidates: Iterator[SignMatch]) -> list[SignMatch]:
        start = self.offset or 0
        return list(islice(candidates, start, start + self.limit + 1))

    def response(
        self, page: Sequence[SignMatch], rows: Iterable[tuple[int, dict]]
    ) -> list[dict] | dict:
        results: list[dict] = []
        size = 0
        resume = self.limit if len(page) > self.limit else None
        for index, row in rows:
            size += len(row["image"])
            if size > self.max_bytes:
                if not results:
                    raise DataError("Sign image exceeds the response limit.")
                resume = index
                break
            results.append(row)
        if self.cursor is not None:
            return {
                "items": results,
                "nextCursor": page[resume - 1].cursor if resume else None,
            }
        if self.offset is not None:
            return {
                "items": results,
                "nextOffset": self.offset + resume if resume is not None else None,
            }
        if resume is not None:
            raise DataError(
                "Too many sign images. Request pages starting with offset=0."
            )
        return results
