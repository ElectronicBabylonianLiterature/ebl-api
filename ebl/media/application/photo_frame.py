from PIL import Image


def validate_photo_frame(image: Image.Image) -> None:
    if max(image.size) > 65535 or getattr(image, "n_frames", 1) != 1:
        raise ValueError("Expected a single photo frame with sides up to 65535 pixels.")


def photo_orientation(image: Image.Image) -> int:
    orientation = image.getexif().get(274, 1)
    if not isinstance(orientation, int) or orientation not in range(1, 9):
        raise ValueError("Invalid photo orientation.")
    return orientation
