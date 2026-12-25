"""The icons of the settings window. The line icons are drawn here, the app icon comes from the assets folder."""
import os
import sys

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


def get_asset_path(name):
    # The packaged app unpacks its files to a temporary folder
    folder = getattr(sys, '_MEIPASS', None) or os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..')
    return os.path.join(folder, 'assets', name)


def load_logo():
    """Returns the app icon in its version for small sizes."""
    with Image.open(get_asset_path('logo.png')) as logo:
        return logo.convert('RGBA')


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
