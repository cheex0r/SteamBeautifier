import io
import os
import re
import sys
import time
import unittest
from unittest.mock import patch

from rich.console import Console
from rich.progress import TextColumn

# Add src to path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'src')))

import banner
import banner_progress
import main
import updater
from banner_progress import BannerProgress


def create_console(**options):
    options = {'width': 100, 'height': 40, 'color_system': 'truecolor', 'force_terminal': True, 'force_interactive': True,
               'legacy_windows': False, '_environ': {}, **options}
    return Console(file=io.StringIO(), **options)


def show_screen(output, height=40):
    """Returns the lines that a terminal shows after this output, including those that have left the window at the top."""
    lines, y, x = [''], 0, 0
    for control, text in re.findall(r'(\x1b\[[?\d;]*[A-Za-z]|\r|\n)|([^\x1b\r\n]+)', output):
        if text:
            lines[y] = lines[y][:x].ljust(x) + text + lines[y][x + len(text):]
            x += len(text)
        elif control == '\n':
            y, x = y + 1, 0
            if y == len(lines):
                lines.append('')
        elif control == '\r':
            x = 0
        elif control.endswith('A'):
            y = max(y - int(control[2:-1] or 1), len(lines) - height, 0)
        elif control == '\x1b[2K':
            lines[y] = ''
        elif control[-1] not in 'mhl':
            raise ValueError(f'unexpected {control!r}')
    return [line.rstrip() for line in lines]


class TestCanAnimate(unittest.TestCase):
    def test_only_where_it_surely_works(self):
        self.assertTrue(banner_progress.can_animate(create_console()))
        self.assertTrue(banner_progress.can_animate(create_console(color_system='256')))
        for options in ({'force_terminal': False}, {'force_interactive': False}, {'color_system': 'standard'},
                        {'color_system': 'windows'}, {'color_system': None}, {'no_color': True}, {'legacy_windows': True},
                        {'width': 50}, {'height': 15}, {'_environ': {'TERM': 'dumb'}}):
            self.assertFalse(banner_progress.can_animate(create_console(**options)), options)


