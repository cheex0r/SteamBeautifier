import contextlib
import os
import re


def extract_appid_and_postfix(filename):
    """
    Extracts the appid (leading digits) and the postfix from a filename.
    
    Expected filename forms:
      - 123.jpg            -> appid: 123, postfix: ""
      - 123p.jpg           -> appid: 123, postfix: "p"
      - 123_hero.jpg       -> appid: 123, postfix: "_hero"
      - 123_logo.jpg       -> appid: 123, postfix: "_logo"
      - 123.json           -> appid: 123, postfix: ""
    
    Args:
        filename (str): The filename, e.g., "123_hero.jpg"
    
    Returns:
        tuple: (appid: str, postfix: str, extension: str)
    """
    pattern = r'^(\d+)(p|_[^.]+)?(\..+)$'
    m = re.match(pattern, filename)
    if m:
        appid = m.group(1)
        postfix = m.group(2) if m.group(2) else ""
        extension = m.group(3)

        # print(f"=================================")
        # print(f"Filename: {filename}")
        # print(f"Extracted appid: {appid}, postfix: {postfix}, extension: {extension}")

        return appid, postfix, extension
    else:
        raise ValueError(f"Filename {filename} doesn't match the expected pattern.")


IMAGE_EXTENSIONS = {'png', 'jpg', 'jpeg', 'webp', 'gif', 'ico', 'tga', 'bmp'}


def get_artwork_key(filename):
    """
    Identifies the artwork a file belongs to. The key is the same for different image formats,
    like 123p.png and 123p.jpg. 123.json has its own key: Steam stores the logo position in it.

    Returns None for other files, such as 123p.png.bak.
    """
    name, _, extension = filename.lower().partition('.')
    if extension in IMAGE_EXTENSIONS:
        return name, 'image'
    if extension == 'json':
        return name, 'json'
    return None


def find_artwork_files(folder, key):
    """Returns the paths of an artwork in all formats. Doesn't list the folder, so it is fast for a single one."""
    name, kind = key
    paths = []
    for extension in sorted(IMAGE_EXTENSIONS) if kind == 'image' else ('json',):
        for path in (os.path.join(folder, f'{name}.{extension}'), os.path.join(folder, f'{name}.{extension.upper()}')):
            with contextlib.suppress(OSError):
                if os.path.getsize(path) > 0:
                    paths.append(path)
    return paths


def get_appid_from_artwork_key(key):
    """Returns the leading digits: "123" for 123p, 123_hero and 123."""
    return re.match(r'\d*', key[0]).group()
