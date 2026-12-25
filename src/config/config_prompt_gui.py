"""The settings window: a sidebar with one page for each topic."""
import contextlib
import json
import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
import webbrowser
from tkinter import messagebox

import customtkinter as ctk

from cloud.dropbox_token_setup import DropboxTokenSetup
from config import connection_checks
from config.gui_icons import get_asset_path, load_logo, make_icon
from steam.steam_id import parse_steam_ids

BACKGROUND = '#12161C'
SIDEBAR = '#0E1217'
BORDER = '#232B36'
CARD = '#171D25'
CARD_BORDER = '#2A3441'
SELECTED = '#1E2631'
TEXT = '#E6EBF1'
NAV_TEXT = '#B4C0CC'
MUTED = '#9AA7B5'
ACCENT = '#4CC2FF'
ACCENT_HOVER = '#7CD3FF'
ON_ACCENT = '#06202E'
BUTTON = '#232B36'
BUTTON_HOVER = '#2C3644'
INPUT_BORDER = '#46546A'
SWITCH_OFF = '#5C6B80'
SUCCESS = '#7DDE92'
WARNING = '#FFB454'
MESSAGE_COLORS = {'muted': MUTED, 'success': SUCCESS, 'warning': WARNING}

IS_WINDOWS = os.name == 'nt'
IS_LINUX = sys.platform.startswith('linux')

WIDTH, HEIGHT = 960, 680  # Fits on the 1280 x 800 of a Steam Deck
SIDEBAR_WIDTH = 232
PAGE_MARGINS = 12, 16  # Left and right of a page
SWITCH_SPACE = 80  # What a switch takes from the width of its row
CARD_SPACE = 38  # What the border and the padding of a card take from its width
STEP_SPACE = 36  # The same for the number of a step

PAGES = (('library', "Library"), ('art', "Cover art"), ('sync', "Sync"), ('startup', "Startup and updates"))
ALL_ACCOUNTS, SOME_ACCOUNTS = "All accounts", "Only some"
ACCOUNTS_HINT = "17 digits. Separate several accounts with commas."
SYNC_RULES_URL = 'https://github.com/cheex0r/SteamBeautifier/blob/main/docs/sync-rules.md'
# A password may start or end with a space, so only the line break that is often copied with it is removed
UNSTRIPPED = ('nextcloud_password',)


def create_root():
    ctk.set_appearance_mode('dark')
    if IS_LINUX:
        _follow_linux_scaling()
    return ctk.CTk(fg_color=BACKGROUND)


def _follow_linux_scaling():
    """
    customtkinter only follows the scaling of the display on Windows. This runs before the window exists, and only if
    something changes: customtkinter locks the size of its windows for a second when the scaling is set.
    """
    probe = tk.Tk(className='Xft')  # Under this name, Tk finds the Xft.dpi of the desktop among its options
    try:
        probe.withdraw()
        pixels_per_inch = _get_xft_dpi(probe) or probe.winfo_fpixels('1i')
        scaling = get_linux_scaling(pixels_per_inch, probe.winfo_screenwidth(), probe.winfo_screenheight())
    finally:
        probe.destroy()
    if (scaling, scaling) != (ctk.ScalingTracker.widget_scaling, ctk.ScalingTracker.window_scaling):
        ctk.set_widget_scaling(scaling)
        ctk.set_window_scaling(scaling)


def _get_xft_dpi(probe):
    """
    Desktops scale applications with this setting, and leave the size that the screen itself reports at 96 per inch.
    Returns None if it isn't set.
    """
    text = probe.option_get('dpi', 'Dpi')
    if not text:
        import updater  # Not at the top: updater is also imported by apps that never show this window
        try:
            with updater.clean_environment():
                # Other settings in the list may be in another encoding, which must not stop the window from opening
                settings = subprocess.run(['xrdb', '-query'], capture_output=True, text=True, errors='replace',
                                          timeout=3).stdout
        except (OSError, subprocess.SubprocessError):
            settings = ''
        text = next((line.split(':', 1)[1] for line in settings.splitlines() if line.startswith('Xft.dpi:')), '')
    try:
        pixels_per_inch = float(text)
    except ValueError:
        return None
    return pixels_per_inch if 48 <= pixels_per_inch <= 960 else None


def get_linux_scaling(pixels_per_inch, screen_width, screen_height):
    """Never more than what lets the whole window fit on the screen: some systems report the real size of a small screen."""
    scaling = min(pixels_per_inch / 96, (screen_width - 40) / WIDTH, (screen_height - 120) / HEIGHT)
    return round(scaling * 4) / 4 if scaling >= 1.25 else 1


