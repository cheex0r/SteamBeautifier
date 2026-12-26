"""
The banner at the start of the console output: the tuxedo of the app icon (assets/steam_beautifier.svg) next to the name.

In color, each character of ICON and NAME is one square pixel, and half blocks show two rows of them in one line of text.
Without color those would be unreadable, for example in the log of the Linux service, so there is plain ASCII art too.
"""
from rich.color import Color, blend_rgb
from rich.panel import Panel
from rich.style import Style
from rich.table import Table
from rich.text import Text

# The colors at the top and at the bottom of the picture. Dots in a picture are transparent.
# With only 16 colors, the first one is used everywhere: a gradient would jump to another color, such as black
COLORS = {
    'J': ('#40566f', '#222d3b'),  # Jacket. A bit lighter than in the icon, to stand out from a black background
    'W': ('#f7fafc', '#f7fafc'),  # Shirt
    'T': ('#7ad6ff', '#2f9df0'),  # Bow tie, which is a controller
    'K': ('#1b83cc', '#1b83cc'),  # Its knot
    'D': ('#06202e', '#06202e'),  # The buttons of the controller
    'B': ('#33445a', '#33445a'),  # The buttons of the shirt
    'S': None,                    # "Steam": the text color of the terminal, which is readable on every background
    'N': ('#5bbcff', '#5bbcff'),  # "Beautifier"
}
BORDER_COLOR = '#2f9df0'

ICON = """
..JJWWWWWWWWWWWWWWWWJJ..
.JJJWWWWWWWWWWWWWWWWJJJ.
JJJJJWWWWWWWWWWWWWWJJJJJ
JJTTTTJWWWWWWWWWWJTTTTJJ
JTTTTTTTWWWWWWWWTTTTTTTJ
JTTTTTTTTWWWWWWTTTTTTTTJ
JTTTDTTTTTKKKKTTTTTDTTTJ
JTTTDTTTTTKKKKTTTTTTTTTJ
JTDDDDDTTTKKKKTTTDTTTDTJ
JTTTDTTTTTKKKKTTTTTTTTTJ
JTTTDTTTTTKKKKTTTTTDTTTJ
JTTTTTTTTWWWWWWTTTTTTTTJ
JTTTTTTTWWWWWWWWTTTTTTTJ
JJTTTTJJJWWWWWWJJJTTTTJJ
JJJJJJJJJWWWWWWJJJJJJJJJ
JJJJJJJJJWWBBWWJJJJJJJJJ
JJJJJJJJJJWWWWJJJJJJJJJJ
JJJJJJJJJJWWWWJJJJJJJJJJ
JJJJJJJJJJWBBWJJJJJJJJJJ
JJJJJJJJJJJWWJJJJJJJJJJJ
.JJJJJJJJJJWWJJJJJJJJJJ.
..JJJJJJJJJWWJJJJJJJJJ..
""".split()

NAME = """
.SSSS.SSSSSS.SSSS..SSS..SS...SS..................
SS......SS...SS...SS.SS.SSS.SSS..................
SS......SS...SS...SS.SS.SSSSSSS..................
.SSS....SS...SSS..SSSSS.SS.S.SS..................
...SS...SS...SS...SS.SS.SS...SS..................
...SS...SS...SS...SS.SS.SS...SS..................
SSSS....SS...SSSS.SS.SS.SS...SS..................
.................................................
.................................................
.................................................
NNNN..NNNN..NNN..NN.NN.NNNN.NN.NNNN.NN.NNNN.NNNN.
NN.NN.NN...NN.NN.NN.NN..NN..NN.NN...NN.NN...NN.NN
NN.NN.NN...NN.NN.NN.NN..NN..NN.NN...NN.NN...NN.NN
NNNN..NNN..NNNNN.NN.NN..NN..NN.NNN..NN.NNN..NNNN.
NN.NN.NN...NN.NN.NN.NN..NN..NN.NN...NN.NN...NN.NN
NN.NN.NN...NN.NN.NN.NN..NN..NN.NN...NN.NN...NN.NN
NNNN..NNNN.NN.NN..NNN...NN..NN.NN...NN.NNNN.NN.NN
.................................................
""".split()

PLAIN_ICON = r"""
 .-----.   ____   .-----.
/    _  '-|    |-'   o   \
|  _| |_  |    |   o   o |
| |_   _| |    |     o   |
\   |_| .-|____|-.       /
 '-----'  \  o /  '-----'
           \o /
            \/
""".strip('\n')

PLAIN_NAME = r"""
 ___ _
/ __| |_ ___ __ _ _ __
\__ \  _/ -_) _` | '  \
|___/\__\___\__,_|_|_|_|
 ___               _   _  __ _
| _ ) ___ __ _ _  _| |_(_)/ _(_)___ _ _
| _ \/ -_) _` | || |  _| |  _| / -_) '_|
|___/\___\__,_|\_,_|\__|_|_| |_\___|_|
""".strip('\n')


def create_banner(console, version):
    """Leaves out what doesn't fit into the window."""
    if console.color_system and not console.no_color and can_show_blocks(console):
        has_gradients = console.color_system not in ('standard', 'windows')
        icon, name = draw(ICON, has_gradients), draw(NAME, has_gradients)
    else:
        icon, name = Text(PLAIN_ICON), Text(PLAIN_NAME)
    for text in (icon, name):
        text.no_wrap = True

    gap = 2
    frame = 4  # The border and the padding of the panel
    space = console.width - frame
    icon_width, name_width = (console.measure(text).maximum for text in (icon, name))
    if icon_width + gap + name_width <= space:
        content = Table.grid(padding=(0, gap, 0, 0), pad_edge=False)
        content.add_row(icon, name)
        content.columns[1].vertical = 'middle'
    elif name_width <= space:
        content = name
    else:
        content = Text("Steam Beautifier", style="bold")
    # Not wider than its content: when the window gets narrower, the terminal would wrap each line of a wide panel
    return Panel(content, subtitle=version, border_style=BORDER_COLOR, expand=False)


def can_show_blocks(console):
    try:
        '▀▄█'.encode(console.encoding)
        return True
    except (UnicodeEncodeError, LookupError):
        return False


def draw(picture, has_gradients=True, colors=COLORS):
    """Returns the picture as text, with two of its rows in each line."""
    text = Text()
    height = len(picture) if has_gradients else None
    for y in range(0, len(picture), 2):
        if y:
            text.append('\n')
        for upper, lower in zip(picture[y], picture[y + 1]):
            if upper == lower == '.':
                text.append(' ')
            elif upper == lower:
                text.append('█', Style(color=_get_color(colors[upper], y, height)))
            elif upper == '.':
                text.append('▄', Style(color=_get_color(colors[lower], y + 1, height)))
            elif lower == '.':
                text.append('▀', Style(color=_get_color(colors[upper], y, height)))
            else:
                text.append('▀', Style(color=_get_color(colors[upper], y, height),
                                       bgcolor=_get_color(colors[lower], y + 1, height)))
    return text


def _get_color(gradient, y, height):
    """Without a height, this is the color at the top."""
    if not gradient:
        return None
    top, bottom = (Color.parse(color).triplet for color in gradient)
    return Color.from_triplet(blend_rgb(top, bottom, y / (height - 1) if height else 0))
