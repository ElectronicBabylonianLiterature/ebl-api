"""Optional precomputed detail images. Never decode originals on the request path."""

from collections.abc import Mapping, Sequence
from typing import Protocol

import attr

from ebl.media.domain import Media


@attr.s(auto_attribs=True, frozen=True)
class TileSet:
    width: int
    height: int
    max_divisor: int
    display_width: int
    display_height: int
    tile_size: int = 512

    def contains(self, divisor: int, x: int, y: int) -> bool:
        step = divisor * self.tile_size
        return (
            divisor in (1, 2, 4, 8)
            and divisor <= self.max_divisor
            and 0 <= x * step < self.width
            and 0 <= y * step < self.height
        )


class TileReader(Protocol):
    def available(self, items: Sequence[Media]) -> Mapping[str, TileSet]: ...

    def overview(self, media: Media) -> bytes | None: ...

    def tile(self, media: Media, divisor: int, x: int, y: int) -> bytes | None: ...