class ConfigPromptGui:
    def __init__(self, root, schema, current_config=None, can_run=False):
        """can_run adds a button that saves and then asks the caller to start Steam Beautifier, see run_requested."""
        self.root = root
        self.schema = schema
        self.current_config = current_config or {}
        self.can_run = can_run
        self.root.title("Steam Beautifier Settings")
        self.root.configure(fg_color=BACKGROUND)
        self._set_window_icon()

        self.config = {}  # A tkinter variable for each setting of the schema
        self.widgets = {}  # The switch or the text field of each setting
        self.links = {}
        self.final_config = None
        self.run_requested = False
        self.is_dirty = False
        self.dropbox_token_setup = None
        self.auth_flow = None
        self._dropbox_url = None
        self._new_dropbox_sign_in = None  # (app key, app secret, refresh token) of a sign-in in this window
        self._is_connecting = False  # To Dropbox, with an access code that only works once
        self._is_start_on_boot_locked = False
        self._checked_nextcloud = None  # (address, user name, password) that the server accepted
        self._urls = {key: item['url'] for group in schema.values() for key, item in group.items() if 'url' in item}
        self._messages = {}
        self._secret_fields = {}
        self._collapsibles = []  # (widget, function that says whether it is shown, options to show it with)
        self._wrapped = []  # (label, the width that the things next to it need)
        self._page_width = None
        self._nav_items = {}
        self.pages = {}

        self._create_variables()
        self._create_fonts()
        self._create_sidebar()
        self._create_main_area()
        self._create_library_page()
        self._create_art_page()
        self._create_sync_page()
        self._create_startup_page()

        for variable in (self.account_scope, self.account_ids):
            variable.trace_add('write', self._update_steam_id)
        for variable in self.config.values():
            variable.trace_add('write', self._on_change)
        self.root.protocol('WM_DELETE_WINDOW', self._close)
        self._refresh()
        self.show_page(PAGES[0][0])
        self._place_window()


    def _set_window_icon(self):
        with contextlib.suppress(tk.TclError, OSError):  # The settings also work without it
            if IS_WINDOWS:
                self.root.iconbitmap(get_asset_path('steam_beautifier_config.ico'))
            else:
                self._window_icon = tk.PhotoImage(master=self.root, file=get_asset_path('steam_beautifier_config.png'))
                self.root.iconphoto(True, self._window_icon)


    # Building blocks

    def _create_variables(self):
        for group in self.schema.values():
            for key, item in group.items():
                value = self.current_config.get(key)
                if value is None:
                    value = item['default']
                if item['type'] == 'bool':
                    self.config[key] = tk.BooleanVar(self.root, value=bool(value))
                else:
                    self.config[key] = tk.StringVar(self.root, value=str(value))
        # '*' stands for all accounts in the settings file. The window has a choice for it instead
        steam_id = self.config['steam_id'].get().strip()
        is_everyone = steam_id in ('', '*')
        self.account_scope = tk.StringVar(self.root, value=ALL_ACCOUNTS if is_everyone else SOME_ACCOUNTS)
        self.account_ids = tk.StringVar(self.root, value='' if is_everyone else steam_id)


    def _create_fonts(self):
        family = 'Segoe UI' if IS_WINDOWS else None  # None is the font that comes with customtkinter

        def font(size, weight='normal'):
            return ctk.CTkFont(family=family, size=size, weight=weight)

        self.fonts = {'title': font(24, 'bold'), 'brand': font(16, 'bold'), 'row': font(15, 'bold'), 'body': font(14),
                      'button': font(14, 'bold'), 'small': font(13), 'label': font(13, 'bold'), 'tiny': font(12)}


    def _create_sidebar(self):
        self.root.grid_columnconfigure(2, weight=1)
        self.root.grid_rowconfigure(0, weight=1)
        sidebar = ctk.CTkFrame(self.root, fg_color=SIDEBAR, corner_radius=0, width=SIDEBAR_WIDTH)
        sidebar.grid(row=0, column=0, sticky='ns')
        sidebar.pack_propagate(False)
        tk.Frame(self.root, bg=BORDER, width=1).grid(row=0, column=1, sticky='ns')

        brand = ctk.CTkFrame(sidebar, fg_color='transparent')
        brand.pack(fill='x', padx=20, pady=(20, 16))
        with contextlib.suppress(tk.TclError, OSError):
            logo = ctk.CTkImage(load_logo(), size=(28, 28))
            ctk.CTkLabel(brand, text='', image=logo, width=28).pack(side='left', padx=(0, 10))
        ctk.CTkLabel(brand, text="Steam Beautifier", font=self.fonts['brand'], text_color=TEXT).pack(side='left')

        for page, title in PAGES:
            self._nav_items[page] = _NavItem(sidebar, self, page, title)
        ctk.CTkLabel(sidebar, text="Changes apply the next time Steam Beautifier runs.", font=self.fonts['tiny'],
                     text_color=MUTED, anchor='w', justify='left', wraplength=SIDEBAR_WIDTH - 40
                     ).pack(side='bottom', fill='x', padx=20, pady=20)


    def _create_main_area(self):
        main = ctk.CTkFrame(self.root, fg_color=BACKGROUND, corner_radius=0)
        main.grid(row=0, column=2, sticky='nsew')

        # Packed first, so that it is never cut off: on small screens only the pages get less space, and scroll
        footer = ctk.CTkFrame(main, fg_color=SIDEBAR, corner_radius=0, height=68)
        footer.pack(side='bottom', fill='x')
        footer.pack_propagate(False)
        tk.Frame(main, bg=BORDER, height=1).pack(side='bottom', fill='x')
        self.save_status = ctk.CTkLabel(footer, text='', font=self.fonts['small'], text_color=MUTED, anchor='w')
        self.save_status.pack(side='left', padx=32)
        if self.can_run:
            self.run_button = self._create_button(footer, "Save and run now", lambda: self._save_config(run=True), is_primary=True)
            self.run_button.pack(side='right', padx=(10, 32))
            self.save_button = self._create_button(footer, "Save", self._save_config)
            self.save_button.pack(side='right')
        else:
            self.save_button = self._create_button(footer, "Save", self._save_config, is_primary=True)
            self.save_button.pack(side='right', padx=(10, 32))

        self.scroll = ctk.CTkScrollableFrame(main, fg_color=BACKGROUND, corner_radius=0, scrollbar_button_color=BORDER,
                                             scrollbar_button_hover_color=INPUT_BORDER)
        self.scroll.pack(side='top', fill='both', expand=True, padx=(20, 4), pady=(16, 0))
        for page, _ in PAGES:
            self.pages[page] = ctk.CTkFrame(self.scroll, fg_color='transparent')
        self.scroll._parent_canvas.bind('<Configure>', self._wrap_texts, add='+')


    def _add_heading(self, page, title, text):
        ctk.CTkLabel(page, text=title, font=self.fonts['title'], text_color=TEXT, anchor='w').pack(fill='x')
        label = ctk.CTkLabel(page, text=text, font=self.fonts['body'], text_color=MUTED, anchor='w', justify='left')
        label.pack(fill='x', pady=(2, 10))
        self._wrapped.append((label, 0))


    def _add_row(self, parent, title, text, key=None, indent=0, has_divider=True, space=SWITCH_SPACE):
        """
        A title, a text below it and, with a key, the switch of that setting. space is the width that is not for the text.
        Returns (the row, the label of the text).
        """
        row = ctk.CTkFrame(parent, fg_color='transparent')
        row.pack(fill='x', padx=(indent, 0))
        row.grid_columnconfigure(0, weight=1)
        title_label = ctk.CTkLabel(row, text=title, font=self.fonts['row'], text_color=TEXT, anchor='w', height=22)
        title_label.grid(row=0, column=0, sticky='w', pady=(12, 0))
        text_label = ctk.CTkLabel(row, text=text, font=self.fonts['small'], text_color=MUTED, anchor='w', justify='left', height=18)
        text_label.grid(row=1, column=0, sticky='w', pady=(0, 12))
        self._wrapped.append((text_label, space + indent))
        if key:
            switch = ctk.CTkSwitch(row, text='', variable=self.config[key], onvalue=True, offvalue=False, width=48,
                                   switch_width=48, switch_height=26, fg_color=SWITCH_OFF, progress_color=ACCENT,
                                   button_color='#F2F5F8', button_hover_color='#FFFFFF')
            switch.grid(row=0, column=1, rowspan=2, padx=(16, 0))
            self.widgets[key] = switch
            # A larger target, which helps with the joystick mouse of a Steam Deck
            for label in (title_label, text_label):
                label.bind('<Button-1>', lambda event: self._toggle(key))
        if has_divider:
            tk.Frame(parent, bg=BORDER, height=1).pack(fill='x')
        return row, text_label


    def _create_card(self, parent):
        """Returns (the card, the frame in it for the content)."""
        card = ctk.CTkFrame(parent, fg_color=CARD, border_width=1, border_color=CARD_BORDER, corner_radius=12)
        inner = ctk.CTkFrame(card, fg_color='transparent')
        inner.pack(fill='x', padx=18, pady=6)
        return card, inner


    def _add_field(self, parent, label, variable, key=None, link=None, secret_group=None):
        """A text field with its name above it and a button to paste. link is (text, URL). The caller places the result."""
        box = ctk.CTkFrame(parent, fg_color='transparent')
        head = ctk.CTkFrame(box, fg_color='transparent')
        head.pack(fill='x')
        ctk.CTkLabel(head, text=label, font=self.fonts['label'], text_color=TEXT, anchor='w', height=20).pack(side='left')
        if link:
            self.links[key] = self._create_link(head, *link)
            self.links[key].pack(side='right')
        line = ctk.CTkFrame(box, fg_color='transparent')
        line.pack(fill='x', pady=(4, 0))
        entry = ctk.CTkEntry(line, textvariable=variable, height=40, corner_radius=8, border_width=1, fg_color=SIDEBAR,
                             border_color=INPUT_BORDER, text_color=TEXT, font=self.fonts['body'])
        entry.pack(side='left', fill='x', expand=True)
        self._create_button(line, "Paste", lambda: self._paste(variable)).pack(side='left', padx=(8, 0))
        if secret_group:
            entry.configure(show='•')
            self._secret_fields.setdefault(secret_group, []).append(entry)
        if key:
            self.widgets[key] = entry
        return box


    def _add_columns(self, parent):
        columns = ctk.CTkFrame(parent, fg_color='transparent')
        columns.grid_columnconfigure((0, 1), weight=1, uniform='column')
        return columns


    def _add_step(self, parent, number):
        """Returns the frame for the content next to the number."""
        step = ctk.CTkFrame(parent, fg_color='transparent')
        step.pack(fill='x', pady=(0, 14))
        ctk.CTkLabel(step, text=str(number), font=self.fonts['label'], text_color=TEXT, fg_color='#33404F', corner_radius=12,
                     width=24, height=24).pack(side='left', anchor='n', padx=(0, 12), pady=(2, 0))
        content = ctk.CTkFrame(step, fg_color='transparent')
        content.pack(side='left', fill='x', expand=True)
        return content


    def _add_message(self, parent, name, space, **pack_options):
        self._messages[name] = ctk.CTkLabel(parent, text='', font=self.fonts['small'], text_color=MUTED, anchor='w',
                                            justify='left', height=20)
        self._messages[name].pack(**pack_options)
        self._wrapped.append((self._messages[name], space))


    def _create_button(self, parent, text, command, is_primary=False):
        return ctk.CTkButton(parent, text=text, command=command, width=20, height=40, corner_radius=8,
                             font=self.fonts['button'], border_spacing=8,
                             fg_color=ACCENT if is_primary else BUTTON, hover_color=ACCENT_HOVER if is_primary else BUTTON_HOVER,
                             text_color=ON_ACCENT if is_primary else TEXT, border_width=0 if is_primary else 1,
                             border_color=INPUT_BORDER)


    def _create_link(self, parent, text, url):
        return ctk.CTkButton(parent, text=text, command=lambda: self._open_page(url), width=20, height=20,
                             corner_radius=0, border_spacing=0, fg_color='transparent', hover=False, text_color=ACCENT,
                             font=self.fonts['small'], cursor='hand2')


    def _create_secrets_button(self, parent, group, show_text, hide_text):
        button = self._create_button(parent, show_text, lambda: toggle())

        def toggle():
            is_hidden = button.cget('text') == show_text
            for entry in self._secret_fields[group]:
                entry.configure(show='' if is_hidden else '•')
            button.configure(text=hide_text if is_hidden else show_text)

        return button


    # Pages

    def _create_library_page(self):
        page = self.pages['library']
        self._add_heading(page, "Library", "How your Steam library looks, and whose library it is.")
        self._add_row(page, "Hide the What's New shelf", "Removes the news strip at the top of the library, so your games come first.",
                      key='remove_whats_new')
        row, _ = self._add_row(page, "Steam accounts", "Which accounts on this device get the changes.", has_divider=False,
                               space=220)
        self.widgets['steam_id'] = ctk.CTkSegmentedButton(
            row, values=[ALL_ACCOUNTS, SOME_ACCOUNTS], variable=self.account_scope, height=36, font=self.fonts['body'],
            fg_color=CARD, selected_color='#33404F', selected_hover_color='#3A4859', unselected_color=CARD,
            unselected_hover_color=BUTTON, text_color=TEXT)
        self.widgets['steam_id'].grid(row=0, column=1, rowspan=2, padx=(16, 0))

        card, inner = self._create_card(page)
        self._add_field(inner, "SteamID64", self.account_ids, key='steam_id_list',
                        link=("Find my SteamID", self._urls['steam_id'])).pack(fill='x', pady=(8, 0))
        self._add_message(inner, 'accounts', CARD_SPACE, fill='x', pady=(4, 8))
        self._collapsibles.append((card, lambda: self.account_scope.get() == SOME_ACCOUNTS, {'fill': 'x', 'pady': (4, 0)}))


    def _create_art_page(self):
        page = self.pages['art']
        self._add_heading(page, "Cover art", "Fill the gaps in your library with 600×900 covers.")
        self._add_row(page, "Download missing cover art",
                      "Only for games without a vertical cover. Art you picked yourself is never replaced.",
                      key='download-images', has_divider=False)

        card, inner = self._create_card(page)
        self._add_field(inner, "Steam Web API key", self.config['steam_api_key'], key='steam_api_key', secret_group='art',
                        link=("Get a Steam key", self._urls['steam_api_key'])).pack(fill='x', pady=(8, 0))
        self._add_field(inner, "SteamGridDB API key", self.config['steamgriddb_api_key'], key='steamgriddb_api_key',
                        secret_group='art', link=("Get a SteamGridDB key", self._urls['steamgriddb_api_key'])
                        ).pack(fill='x', pady=(14, 0))
        buttons = ctk.CTkFrame(inner, fg_color='transparent')
        buttons.pack(fill='x', pady=(16, 8))
        self._create_button(buttons, "Test keys", self.test_art_keys).pack(side='left')
        self._create_secrets_button(buttons, 'art', "Show keys", "Hide keys").pack(side='left', padx=(8, 0))
        self._add_message(buttons, 'art', CARD_SPACE + 230, side='left', padx=(12, 0))
        self._set_message('art', "Not checked yet")
        self._collapsibles.append((card, self.config['download-images'].get, {'fill': 'x', 'pady': (4, 0)}))


    def _create_sync_page(self):
        page = self.pages['sync']
        self._add_heading(page, "Sync", "Keep your custom artwork the same on every device.")
        self._create_link(page, "How sync decides which image wins", SYNC_RULES_URL).pack(anchor='w', pady=(0, 12))

        # Dropbox
        card, inner = self._create_card(page)
        card.pack(fill='x')
        _, self._dropbox_status = self._add_row(inner, "Dropbox", '', key='dropbox_sync', has_divider=False,
                                                space=SWITCH_SPACE + CARD_SPACE)
        body = ctk.CTkFrame(inner, fg_color='transparent')
        self._collapsibles.append((body, self.config['dropbox_sync'].get, {'fill': 'x', 'pady': (4, 0)}))

        step = self._add_step(body, 1)
        head = ctk.CTkFrame(step, fg_color='transparent')
        head.pack(fill='x')
        ctk.CTkLabel(head, text="Create a Dropbox app, then copy its key and secret.", font=self.fonts['body'],
                     text_color=TEXT, anchor='w').pack(side='left')
        self._create_link(head, "Open Dropbox apps", self._urls['dropbox_app_key']).pack(side='right')
        columns = self._add_columns(step)
        columns.pack(fill='x', pady=(8, 0))
        self._add_field(columns, "App key", self.config['dropbox_app_key'], key='dropbox_app_key', secret_group='dropbox'
                        ).grid(row=0, column=0, sticky='ew', padx=(0, 6))
        self._add_field(columns, "App secret", self.config['dropbox_app_secret'], key='dropbox_app_secret',
                        secret_group='dropbox').grid(row=0, column=1, sticky='ew', padx=(6, 0))
        self._create_secrets_button(step, 'dropbox', "Show key and secret", "Hide key and secret").pack(anchor='w', pady=(8, 0))

        step = self._add_step(body, 2)
        ctk.CTkLabel(step, text="Approve access in a browser.", font=self.fonts['body'], text_color=TEXT, anchor='w'
                     ).pack(side='left')
        self.links['dropbox_access_code'] = self._create_button(step, "Sign in to Dropbox", self.sign_in_to_dropbox)
        self.links['dropbox_access_code'].pack(side='right')
        # Whether a browser really opened can't be found out on Linux, and it may be easier on another device
        self._create_button(step, "Copy address", self.copy_dropbox_address).pack(side='right', padx=(0, 8))

        step = self._add_step(body, 3)
        line = ctk.CTkFrame(step, fg_color='transparent')
        line.pack(fill='x')
        self._add_field(line, "Access code", self.config['dropbox_access_code'], key='dropbox_access_code'
                        ).pack(side='left', fill='x', expand=True)
        self._connect_button = self._create_button(line, "Connect", self.connect_dropbox, is_primary=True)
        self._connect_button.pack(side='left', anchor='s', padx=(8, 0))
        self._add_message(step, 'dropbox', CARD_SPACE + STEP_SPACE, fill='x', pady=(6, 0))

        # Nextcloud
        card, inner = self._create_card(page)
        card.pack(fill='x', pady=(12, 0))
        _, self._nextcloud_status = self._add_row(inner, "Nextcloud", '', key='nextcloud_sync', has_divider=False,
                                                  space=SWITCH_SPACE + CARD_SPACE)
        body = ctk.CTkFrame(inner, fg_color='transparent')
        self._collapsibles.append((body, self.config['nextcloud_sync'].get, {'fill': 'x', 'pady': (4, 8)}))
        self._add_field(body, "Server address, for example https://cloud.example.com", self.config['nextcloud_url'],
                        key='nextcloud_url').pack(fill='x')
        columns = self._add_columns(body)
        columns.pack(fill='x', pady=(12, 0))
        self._add_field(columns, "User name (not your email address)", self.config['nextcloud_user'], key='nextcloud_user'
                        ).grid(row=0, column=0, sticky='ew', padx=(0, 6))
        self._add_field(columns, "Password", self.config['nextcloud_password'], key='nextcloud_password',
                        secret_group='nextcloud').grid(row=0, column=1, sticky='ew', padx=(6, 0))
        buttons = ctk.CTkFrame(body, fg_color='transparent')
        buttons.pack(fill='x', pady=(14, 0))
        self._create_button(buttons, "Test connection", self.test_nextcloud).pack(side='left')
        self._create_secrets_button(buttons, 'nextcloud', "Show password", "Hide password").pack(side='left', padx=(8, 0))
        self._add_message(body, 'nextcloud', CARD_SPACE, fill='x', pady=(6, 0))


    def _create_startup_page(self):
        page = self.pages['startup']
        self._add_heading(page, "Startup and updates", "When Steam Beautifier runs, and what it does afterwards.")
        if IS_WINDOWS:
            self._add_row(page, "Start with this computer", "Runs at sign-in, before you open Steam.", key='start_on_boot')
        else:
            self._add_row(page, "Start with this computer",
                          "This switch is for Windows. On Linux and Steam Deck, run install_steambeautifier_linux.sh instead.",
                          key='start_on_boot')
            self._is_start_on_boot_locked = True
        self._add_row(page, "Open Steam when finished", "Launches Steam as soon as the library is ready.", key='launch')
        self._add_row(page, "Use Big Picture mode", "Needs \"Open Steam when finished\".", key='bigpicture', indent=28)

        import updater  # Not at the top: updater is also imported by apps that never show this window
        text = "Installs new releases when the app runs. Sync works best with the same version on every device."
        if not updater.is_supported():
            text += " Only the executables from a release update themselves, not this copy."
        self._add_row(page, "Update automatically", text, key='auto_update', has_divider=False)


    # What the window does

    def show_page(self, page):
        self.current_page = page
        for name, frame in self.pages.items():
            if name == page:
                frame.pack(fill='x', padx=PAGE_MARGINS, pady=(12, 16))
            else:
                frame.pack_forget()
            self._nav_items[name].set_selected(name == page)
        self.scroll._parent_canvas.yview_moveto(0)


    def _wrap_texts(self, event):
        """Long texts use the width that the window has."""
        page_width = int(event.width / ctk.ScalingTracker.get_widget_scaling(self.root)) - sum(PAGE_MARGINS)
        if page_width != self._page_width:
            self._page_width = page_width
            for label, space in self._wrapped:
                label.configure(wraplength=max(page_width - space, 200))


    def _open_page(self, url):
        """Returns False if no browser could be started. The address is in the clipboard then, and the user knows."""
        import updater  # Not at the top: updater is also imported by apps that never show this window
        with updater.clean_environment():
            is_open = bool(webbrowser.open_new(url))
        if not is_open:
            self._copy(url)
            messagebox.showinfo("Steam Beautifier", "Could not open a browser. The address is in the clipboard now, "
                                                    f"so you can paste it into a browser:\n\n{url}", parent=self.root)
        return is_open


    def _copy(self, text):
        self.root.clipboard_clear()
        self.root.clipboard_append(text)


    def _toggle(self, key):
        if self.widgets[key].cget('state') != 'disabled':
            self.config[key].set(not self.config[key].get())


    def _paste(self, variable):
        try:
            text = self.root.clipboard_get()
            is_unstripped = any(variable is self.config[key] for key in UNSTRIPPED)
            variable.set(text.strip('\r\n') if is_unstripped else text.strip())
        except tk.TclError:
            pass  # The clipboard is empty or holds no text


    def _set_message(self, name, text, kind='muted'):
        self._messages[name].configure(text=text, text_color=MESSAGE_COLORS[kind])


    def _update_steam_id(self, *args):
        is_everyone = self.account_scope.get() == ALL_ACCOUNTS
        self.config['steam_id'].set('*' if is_everyone else self.account_ids.get().strip())


    def _on_change(self, *args):
        self.is_dirty = True
        self._refresh()


    def _refresh(self):
        """Brings everything that depends on the settings up to date."""
        for widget, is_shown, pack_options in self._collapsibles:
            if bool(is_shown()) != bool(widget.winfo_manager()):
                if is_shown():
                    widget.pack(**pack_options)
                else:
                    widget.pack_forget()
        for key, switch in self.widgets.items():
            if isinstance(switch, ctk.CTkSwitch):
                # The round button is dark on the accent color, as on the buttons
                is_on = self.config[key].get()
                switch.configure(button_color=ON_ACCENT if is_on else '#F2F5F8', button_hover_color=ON_ACCENT if is_on else '#FFFFFF')
        self.widgets['bigpicture'].configure(state='normal' if self.config['launch'].get() else 'disabled')
        if self._is_start_on_boot_locked:
            # It does nothing here, so it can't be turned on. A setting that is on, from another device, can be turned off
            self.widgets['start_on_boot'].configure(state='normal' if self.config['start_on_boot'].get() else 'disabled')

        _, invalid = parse_steam_ids(self.account_ids.get())
        if invalid:
            self._set_message('accounts', f"'{invalid[0]}' is not a SteamID64 (17 digits).", 'warning')
        else:
            self._set_message('accounts', ACCOUNTS_HINT)

        has_art_keys = bool(self._get('steam_api_key') and self._get('steamgriddb_api_key'))
        is_dropbox_ready = bool(self._get_refresh_token(self._get('dropbox_app_key'), self._get('dropbox_app_secret')))
        nextcloud = self._get_nextcloud()
        is_nextcloud_ready = all(nextcloud)

        if not self.config['dropbox_sync'].get():
            self._dropbox_status.configure(text="Off")
        elif is_dropbox_ready:
            self._dropbox_status.configure(text="Connected")
        else:
            self._dropbox_status.configure(text="Not connected yet. Three steps, once per device.")
        if not self.config['nextcloud_sync'].get():
            self._nextcloud_status.configure(text="Off")
        elif nextcloud == self._checked_nextcloud:
            self._nextcloud_status.configure(text="Connected")
        elif is_nextcloud_ready:
            self._nextcloud_status.configure(text="Not checked yet. Test the connection to be sure.")
        else:
            self._nextcloud_status.configure(text="Needs the server address, the user name and the password.")

        if not self.config['download-images'].get():
            art_status = "Off"
        else:
            art_status = "Ready" if has_art_keys else "Needs keys"
        clouds = [(name, is_ready) for name, key, is_ready in (("Dropbox", 'dropbox_sync', is_dropbox_ready),
                                                                 ("Nextcloud", 'nextcloud_sync', is_nextcloud_ready))
                  if self.config[key].get()]
        if not clouds:
            sync_status = "Off"
        elif not all(is_ready for _, is_ready in clouds):
            sync_status = "Needs setup"
        else:
            sync_status = clouds[0][0] if len(clouds) == 1 else "2 on"
        self._nav_items['art'].set_status(art_status)
        self._nav_items['sync'].set_status(sync_status)

        if self.is_dirty:
            self.save_status.configure(text="Unsaved changes")
        else:
            self.save_status.configure(text="No changes" if self.current_config else "First-time setup")


    def _get(self, key):
        value = self.config[key].get()
        return value.strip('\r\n') if key in UNSTRIPPED else value.strip()


    def _get_nextcloud(self):
        return self._get('nextcloud_url'), self._get('nextcloud_user'), self._get('nextcloud_password')


    def _run_in_background(self, work, on_done):
        """For work that uses the network, which would freeze the window. on_done gets the result in the thread of the window."""
        results = queue.Queue()

        def run():
            try:
                results.put(work())
            except Exception as e:
                # Every result is (True if it worked, a message). Without this, the window would wait forever
                results.put((False, f"That didn't work ({type(e).__name__}). Please check what you entered."))

        threading.Thread(target=run, daemon=True).start()

        def wait():
            try:
                result = results.get_nowait()
            except queue.Empty:
                self.root.after(50, wait)
            else:
                on_done(result)

        self.root.after(50, wait)


    def test_art_keys(self):
        steam_api_key, steamgriddb_api_key = self._get('steam_api_key'), self._get('steamgriddb_api_key')
        self._set_message('art', "Checking...")
        self._run_in_background(lambda: connection_checks.check_art_keys(steam_api_key, steamgriddb_api_key),
                                lambda result: self._set_message('art', result[1], 'success' if result[0] else 'warning'))


    def test_nextcloud(self):
        nextcloud = self._get_nextcloud()
        self._set_message('nextcloud', "Checking...")

        def show(result):
            worked, message = result
            if worked:
                self._checked_nextcloud = nextcloud
            self._set_message('nextcloud', message, 'success' if worked else 'warning')
            self._refresh()

        self._run_in_background(lambda: connection_checks.check_nextcloud(*nextcloud), show)


    # Dropbox

    def _prepare_dropbox(self):
        """Returns the address of the sign-in page for the app key and secret, or None if one of them is missing."""
        credentials = self._get('dropbox_app_key'), self._get('dropbox_app_secret')
        if not all(credentials):
            return None
        setup = self.dropbox_token_setup
        if not setup or (setup.app_key, setup.app_secret) != credentials:
            self.dropbox_token_setup = DropboxTokenSetup(*credentials)
            self.auth_flow = None
        if not self.auth_flow:
            self.auth_flow, self._dropbox_url = self.dropbox_token_setup.start_authorization_flow()
        return self._dropbox_url


    def sign_in_to_dropbox(self):
        url = self._prepare_dropbox()
        if not url:
            self._set_message('dropbox', "Enter the app key and the app secret first.", 'warning')
            return
        if self._open_page(url):
            self._set_message('dropbox', "After you approve access, paste the code from Dropbox here and press Connect. "
                                         "If no browser opened, use \"Copy address\".")
        else:
            self._set_message('dropbox', "Open the address from the clipboard in a browser and approve access. "
                                         "Then paste the code from Dropbox here and press Connect.", 'warning')


    def copy_dropbox_address(self):
        url = self._prepare_dropbox()
        if not url:
            self._set_message('dropbox', "Enter the app key and the app secret first.", 'warning')
            return
        self._copy(url)
        self._set_message('dropbox', "The address of the sign-in page is in the clipboard. Open it in a browser and approve "
                                     "access. Then paste the code from Dropbox here and press Connect.")


    def connect_dropbox(self):
        if self._is_connecting:
            return
        if not self._prepare_dropbox():
            self._set_message('dropbox', "Enter the app key and the app secret first.", 'warning')
            return
        access_code = self._get('dropbox_access_code')
        if not access_code:
            self._set_message('dropbox', "Sign in to Dropbox, then paste the code that it shows you.", 'warning')
            return
        credentials = self._get('dropbox_app_key'), self._get('dropbox_app_secret')
        setup, auth_flow = self.dropbox_token_setup, self.auth_flow
        self._set_message('dropbox', "Connecting...")
        self._set_connecting(True)
        self._run_in_background(lambda: _exchange_access_code(setup, auth_flow, access_code),
                                lambda result: self._finish_dropbox_sign_in(credentials, result))


    def _finish_dropbox_sign_in(self, credentials, result):
        """Returns True if Dropbox accepted the access code."""
        worked, value = result
        self._set_connecting(False)
        if worked:
            self._new_dropbox_sign_in = (*credentials, value)
            self.auth_flow = None  # A code only works once
            self.config['dropbox_access_code'].set('')
            self._set_message('dropbox', "Connected. Save to keep the sign-in.", 'success')
        else:
            self._set_message('dropbox', value, 'warning')
        self._refresh()
        return worked


    def _set_connecting(self, is_connecting):
        self._is_connecting = is_connecting
        self._connect_button.configure(state='disabled' if is_connecting else 'normal')


    def _get_refresh_token(self, app_key, app_secret):
        """The sign-in only works with the app key and secret that it was made with."""
        if self._new_dropbox_sign_in and self._new_dropbox_sign_in[:2] == (app_key, app_secret):
            return self._new_dropbox_sign_in[2]
        saved = (self.current_config.get('dropbox_app_key') or '').strip(), (self.current_config.get('dropbox_app_secret') or '').strip()
        if saved == (app_key, app_secret):
            return self.current_config.get('dropbox_refresh_token')
        return None


    # Saving and closing

    def _find_problem(self):
        """Returns (page, name of the message, text) for a setting that can't be saved as it is."""
        if self.account_scope.get() == SOME_ACCOUNTS:
            steam_ids, invalid = parse_steam_ids(self.account_ids.get())
            if invalid:
                return 'library', 'accounts', f"'{invalid[0]}' is not a SteamID64 (17 digits)."
            if not steam_ids:
                return 'library', 'accounts', f"Enter at least one SteamID64, or choose \"{ALL_ACCOUNTS}\"."
        return None


    def _save_config(self, run=False):
        """Reads all values from the window before it is closed."""
        problem = self._find_problem()
        if problem:
            page, name, text = problem
            self.show_page(page)
            self._set_message(name, text, 'warning')
            return

        if self._is_connecting:
            # Its result would be lost, and the code can't be used a second time
            self.show_page('sync')
            self._set_message('dropbox', "Still connecting to Dropbox. Save again in a moment.", 'warning')
            return

        # A code that was pasted without pressing Connect
        if self.config['dropbox_sync'].get() and self._get('dropbox_access_code') and self._prepare_dropbox():
            credentials = self._get('dropbox_app_key'), self._get('dropbox_app_secret')
            result = _exchange_access_code(self.dropbox_token_setup, self.auth_flow, self._get('dropbox_access_code'))
            if not self._finish_dropbox_sign_in(credentials, result):
                self.show_page('sync')
                return

        self.final_config = {}
        for key, variable in self.config.items():
            # Pasted keys often end in a space
            self.final_config[key] = self._get(key) if isinstance(variable, tk.StringVar) else variable.get()
        self.run_requested = run
        self.root.quit()


    def _close(self):
        if self.is_dirty and not messagebox.askyesno("Steam Beautifier", "Close without saving your changes?", parent=self.root):
            return
        self.root.quit()


    def get_config(self):
        # Later than customtkinter, which hides and shows the window once as it starts
        self.root.after(300, self._bring_to_front)
        self.root.mainloop()

        # If the window was closed without saving, final_config is None
        if self.final_config is None:
            return None

        config = dict(self.final_config)
        config.pop('dropbox_access_code', None)
        refresh_token = self._get_refresh_token(config.get('dropbox_app_key'), config.get('dropbox_app_secret'))
        if refresh_token:
            config['dropbox_refresh_token'] = refresh_token
        return config


    def _bring_to_front(self):
        """
        The settings app hides its console as it starts, see console_window. Windows then hands the foreground to
        another program, so this window would open behind it, or without the keyboard.
        """
        if not IS_WINDOWS or self.root.state() == 'withdrawn':
            return
        self.root.lift()
        self.root.attributes('-topmost', True)  # Also works where the app may not take the foreground itself
        self.root.after(200, lambda: self.root.attributes('-topmost', False))
        self.root.focus_force()


    def _place_window(self):
        """In the middle of the screen, and smaller than usual if the screen is."""
        scale = self.root._get_window_scaling()
        screen_width, screen_height = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        # The rest is for the title bar and the taskbar
        width = int(min(WIDTH, screen_width / scale - 40))
        height = int(min(HEIGHT, screen_height / scale - 120))
        x = max(int((screen_width - width * scale) / 2), 0)
        y = max(int((screen_height - height * scale) / 2 - 30 * scale), 0)
        self.root.geometry(f'{width}x{height}+{x}+{y}')
        self.root.minsize(min(860, width), min(480, height))


