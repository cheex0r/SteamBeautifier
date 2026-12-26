import io
import os
import sys
import unittest

from rich.color import Color, ColorSystem
from rich.console import Console

# Add src to path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'src')))

import banner


def render(width=80, color_system='truecolor', encoding='utf-8', **options):
    file = io.TextIOWrapper(io.BytesIO(), encoding=encoding)
    console = Console(file=file, width=width, color_system=color_system, force_terminal=bool(color_system),
                      legacy_windows=False, **options)
    console.print(banner.create_banner(console, 'v1.2.3'))  # Fails if the encoding lacks a character
    # What the user sees, without the codes for colors
    return [''.join(segment.text for segment in line)
            for line in console.render_lines(banner.create_banner(console, 'v1.2.3'))]


class TestBanner(unittest.TestCase):
    def test_pictures_are_complete(self):
        for picture in (banner.ICON, banner.NAME):
            self.assertEqual(len(picture) % 2, 0)  # Each line of text shows two rows
            self.assertEqual({len(row) for row in picture}, {len(picture[0])})
            self.assertLessEqual(set(''.join(picture)), {'.', *banner.COLORS})

    def test_fits_into_a_window_with_80_columns(self):
        # Rich leaves the last column of old Windows consoles empty
        for width in (79, 80):
            for color_system in ('truecolor', 'standard', None):
                lines = render(width, color_system)
                self.assertEqual({len(line) for line in lines}, {width})
                self.assertNotIn('…', ''.join(lines))
                self.assertIn('v1.2.3', lines[-1])
        self.assertEqual(len(render()), len(banner.ICON) // 2 + 2)

    def test_plain_text_without_colors_or_blocks(self):
        for options in ({'color_system': None}, {'no_color': True}, {'encoding': 'cp1252'}, {'encoding': 'ascii'}):
            text = '\n'.join(render(**options))
            self.assertNotIn('▀', text)
            self.assertIn(banner.PLAIN_ICON.splitlines()[1], text)
            self.assertIn(banner.PLAIN_NAME.splitlines()[1], text)

    def test_few_colors_do_not_split_the_gradients(self):
        # The jacket would become black and disappear, for example in the classic Windows console
        expected = {Color.parse(colors[0]).triplet for colors in banner.COLORS.values() if colors}
        expected.add(Color.parse(banner.BORDER_COLOR).triplet)
        for color_system in ('windows', 'standard'):
            console = Console(file=io.StringIO(), width=80, height=25, color_system=color_system, force_terminal=True,
                              legacy_windows=False, _environ={})
            styles = [segment.style for line in console.render_lines(banner.create_banner(console, 'v1.2.3'))
                      for segment in line if segment.style]
            colors = {color.triplet for style in styles for color in (style.color, style.bgcolor) if color}
            self.assertEqual(colors, expected)
        jacket = Color.parse(banner.COLORS['J'][0])
        self.assertNotEqual(jacket.downgrade(ColorSystem.WINDOWS).number, 0)

    def test_small_windows_leave_out_the_picture(self):
        self.assertEqual(len(render(60)), len(banner.NAME) // 2 + 2)
        self.assertIn('Steam Beautifier', render(30)[1])


if __name__ == '__main__':
    unittest.main()
