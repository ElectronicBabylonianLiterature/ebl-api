"""Normalize display pixels without copying camera or location metadata."""

from functools import lru_cache
from io import BytesIO

from PIL import Image, ImageCms


@lru_cache(maxsize=4)
def _transform(profile: bytes, mode: str) -> ImageCms.ImageCmsTransform:
    return ImageCms.buildTransform(
        ImageCms.ImageCmsProfile(BytesIO(profile)),
        ImageCms.createProfile("sRGB"),
        mode,
        "RGBA" if mode == "RGBA" else "RGB",
    )


def _apply_profile(image: Image.Image, profile: bytes) -> Image.Image:
    try:
        return _transform(profile, image.mode).apply(image)
    except (ImageCms.PyCMSError, OSError, ValueError):
        return image


def display_pixels(image: Image.Image) -> Image.Image:
    profile = image.info.get("icc_profile")
    if image.mode in ("P", "PA") or "transparency" in image.info:
        image = image.convert("RGBA")
    if profile and image.mode in ("RGB", "RGBA", "L", "CMYK"):
        image = _apply_profile(image, profile)
    if image.mode == "CMYK":
        image = image.convert("RGB")
    image.info.clear()
    return image
