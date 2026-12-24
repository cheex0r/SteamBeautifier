import argparse
import os
import requests

from PIL import Image
from PIL.PngImagePlugin import PngInfo
from io import BytesIO

from api_proxies.constants import REQUEST_TIMEOUT
from filemanagers.atomic_file import replace_when_complete
from steam.steam_image_handler import find_artwork_files, get_artwork_key


# Saved in the images with the name of the artwork, so that they never replace an image that the user chose
GENERIC_ARTWORK_MARK = 'Downloaded by Steam Beautifier for {}.'


def get_generic_artwork_mark(name):
    """name: The file name without extension, such as "123p"."""
    return GENERIC_ARTWORK_MARK.format(name)


def is_generic_artwork(image, name):
    """
    Returns True if save_image_as_png downloaded the image (path or content) for this artwork. If the user picks
    it for another one, it is a normal choice.
    """
    if not isinstance(image, bytes):
        with open(image, 'rb') as f:
            image = f.read()
    return get_generic_artwork_mark(name).encode() in image


def is_unmarked_generic_artwork(image):
    """
    Returns True if the image (path or content) looks like one that version 1.2.1 or older downloaded. They saved a PNG with the default
    settings of Pillow and without a mark. An image that the user chose can look the same.
    """
    with BytesIO(image) if isinstance(image, bytes) else open(image, 'rb') as f:
        if f.read(8) != b'\x89PNG\r\n\x1a\n':
            return False
        sizes = []
        while len(header := f.read(8)) == 8:
            size, kind = int.from_bytes(header[:4], 'big'), header[4:]
            if kind not in (b'IHDR', b'PLTE', b'tRNS', b'iCCP', b'IDAT', b'IEND'):
                return False
            start = f.tell()
            if kind == b'IDAT':
                if not sizes and f.read(2) != b'\x78\x9c':  # Another compression level
                    return False
                sizes.append(size)
            f.seek(start + size + 4)
    return bool(sizes) and all(size == sizes[0] >= 65536 for size in sizes[:-1])


def save_image_as_png(url, filename, overwrite=True):
    """overwrite: False to keep artwork that is already there, also in other image formats."""
    try:
        response = requests.get(url, timeout=REQUEST_TIMEOUT)
        if response.status_code == 200:
            image_data = BytesIO(response.content)
            image = Image.open(image_data)
            info = PngInfo()
            folder, name = os.path.split(filename)
            info.add_text('Comment', get_generic_artwork_mark(os.path.splitext(name)[0]))
            with replace_when_complete(filename) as temp_path:
                image.save(temp_path, format='PNG', pnginfo=info)
                # Check this last: the user can choose an image while this one is downloaded
                if not overwrite and find_artwork_files(folder, get_artwork_key(name)):
                    raise FileExistsError(filename)
        else:
            pass
            # print(f"Failed to download image from {url}. Status code: {response.status_code}")
    except Exception as e:
        pass
        # print(f"Error occurred while saving image: {e}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description='Check for Steam games without 600x900 grid images.')
    parser.add_argument('--url', type=str, help='URL of image being downloads')
    parser.add_argument('--filename', type=str, help='File name of where to save image')

    args = parser.parse_args()

    games = save_image_as_png(args.url, args.filename)
