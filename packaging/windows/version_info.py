"""Writes what Windows shows about each executable, in the Details of its properties and in the Task Manager.

Usage: python packaging/windows/version_info.py <output folder>
Writes <output folder>/<name of the executable>.txt for the --version-file option of PyInstaller.
"""
import os
import re
import sys

PRODUCT = 'Steam Beautifier'
DESCRIPTIONS = {'steam_beautifier': 'Steam Beautifier', 'steam_beautifier_config': 'Steam Beautifier Settings'}
VERSION_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'src', 'version.py')

TEMPLATE = """VSVersionInfo(
  ffi=FixedFileInfo(filevers={numbers}, prodvers={numbers}, mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1,
                    subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('FileDescription', {description!r}),
      StringStruct('FileVersion', {version!r}),
      StringStruct('InternalName', {name!r}),
      StringStruct('OriginalFilename', {filename!r}),
      StringStruct('ProductName', {product!r}),
      StringStruct('ProductVersion', {version!r})])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""


def read_version():
    with open(VERSION_FILE, encoding='utf-8') as file:
        return re.search(r"""__version__\s*=\s*["']([^"']+)["']""", file.read()).group(1)


def make_version_info(name, version):
    # Windows wants four numbers. Your own builds are 0.0.0.dev0, which gives 0.0.0.0
    numbers = tuple(int(part) for part in re.match(r'(\d+)\.(\d+)\.(\d+)', version).groups()) + (0,)
    return TEMPLATE.format(numbers=numbers, description=DESCRIPTIONS[name], version=version, name=name,
                           filename=f'{name}.exe', product=PRODUCT)


def main():
    folder = sys.argv[1]
    os.makedirs(folder, exist_ok=True)
    version = read_version()
    for name in DESCRIPTIONS:
        with open(os.path.join(folder, f'{name}.txt'), 'w', encoding='utf-8') as file:
            file.write(make_version_info(name, version))


if __name__ == '__main__':
    main()
