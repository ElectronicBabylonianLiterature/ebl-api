from dataclasses import dataclass, field
from io import BytesIO
from struct import unpack_from

from PIL import ImageCms

MAX_PROFILE_BYTES = 1024 * 1024


class UnsupportedTileSourceError(ValueError):
    pass


class InvalidTileProfileError(UnsupportedTileSourceError):
    pass


def _validate_tags(profile: bytes) -> None:
    count = int.from_bytes(profile[128:132], "big")
    table_end = 132 + count * 12
    if not count or table_end > len(profile):
        raise InvalidTileProfileError("Invalid ICC tag table")
    for start in range(132, table_end, 12):
        offset, size = unpack_from(">II", profile, start + 4)
        if offset < table_end or size < 8 or offset + size > len(profile):
            raise InvalidTileProfileError("Invalid ICC tag range")


def _validate_rgb(profile: bytes, components: int) -> None:
    if len(profile) < 132 or int.from_bytes(profile[:4], "big") != len(profile):
        raise InvalidTileProfileError("Invalid ICC profile length")
    if profile[36:40] != b"acsp":
        raise InvalidTileProfileError("Invalid ICC profile signature")
    if components != 3 or profile[16:20] != b"RGB ":
        raise InvalidTileProfileError("ICC profile incompatible with RGB tiles")
    _validate_tags(profile)
    try:
        source = ImageCms.ImageCmsProfile(BytesIO(profile))
        ImageCms.buildTransform(source, ImageCms.createProfile("sRGB"), "RGB", "RGB")
    except (ImageCms.PyCMSError, OSError, ValueError) as error:
        raise InvalidTileProfileError("Unusable RGB ICC profile") from error


@dataclass
class TileProfile:
    chunks: dict[int, bytes] = field(default_factory=dict)
    count: int = 0
    size: int = 0

    def add(self, data: bytes) -> None:
        if len(data) <= 14 or data[11] != 0:
            raise InvalidTileProfileError("Invalid ICC segment")
        index, count = data[12:14]
        if not 1 <= index <= count or index in self.chunks:
            raise InvalidTileProfileError("Invalid ICC sequence")
        if self.count and self.count != count:
            raise InvalidTileProfileError("Conflicting ICC segment counts")
        self.size += len(data) - 14
        if self.size > MAX_PROFILE_BYTES:
            raise UnsupportedTileSourceError("JPEG tile ICC profile exceeds 1 MiB")
        self.count = count
        self.chunks[index] = data[14:]

    def assemble(self, components: int) -> bytes | None:
        if not self.count:
            return None
        if len(self.chunks) != self.count:
            raise InvalidTileProfileError("Incomplete ICC profile")
        profile = b"".join(self.chunks[i] for i in sorted(self.chunks))
        _validate_rgb(profile, components)
        return profile
