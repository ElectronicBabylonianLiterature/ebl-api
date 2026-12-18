"""Half-open rectangles in the upright, full-resolution pixel grid."""

Size = tuple[int, int]
Box = tuple[int, int, int, int]
GeometryValues = tuple[float, float, float, float]


def edges(size: Size, geometry: GeometryValues) -> Box:
    width, height = size
    x, y, w, h = geometry
    return (
        round(x / 100 * width),
        round(y / 100 * height),
        round((x + w) / 100 * width),
        round((y + h) / 100 * height),
    )
