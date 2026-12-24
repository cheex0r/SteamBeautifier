"""Draws the icons of the settings window, so that the app needs no image files."""
from PIL import Image, ImageChops, ImageDraw, ImageFilter

GRID = 24  # The icons are designed on a grid of 24 x 24
SCALE = 4  # Drawn larger and scaled down by the window, which smooths the edges
STROKE = round(1.8 * SCALE)


def make_icon(name, color):
    """Returns a line icon as an RGBA image."""
    mask = Image.new('L', (GRID * SCALE, GRID * SCALE), 0)
    _ICONS[name](ImageDraw.Draw(mask), mask)
    icon = Image.new('RGBA', mask.size, color)
    icon.putalpha(mask)
    return icon


def make_logo(color, block_color):
    size = 28 * SCALE
    logo = Image.new('RGBA', (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(logo)
    draw.rounded_rectangle((0, 0, size - 1, size - 1), radius=7 * SCALE, fill=color)
    for box in ((7, 7, 13, 16), (15, 7, 21, 12), (15, 14, 21, 21), (7, 18, 13, 21)):
        draw.rectangle(_scale(box), fill=block_color)
    return logo


def _scale(points):
    return [value * SCALE for value in points]


def _draw_library(draw, mask):
    for box in ((4, 4, 10, 13), (14, 4, 20, 9), (14, 13, 20, 20), (4, 17, 10, 20)):
        draw.rectangle(_scale(box), outline=255, width=STROKE)


def _draw_art(draw, mask):
    draw.rectangle(_scale((3, 5, 21, 19)), outline=255, width=STROKE)
    draw.line(_scale((3, 16, 8, 11, 12, 15, 15, 12, 21, 18)), fill=255, width=STROKE, joint='curve')


def _draw_sync(draw, mask):
    # A cloud: the outline of three circles and the box between them
    for x, y, radius in ((8, 14, 4.5), (12.5, 10.5, 6), (17, 14.5, 4)):
        draw.ellipse(_scale((x - radius, y - radius, x + radius, y + radius)), fill=255)
    draw.rectangle(_scale((8, 13, 17, 18.5)), fill=255)
    inside = mask.filter(ImageFilter.MinFilter(2 * STROKE + 1))
    mask.paste(ImageChops.subtract(mask, inside))


def _draw_startup(draw, mask):
    # A power symbol. The arc starts and ends next to the line at the top
    draw.arc(_scale((4, 5, 20, 21)), start=-55, end=235, fill=255, width=STROKE)
    draw.line(_scale((12, 3, 12, 12)), fill=255, width=STROKE)


_ICONS = {'library': _draw_library, 'art': _draw_art, 'sync': _draw_sync, 'startup': _draw_startup}
