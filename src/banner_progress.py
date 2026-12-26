"""
Shows the banner above the progress of the first steps, and lets a light pass over it until they are done. After an
update, the banner turns gray and an arrow points down to the one of the new version, which then runs in the same window.

The banner can only change as long as it is the last thing in the window, so messages wait until it stands still. The
animation is only for terminals that can surely show it. Everywhere else, such as in a log, the banner is printed once.
"""
import contextlib
import time
from functools import lru_cache
from itertools import groupby

from rich.color import Color, ColorTriplet, blend_rgb
from rich.console import RenderHook
from rich.control import Control
from rich.live import Live
from rich.progress import Progress
from rich.segment import Segment
from rich.style import Style
from rich.table import Table
from rich.text import Text

from banner import can_show_blocks, create_banner, draw

FRAMES_PER_SECOND = 20

# In seconds
SHINE_TIME = 1.1
SHINE_INTERVAL = 3.0  # From one start to the next
GRAY_TIME = 0.8
ARROW_TIME = 0.5
READING_TIME = 0.3  # Before the new version starts

LIGHT_RADIUS = 9  # Characters
LIGHT_LEVELS = 4  # Few, so that a frame stays small enough to be written at once. Otherwise it could flicker
LIGHT = ColorTriplet(255, 255, 255)
LIGHT_ON_WHITE = ColorTriplet(122, 200, 255)

ARROW = """
...AA...
...AA...
...AA...
...AA...
AAAAAAAA
.AAAAAA.
..AAAA..
...AA...
""".split()
ARROW_COLORS = {'A': ('#6b7680', '#2f9df0')}
ARROW_MARGIN = 10  # Below the middle of the tuxedo
LABEL_MARGIN = 10  # Below the name

MIN_WIDTH = 60
MIN_HEIGHT = 22  # The banner, the arrow and a few lines of progress: what has left the window can't be changed


def can_animate(console):
    return (console.is_terminal and console.is_interactive and not console.is_dumb_terminal and not console.legacy_windows
            and console.color_system in ('truecolor', '256') and not console.no_color and can_show_blocks(console)
            and console.width >= MIN_WIDTH and console.height >= MIN_HEIGHT)


class BannerProgress(Progress):
    """Starts with the banner. It moves until the first stop, or until finish_banner."""

    def __init__(self, *columns, console, version):
        self._version = version
        self._banner = _AnimatedBanner(console, version) if can_animate(console) else None
        self._messages = _MessageHolder()
        self._is_banner_shown = False
        self._is_banner_gray = False
        super().__init__(*columns, console=console)
        if self._banner:
            self.live = self._create_live(FRAMES_PER_SECOND)

    def get_renderables(self):
        if self._banner:
            yield self._banner
            if self._banner.is_still:
                return  # The tasks go on below the messages
        yield from super().get_renderables()

    def start(self):
        if not self._is_banner_shown:
            self._is_banner_shown = True
            if self._banner:
                self._banner.start()
                self.console.push_render_hook(self._messages)
            else:
                self.console.print(create_banner(self.console, self._version))
        super().start()

    def stop(self):
        if not self._banner or not self.live.is_started:
            super().stop()
            return
        self._banner.is_still = True
        self._messages.is_holding = False  # The display ends with a line break, which must not wait
        try:
            super().stop()
        finally:
            self._banner = None
            self.console.pop_render_hook()
            # The old one would erase the banner when it starts again
            self.live = self._create_live()
            for message in self._messages.messages:
                self.console.print(*message)

    def finish_banner(self):
        """Lets the light reach the end. Call this when nothing is urgent anymore."""
        if self._banner:
            time.sleep(self._banner.get_remaining_time())
            self.stop()
            self.start()

    def show_update(self, version):
        """
        Stops the progress. Like everything after an update, this must not import anything, see updater.install_update.
        It also must not fail, because the new version has to start.
        """
        with contextlib.suppress(Exception):
            if self._banner:
                self._is_banner_gray = True
                time.sleep(self._banner.start_update(version))
            else:
                # Only plain characters: not every output can show a symbol
                self.console.print(Text(f"Updated to {version}", style="green"))
            self.stop()

    def undo_update(self):
        """This version goes on, so its banner is shown in color again."""
        if self._is_banner_gray:
            self._is_banner_gray = False
            self.console.print(create_banner(self.console, self._version))

    def _create_live(self, frames_per_second=10):
        return Live(console=self.console, refresh_per_second=frames_per_second, get_renderable=self.get_renderable)


