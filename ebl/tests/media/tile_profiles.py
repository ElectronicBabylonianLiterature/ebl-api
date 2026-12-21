from PIL import ImageCms


def rgb_profile(size: int | None = None) -> bytes:
    profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    if size is None:
        return profile
    return size.to_bytes(4, "big") + profile[4:].ljust(size - 4, b"\0")
