"""Optional precomputed detail images. Never decode originals on the request path."""

from abc import ABC, abstractmethod
from collections.abc import Iterator, Mapping, Sequence, Set
from hashlib import sha256
from typing import NamedTuple

import attr

from ebl.media.domain import Media

TilePosition = tuple[int, int]


class ThumbnailDimensions(NamedTuple):
    width: int
    height: int


ThumbnailSizes = Mapping[str, ThumbnailDimensions]


def revision_for(media: Media) -> str:
    checksum = media.representations.original.checksum
    identity = f"{media.id}:{checksum.value if checksum else ''}"
    return sha256(identity.encode("ascii")).hexdigest()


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


class PinnedTiles(ABC):
    """Verified immutable generation for annotation operations."""

    info: TileSet

    @abstractmethod
    def native(self, x: int, y: int) -> bytes:
        raise NotImplementedError

    @abstractmethod
    def native_sizes(self, positions: Set[TilePosition]) -> Iterator[int]:
        """Return encoded lengths without transferring the native PNGs."""
        raise NotImplementedError

    @abstractmethod
    def native_tiles(
        self, positions: Set[TilePosition]
    ) -> Iterator[tuple[TilePosition, bytes]]:
        """Yield each requested position and its verified PNG exactly once."""
        raise NotImplementedError

    @abstractmethod
    def overview(self) -> bytes:
        raise NotImplementedError

    @abstractmethod
    def verify_current(self) -> None:
        raise NotImplementedError


class TileReader(ABC):
    def pin(self, media: Media) -> PinnedTiles:
        raise ValueError("Rebuild verified tiles before annotating this photo.")

    @abstractmethod
    def available(self, items: Sequence[Media]) -> Mapping[str, TileSet]:
        """Return published sets matching each current original, keyed by media ID."""
        raise NotImplementedError

    @abstractmethod
    def overview(self, media: Media) -> bytes | None:
        """Return the published JPEG overview, or None to use the stored display."""
        raise NotImplementedError

    @abstractmethod
    def tile(self, media: Media, divisor: int, x: int, y: int) -> bytes | None:
        """Return the requested PNG, or None for absent or out-of-range tiles."""
        raise NotImplementedError

    def thumbnail_sizes(self, items: Sequence[Media]) -> ThumbnailSizes:
        """Sizes of published small JPEGs for photos without a stored thumbnail."""
        return {}

    def thumbnail(self, media: Media) -> bytes | None:
        return None