class _NavItem:
    """A page in the sidebar: an icon, the name and a short status."""

    def __init__(self, parent, gui, page, title):
        self.is_selected = False
        self.frame = ctk.CTkFrame(parent, fg_color='transparent', corner_radius=8, height=44)
        self.frame.pack(fill='x', padx=12, pady=2)
        self.frame.pack_propagate(False)
        self.images = {is_selected: ctk.CTkImage(make_icon(page, ACCENT if is_selected else NAV_TEXT), size=(18, 18))
                       for is_selected in (False, True)}
        self.icon = ctk.CTkLabel(self.frame, text='', image=self.images[False], width=18)
        self.icon.pack(side='left', padx=(12, 10))
        self.title = ctk.CTkLabel(self.frame, text=title, font=gui.fonts['body'], text_color=NAV_TEXT, anchor='w')
        self.title.pack(side='left')
        self.status = ctk.CTkLabel(self.frame, text='', font=gui.fonts['tiny'], text_color=MUTED, anchor='e')
        self.status.pack(side='right', padx=(0, 12))
        for widget in (self.frame, self.icon, self.title, self.status):
            widget.bind('<Button-1>', lambda event: gui.show_page(page))
            widget.bind('<Enter>', lambda event: self._set_hover(True))
            widget.bind('<Leave>', lambda event: self._set_hover(False))

    def set_selected(self, is_selected):
        self.is_selected = is_selected
        self.frame.configure(fg_color=SELECTED if is_selected else 'transparent')
        self.icon.configure(image=self.images[is_selected])
        self.title.configure(text_color='#FFFFFF' if is_selected else NAV_TEXT)

    def set_status(self, text):
        self.status.configure(text=text)

    def _set_hover(self, is_hovered):
        if not self.is_selected:
            self.frame.configure(fg_color=CARD if is_hovered else 'transparent')


def _exchange_access_code(setup, auth_flow, access_code):
    """Returns (True, the refresh token) or (False, a message for the user). Uses the network."""
    try:
        return True, setup.get_authorization_token_with_access_code(auth_flow, access_code).refresh_token
    except Exception as e:
        return False, f"Dropbox didn't accept the code ({type(e).__name__}). Sign in again to get a new one."


if __name__ == "__main__":
    # To try the window without saving anything. Run it from the project folder with src on the PYTHONPATH
    with open('config_schema.json', 'r') as schema_file:
        schema = json.load(schema_file)

    root = create_root()
    config_app = ConfigPromptGui(root, schema, can_run=True)
    user_config = config_app.get_config()
    print("Saved" if user_config else "Closed without saving")