class _MessageHolder(RenderHook):
    """Keeps what is printed. The progress display would show it above the banner."""

    def __init__(self):
        self.is_holding = True
        self.messages = []

    def process_renderables(self, renderables):
        if not self.is_holding or all(isinstance(renderable, Control) for renderable in renderables):
            return renderables  # The next frame
        self.messages.append(renderables)
        return []


class _AnimatedBanner:
    def __init__(self, console, version):
        self.is_still = False
        self._console = console
        self._version = version
        self._new_version = None
        self._start = self._update_start = 0
        self._width = None
        self._lines = []

    def start(self):
        self._start = time.monotonic()

    def start_update(self, new_version):
        """Returns how long it takes, in seconds."""
        self._update_start = time.monotonic()
        self._new_version = new_version
        return GRAY_TIME + ARROW_TIME + READING_TIME

    def get_remaining_time(self):
        """Until the light has left the banner."""
        return max(SHINE_TIME - (time.monotonic() - self._start) % SHINE_INTERVAL, 0)

    def __rich_console__(self, console, options):
        if options.max_width != self._width:
            self._width = options.max_width
            lines = console.render_lines(create_banner(console, self._version), options, pad=False)
            self._lines = [[(character, segment.style or Style.null()) for segment in line for character in segment.text]
                           for line in lines]
        now = time.monotonic()
        if self._new_version is None:
            light = None if self.is_still else ((now - self._start) % SHINE_INTERVAL) / SHINE_TIME
            yield from self._draw(light, is_gray_behind=False)
        else:
            elapsed = float('inf') if self.is_still else now - self._update_start
            yield from self._draw(min(elapsed / GRAY_TIME, 1), is_gray_behind=True)
            yield self._draw_arrow(min(max((elapsed - GRAY_TIME) / ARROW_TIME, 0), 1))

    def _draw(self, progress, is_gray_behind):
        """The light is outside of the banner at 0 and from 1 on. Without a progress there is none."""
        slope = 2  # Characters per line. They are twice as high as wide, so this is diagonal
        distance = len(self._lines[0]) + slope * len(self._lines) + 2 * LIGHT_RADIUS
        for y, line in enumerate(self._lines):
            center = None if progress is None else progress * distance - LIGHT_RADIUS - slope * y

            def get_look(cell):
                x, (character, style) = cell
                if character == ' ' and not style.bgcolor:
                    return Style.null(), 0, False
                if center is None:
                    return style, 0, False
                level = max(round(LIGHT_LEVELS * (1 - abs(x - center) / LIGHT_RADIUS)), 0)
                return style, level, is_gray_behind and x < center

            for look, cells in groupby(enumerate(line), get_look):
                yield Segment(''.join(character for _, (character, _) in cells), _change_style(*look))
            yield Segment.line()

    def _draw_arrow(self, progress):
        """It comes out from under the banner."""
        visible = round(progress * len(ARROW))
        rows = ARROW[len(ARROW) - visible:] + ['.' * len(ARROW[0])] * (len(ARROW) - visible)
        content = Table.grid()
        content.add_row(Text(' ' * ARROW_MARGIN), draw(rows, colors=ARROW_COLORS), Text(' ' * LABEL_MARGIN),
                        Text(f"\nUpdated to {self._new_version}" if visible else '', style="bold green"))
        return content


@lru_cache(maxsize=1024)
def _change_style(style, light_level, is_gray):
    if not light_level and not is_gray:
        return style
    return style + Style(color=_change_color(style.color, light_level, is_gray),
                         bgcolor=_change_color(style.bgcolor, light_level, is_gray) if style.bgcolor else None)


def _change_color(color, light_level, is_gray):
    # The text color of the terminal is unknown. It may be black
    is_unknown = color is None or color.is_default
    triplet = ColorTriplet(160, 160, 160) if is_unknown else color.get_truecolor()
    brightness = 0.3 * triplet.red + 0.59 * triplet.green + 0.11 * triplet.blue
    target = LIGHT_ON_WHITE if is_unknown or brightness > 200 else LIGHT
    if is_gray:
        gray = round(45 + 0.35 * brightness)
        triplet = ColorTriplet(gray, gray, gray)
    return Color.from_triplet(blend_rgb(triplet, target, 0.8 * light_level / LIGHT_LEVELS))
