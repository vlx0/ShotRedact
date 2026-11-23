"""Map editor gestures and bounded preview tiles to original image pixels."""
from dataclasses import dataclass
import math

from PIL import Image


def clamp(value, lower, upper):
    return max(lower, min(value, upper))


@dataclass(frozen=True)
class View:
    origin: tuple
    scale: tuple
    image_size: tuple
    canvas_size: tuple

    def point(self, x, y):
        left, top = self.origin
        sx, sy = self.scale
        return (clamp((x - left) / sx, 0, self.image_size[0]),
                clamp((y - top) / sy, 0, self.image_size[1]))

    def screen_box(self, box):
        left, top = self.origin
        sx, sy = self.scale
        return (left + box[0] * sx, top + box[1] * sy,
                left + box[2] * sx, top + box[3] * sy)

    def contains(self, x, y):
        width, height = self.image_size
        x1, y1, x2, y2 = self.screen_box((0, 0, width, height))
        return x1 <= x < x2 and y1 <= y < y2


def fit_scale(image_size, canvas_size):
    width, height = image_size
    cw, ch = canvas_size
    return min(1.0, max(1, cw - 12) / width, max(1, ch - 12) / height)


def make_view(image_size, canvas_size, zoom, center=None):
    width, height = image_size
    cw, ch = canvas_size
    pw, ph = max(1, round(width * zoom)), max(1, round(height * zoom))
    sx, sy = pw / width, ph / height
    cx, cy = center if center is not None else (width / 2, height / 2)
    x = (cw - pw) // 2 if pw <= cw - 12 else round(clamp(cw / 2 - cx * sx, cw - pw - 6, 6))
    y = (ch - ph) // 2 if ph <= ch - 12 else round(clamp(ch / 2 - cy * sy, ch - ph - 6, 6))
    return View((x, y), (sx, sy), image_size, canvas_size)


def render_tile(image, view, marks=()):
    cw, ch = view.canvas_size
    width, height = view.image_size
    left, top, right, bottom = map(round, view.screen_box((0, 0, width, height)))
    x1, y1, x2, y2 = max(0, left), max(0, top), min(cw, right), min(ch, bottom)
    if x2 <= x1 or y2 <= y1:
        return None, (0, 0)
    u1, v1 = view.point(x1, y1)
    u2, v2 = view.point(x2, y2)
    rx, ry = image.width / width, image.height / height
    tile = image.resize((x2 - x1, y2 - y1), Image.Resampling.BILINEAR,
                        box=(u1 * rx, v1 * ry, min(image.width, u2 * rx), min(image.height, v2 * ry)))
    for mark in marks:
        a, b, c, d = view.screen_box(mark.box)
        region = (max(0, math.floor(a) - x1), max(0, math.floor(b) - y1),
                  min(tile.width, math.ceil(c) - x1), min(tile.height, math.ceil(d) - y1))
        if region[0] >= region[2] or region[1] >= region[3]:
            continue
        tile.paste((0, 0, 0), region)
    return tile, (x1, y1)


def dragged_box(operation, start, current, original, corner, bounds):
    width, height = bounds
    if operation == 'move':
        x1, y1, x2, y2 = original
        dx = clamp(round(current[0] - start[0]), -x1, width - x2)
        dy = clamp(round(current[1] - start[1]), -y1, height - y2)
        return x1 + dx, y1 + dy, x2 + dx, y2 + dy
    if operation == 'resize':
        x1, y1, x2, y2 = original
        fixed_x = x2 if corner[0] == 'w' else x1
        fixed_y = y2 if corner[1] == 'n' else y1
    else:
        fixed_x, fixed_y = start
    left, right = sorted((clamp(fixed_x, 0, width), clamp(current[0], 0, width)))
    top, bottom = sorted((clamp(fixed_y, 0, height), clamp(current[1], 0, height)))
    left, top, right, bottom = math.floor(left), math.floor(top), math.ceil(right), math.ceil(bottom)
    if right - left < 2 or bottom - top < 2:
        return None
    return left, top, right, bottom
