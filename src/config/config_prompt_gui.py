import json
import tkinter as tk
import webbrowser

from cloud.dropbox_token_setup import DropboxTokenSetup


class ConfigPromptGui:
    def __init__(self, root, schema, current_config=None):
        self.root = root
        self.schema = schema
        self.current_config = current_config or {}
        self.root.title("Steam Beautifier Configuration")

        # Configure padding around the main window
        self.root.configure(padx=20, pady=20)
        
        self.config = {}
        self.entries = {}
        self.links = {}  # To store all link widgets
        self.visible_states = {} # Track password visibility states

        # Below the form, and never cut off: on small screens, only the form gets less space and can be scrolled
        self.save_button = tk.Button(root, text="Save", command=self._save_config)
        self.save_button.pack(side='bottom', pady=10)
        form = self._create_scrollable_form()

        row = 0
        for group_key, items in schema.items():
            group = tk.LabelFrame(form, text=group_key, padx=5, pady=5)
            group.pack(padx=10, pady=10)  # Use pack for the frame itself
            group_row = 0
            for key, config in items.items():
                self.add_item_to_group(group, key, config, group_row)
                group_row += 1
            row += 1

        self._update_dropbox_url()
        self._update_visibility()
        self.final_config = None

        # At the top of the screen, where the whole window fits
        root.update_idletasks()
        root.geometry(f'+{max(root.winfo_screenwidth() - root.winfo_reqwidth(), 0) // 2}+0')


    def _create_scrollable_form(self):
        canvas = tk.Canvas(self.root, highlightthickness=0)
        scrollbar = tk.Scrollbar(self.root, command=canvas.yview)
        scrollbar.pack(side='right', fill='y')
        canvas.pack(side='left', fill='both', expand=True)
        canvas.configure(yscrollcommand=scrollbar.set)
        form = tk.Frame(canvas)
        canvas.create_window(0, 0, window=form, anchor='nw')

        def fit(event):
            # The rest is for the title bar, the taskbar and the space around the form
            available = self.root.winfo_screenheight() - self.save_button.winfo_reqheight() - 160
            canvas.configure(scrollregion=(0, 0, event.width, event.height), width=event.width, height=min(event.height, available))

        form.bind('<Configure>', fit)
        self.root.bind('<MouseWheel>', lambda event: canvas.yview_scroll(-1 if event.delta > 0 else 1, 'units'))
        self.root.bind('<Button-4>', lambda event: canvas.yview_scroll(-1, 'units'))  # The mouse wheel on Linux
        self.root.bind('<Button-5>', lambda event: canvas.yview_scroll(1, 'units'))
        return form


    def add_item_to_group(self, group, key, config, row):
        # Create a label and the corresponding widget for each config
        tk.Label(group, text=config['description']).grid(row=row, column=0, sticky='w', padx=5, pady=5)
        
        # Determine initial value (from current_config or default)
        initial_value = self.current_config.get(key, config['default'])

        if config['type'] == 'bool':
            # For boolean values, create a Checkbutton
            self.config[key] = tk.BooleanVar(value=initial_value)
            self.entries[key] = tk.Checkbutton(group, variable=self.config[key])
            self.entries[key].grid(row=row, column=1, sticky='w', padx=5, pady=5)
        elif config['type'] == 'str':
            # For string values, create an Entry field
            self.config[key] = tk.StringVar(value=initial_value)
            
            is_secret = config.get('secret', False)
            entry_opts = {}
            if is_secret:
                entry_opts['show'] = '*'
                
            self.entries[key] = tk.Entry(group, textvariable=self.config[key], **entry_opts)
            self.entries[key].grid(row=row, column=1, sticky='w', padx=5, pady=5)

            if is_secret:
                # Add show/hide toggle for secrets
                # Using a distinct internal name or logic
                self.visible_states[key] = False
                
                # Using a small button or checkbutton for toggle
                # Using Checkbutton for "Show"
                show_var = tk.BooleanVar(value=False)
                # Keep reference to avoid garbage collection if needed
                # We can use a lambda to toggle
                toggle_btn = tk.Checkbutton(group, text="Show", variable=show_var, 
                                            command=lambda k=key, v=show_var: self._toggle_password(k, v))
                toggle_btn.grid(row=row, column=2, sticky='w', padx=5)

            # Track changes to specific fields
            if key in ('dropbox_app_key', 'dropbox_app_secret'):
                self.config[key].trace_add("write", self._update_dropbox_url)
            
            # Add a link if a URL is provided
            if 'url' in config:
                # If secret, shift link column
                col = 3 if is_secret else 2
                self._create_link(group, key, config.get('link_text', "Get Key"), config['url'], row, col)


    def _toggle_password(self, key, var):
        entry = self.entries[key]
        if var.get():
            entry.config(show="")
        else:
            entry.config(show="*")


    def _save_config(self):
        """Read all values from widgets before destroying the window."""
        self.final_config = {}
        for key, var in self.config.items():
            self.final_config[key] = var.get()
        self.root.quit()


    def get_config(self):
        self.root.mainloop()
        
        # If the window was closed with X, final_config will be None.
        if self.final_config is None:
            return None

        config = self.final_config
        access_code = config.pop('dropbox_access_code', '').strip()

        # Keep the existing Dropbox sign-in unless the app credentials changed
        refresh_token = self.current_config.get('dropbox_refresh_token')
        if refresh_token and \
           config.get('dropbox_app_key') == self.current_config.get('dropbox_app_key') and \
           config.get('dropbox_app_secret') == self.current_config.get('dropbox_app_secret'):
            config['dropbox_refresh_token'] = refresh_token

        if config.get('dropbox_sync') and \
           config.get('dropbox_app_key') and \
           config.get('dropbox_app_secret') and \
           access_code:
            try:
                self._update_dropbox_url()
                oauth_result = self.dropbox_token_setup.get_authorization_token_with_access_code(self.auth_flow, access_code)
                config['dropbox_refresh_token'] = oauth_result.refresh_token
            except Exception as e:
                print(f"Failed to get DropBox token: {e}")

        return config


    def _update_dropbox_url(self, *args):
        app_key = self.config.get('dropbox_app_key').get()
        app_secret = self.config.get('dropbox_app_secret').get()
        if app_key and app_secret:
            if (
                not hasattr(self, 'dropbox_token_setup')
                or self.dropbox_token_setup.app_key != app_key
                or self.dropbox_token_setup.app_secret != app_secret
            ): 
                self.dropbox_token_setup = DropboxTokenSetup(app_key, app_secret)
            auth_flow, url = self.dropbox_token_setup.start_authorization_flow()
            self.auth_flow = auth_flow

            # Point the access code link at the sign-in page for these credentials
            self.links['dropbox_access_code'].bind("<Button-1>", lambda e: webbrowser.open_new(url))


    def _create_link(self, root, key, text, url, row, column):
        link = tk.Label(root, text=text, fg="blue", cursor="hand2")
        link.grid(row=row, column=column, padx=5, pady=5, sticky='w')  # Use grid instead of pack
        link.bind("<Button-1>", lambda e: webbrowser.open_new(url))
        self.links[key] = link  # Store the link widget


    def _update_visibility(self):
        def are_dependencies_met(dependencies):
            # Ensure all dependencies are met
            try:
                return all(self.config[dep].get() for dep in dependencies)
            except KeyError as e:
                # print(f"KeyError: '{e.args[0]}' - Check if '{e.args[0]}' is defined in the schema.")
                return False

        for group_key, items in self.schema.items():
            for key, config in items.items():
                # Check if there are dependencies for this config item
                if 'depends_on' in config:
                    dependencies = config['depends_on']
                    
                    # Ensure dependencies is always a list
                    if isinstance(dependencies, str):
                        dependencies = [dependencies]

                    # Check if all dependencies are met
                    if are_dependencies_met(dependencies):
                        self.entries[key].config(state='normal')
                        # Special handling for 'dropbox_access_code' and other specific keys
                        if key == 'dropbox_access_code' and key in self.links:
                            self.links[key].grid()  # Show the link if dependencies are met
                    else:
                        self.entries[key].config(state='disabled')
                        if key == 'dropbox_access_code' and key in self.links:
                            self.links[key].grid_remove()  # Hide the link if dependencies are not met
                        # Reset to default if the dependencies are not met BUT only if strictly necessary?
                        # Actually if we disable it, usually we might want to keep the value or reset?
                        # Resetting might be annoying if user just toggled parent briefly.
                        # Original code reset it:
                        # self.config[key].set(config['default']) 
                        # I'll keep it for now primarily for boolean sub-options, but for text it might be annoying.
                        pass
                else:
                    # If no dependencies, ensure the entry is enabled by default
                    self.entries[key].config(state='normal')

        # Schedule the next update if needed
        self.root.after(100, self._update_visibility)


if __name__ == "__main__":
    with open('config_schema.json', 'r') as schema_file:
        schema = json.load(schema_file)

    root = tk.Tk()
    # Test with empty config
    config_app = ConfigPromptGui(root, schema)
    user_config = config_app.get_config()
    print("User Config:", user_config)