class TestBannerProgress(unittest.TestCase):
    def setUp(self):
        for name in ('SHINE_TIME', 'GRAY_TIME', 'ARROW_TIME', 'READING_TIME'):
            faster = patch.object(banner_progress, name, 0.1)
            faster.start()
            self.addCleanup(faster.stop)

    def create(self, **options):
        self.console = create_console(**options)
        return BannerProgress(TextColumn('{task.description}'), console=self.console, version='v1.2.3')

    def get_screen(self):
        return show_screen(self.console.file.getvalue(), self.console.height)

    def get_banner(self):
        console = create_console(width=self.console.width)
        console.print(banner.create_banner(console, 'v1.2.3'))
        return show_screen(console.file.getvalue())[:-1]

    def test_banner_stays_above_messages_and_progress(self):
        with self.create() as progress:
            progress.add_task('first')
            time.sleep(0.15)
            print('printed')  # Also from code that doesn't know about the progress
            progress.console.print('[red]message[/red]')
            progress.finish_banner()
            progress.console.print('later')
            progress.add_task('second')
        expected = self.get_banner()
        self.assertGreater(self.console.file.getvalue().count('v1.2.3'), 2)  # It has moved
        self.assertEqual(self.get_screen(), expected + ['printed', 'message', 'later', 'first', 'second', ''])

    def test_nothing_is_erased_after_a_break(self):
        # The questions of the setup appear between a stop and the next start
        with self.create() as progress:
            progress.add_task('task')
            progress.stop()
            self.console.file.write('question\nanswer\n')
            progress.start()
        self.assertEqual(self.get_screen(), self.get_banner() + ['question', 'answer', 'task', ''])

    def test_narrower_window_does_not_wrap_the_banner(self):
        # Wrapped lines take more rows than the next frame erases
        with self.create(width=120) as progress:
            progress.add_task('task')
            time.sleep(0.15)
            self.console.width = 100
            time.sleep(0.15)
        output = re.sub(r'\x1b\[[?\d;]*[A-Za-z]', '', self.console.file.getvalue())
        self.assertLessEqual(max(map(len, re.split(r'[\r\n]', output))), 100)
        self.assertEqual(self.get_screen(), self.get_banner() + [''])

    def test_messages_are_shown_after_an_error(self):
        with self.assertRaises(ValueError), self.create() as progress:
            progress.console.print('message')
            raise ValueError
        self.assertEqual(self.get_screen(), self.get_banner() + ['message', ''])

    def test_plain_output_has_one_banner(self):
        with self.create(force_terminal=False, color_system=None) as progress:
            progress.console.print('message')
            progress.finish_banner()
            progress.show_update('v1.2.4')
            progress.undo_update()
        text = self.console.file.getvalue()
        self.assertNotIn('\x1b', text)
        self.assertEqual(text.count('v1.2.3'), 1)
        self.assertLess(text.index('v1.2.3'), text.index('message'))
        self.assertEqual(text.count('Updated to v1.2.4'), 1)

    def test_update_points_to_the_next_line(self):
        with self.create() as progress:
            progress.add_task('task')
            progress.show_update('v1.2.4')
        screen = self.get_screen()
        expected = self.get_banner()
        self.assertEqual(screen[:len(expected)], expected)
        arrow = screen[len(expected):]
        self.assertEqual(len(arrow), len(banner_progress.ARROW) // 2 + 1)
        self.assertIn('Updated to v1.2.4', arrow[1])
        self.assertEqual((arrow[-2].strip(), arrow[-1]), ('▀██▀', ''))

        # At the end, no color is left in the banner
        last_frame = self.console.file.getvalue().rpartition('╭')[2].partition('╯')[0]
        colors = re.findall(r'[34]8;2;(\d+);(\d+);(\d+)', last_frame)
        self.assertTrue(colors)
        self.assertTrue(all(len(set(color)) == 1 for color in colors))

    def test_update_imports_nothing(self):
        # The executable is a different file then, so a packaged app could not load it
        with self.create() as progress:
            progress.add_task('task')
            time.sleep(0.15)
            before = set(sys.modules)
            progress.show_update('v1.2.4')
            progress.undo_update()
            progress.start()
            progress.stop()
            self.assertEqual(set(sys.modules) - before, set())

    def test_undone_update_shows_the_banner_again(self):
        with self.create() as progress:
            progress.show_update('v1.2.4')
            progress.undo_update()
            progress.console.print('problem')
        expected = self.get_banner() + ['problem']
        self.assertEqual(self.get_screen()[-len(expected) - 1:], expected + [''])

    def test_problem_with_the_animation_does_not_stop_the_update(self):
        with self.create() as progress, patch.object(banner_progress._AnimatedBanner, 'start_update', side_effect=ValueError):
            progress.show_update('v1.2.4')

    def test_frames_are_written_at_once(self):
        # Rich splits longer texts on Windows, and the window may show the state in between
        for width in (80, 120):
            console = create_console(width=width)
            animated = banner_progress._AnimatedBanner(console, 'v1.2.3')
            for i in range(20):
                with patch.object(banner_progress.time, 'monotonic', return_value=i * banner_progress.SHINE_TIME / 20):
                    console.print(animated)
                self.assertLess(len(console.file.getvalue()), 32 * 1024 // 4 - 500)
                console.file.seek(0)
                console.file.truncate()


class TestStart(unittest.TestCase):
    CONFIG = {'remove_whats_new': True, 'launch': True, 'bigpicture': False, 'steam_id': '*', 'auto_update': True}

    def test_steam_does_not_wait_for_the_light(self):
        console, times = create_console(), []
        start = time.monotonic()
        with patch.object(main, 'ConfigFileManager') as manager, patch.object(main, 'start_on_boot'), \
             patch.object(main, 'get_steam_path', return_value='steam'), patch.object(main, 'get_steam_ids', return_value=[]), \
             patch.object(main, 'console', console), patch.object(main, '_get_version', return_value='v1.2.3'), \
             patch.object(main, 'remove_whats_new', return_value=True), \
             patch.object(main, 'launch_steam', side_effect=lambda *_: times.append(time.monotonic() - start)), \
             patch.object(updater, 'is_supported', return_value=True), patch.object(updater, 'remember_setting'), \
             patch.object(updater, 'find_update', return_value=None):
            manager.return_value.load_or_create_preferences.return_value = self.CONFIG
            main._run()
        self.assertLess(times[0], banner_progress.SHINE_TIME / 2)
        # The clock of Python 3.12 on Windows only changes every 16 ms, so the time may look a little shorter
        self.assertGreater(time.monotonic() - start, banner_progress.SHINE_TIME - 0.05)
        screen = show_screen(console.file.getvalue())
        self.assertTrue(screen[0].startswith('╭'))
        self.assertIn("section removed", screen[len(banner.ICON) // 2 + 2])
        self.assertIn('completed successfully', screen[-2])


if __name__ == '__main__':
    unittest.main()
