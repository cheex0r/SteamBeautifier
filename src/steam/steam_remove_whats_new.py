import os
import re
import stat

from filemanagers.atomic_file import replace_when_complete
from steam.steam_directory_finder import get_steam_path


# Legacy path and class name kept for older Steam builds
paths = ['steamui', 'css', 'sp.css']
css_class_name = "_17uEBe5Ri8TMsnfELvs8-N"
new_guts = "display: none !important;"

# Stable localization key rendered inside the desktop "What's New" shelf
_WHATS_NEW_MARKER = re.compile(r'name\s*:\s*[\w$]+\(\s*[`\'"]#LibraryHome_NewUpdates[`\'"]\s*\)')
_DIV_CLASS_PATTERN = re.compile(
    r'[`\'"]div[`\'"]\s*,\s*\{\s*className\s*:\s*([\w$]+\([^)]*\)|[`\'"][A-Za-z0-9_-]+[`\'"]|[\w$]+)'
)
_DESTRUCTURED_CLASS_PROP = re.compile(r'(?:\b(?:let|const|var)\s*|\()\s*\{[^}]*\bclassName\s*:\s*([\w$]+)')
_JS_KEYWORDS = frozenset(('void', 'null', 'undefined', 'true', 'false'))


def _find_css_rule_bounds(data, target_class_name):
    pattern = re.compile(r'(?:^|[};]|\*/)\s*(\.' + re.escape(target_class_name) + r'\{)')
    match = pattern.search(data)
    if not match:
        return None
    index_start = match.start(1)
    selector = match.group(1)
    index_end = data.find("}", index_start + len(selector))
    if index_end == -1:
        print("Closing brace '}' not found after '{}'.".format(selector))
        return None
    return index_start, selector, index_end


def _resolve_js_class_constant(js, ident, before_pos):
    pattern = re.compile(r'(?:[,;\s]|var|let|const)' + re.escape(ident) + r'\s*=\s*[`\'"]([A-Za-z0-9_-]+)[`\'"]')
    # Prefer a definition near the component to avoid matching unrelated globals with the same minified name
    nearby_start = max(0, before_pos - 100_000)
    matches = list(pattern.finditer(js, nearby_start, before_pos))
    if not matches and nearby_start > 0:
        matches = list(pattern.finditer(js, 0, nearby_start))
    return matches[-1].group(1) if matches else None


def _find_whats_new_class_candidates(js):
    candidates = []
    if '#LibraryHome_NewUpdates' not in js:
        return candidates

    for marker in _WHATS_NEW_MARKER.finditer(js):
        window = js[max(0, marker.start() - 400):marker.start()]
        div_matches = list(_DIV_CLASS_PATTERN.finditer(window))
        if not div_matches:
            continue
        expr = div_matches[-1].group(1)

        render_window = js[max(0, marker.start() - 2500):marker.start()]
        prop_vars = set(_DESTRUCTURED_CLASS_PROP.findall(render_window))

        arg_region = expr[expr.find('(') + 1:expr.rfind(')')] if '(' in expr else expr
        for lit in re.findall(r'[`\'"]([A-Za-z0-9_-]+)[`\'"]', arg_region):
            if lit not in candidates:
                candidates.append(lit)
        for ident in re.findall(r'\b([A-Za-z_$][\w$]*)\b', arg_region):
            if ident in _JS_KEYWORDS or ident in prop_vars:
                continue
            resolved = _resolve_js_class_constant(js, ident, marker.start())
            if resolved and resolved not in candidates:
                candidates.append(resolved)

    return candidates


def _find_whats_new_stylesheet(steam_path):
    """Returns (stylesheet_path, class_name) for the What's New shelf, or (None, None)."""
    steamui_dir = os.path.join(steam_path, 'steamui')
    css_dir = os.path.join(steamui_dir, 'css')
    if not os.path.isdir(css_dir):
        print("Steam stylesheet directory not found: '{}'. A Steam update may have moved it.".format(css_dir))
        return None, None

    legacy_file = os.path.join(steam_path, *paths)
    if os.path.isfile(legacy_file):
        with open(legacy_file, 'rb') as f:
            data = f.read().decode('utf-8', errors='ignore')
        if _find_css_rule_bounds(data, css_class_name) is not None:
            return legacy_file, css_class_name

    candidates = []
    for entry in sorted(os.listdir(steamui_dir)):
        if not entry.endswith('.js'):
            continue
        js_path = os.path.join(steamui_dir, entry)
        if not os.path.isfile(js_path):
            continue
        with open(js_path, 'rb') as f:
            js = f.read().decode('utf-8', errors='ignore')
        for candidate in _find_whats_new_class_candidates(js):
            if candidate not in candidates:
                candidates.append(candidate)

    if css_class_name not in candidates:
        candidates.append(css_class_name)

    css_files = sorted(
        os.path.join(css_dir, entry)
        for entry in os.listdir(css_dir)
        if entry.endswith('.css') and os.path.isfile(os.path.join(css_dir, entry))
    )
    loaded_css = []
    for css_path in css_files:
        with open(css_path, 'rb') as f:
            loaded_css.append((css_path, f.read().decode('utf-8', errors='ignore')))

    for candidate in candidates:
        for css_path, data in loaded_css:
            if _find_css_rule_bounds(data, candidate) is not None:
                return css_path, candidate

    print("Could not find the 'What's New' stylesheet rule in '{}'.".format(css_dir))
    return None, None


def get_modified_steam_css(data, target_class_name=None):
    target_class = target_class_name or css_class_name
    rule = _find_css_rule_bounds(data, target_class)
    if rule is None:
        print("String '.{}{{' not found.".format(target_class))
        return data

    index_start, selector, index_end = rule
    padding = ""
    guts = data[index_start + len(selector):index_end]
    while len(guts) > len(new_guts) + len(padding):
        padding += " "

    return data[:index_start] + selector + new_guts + padding + data[index_end:]


def remove_whats_new():
    """Returns True if the section is hidden."""
    steam_path = get_steam_path()
    if not steam_path:
        print("Steam installation not found.")
        return False
    try:
        file, target_class = _find_whats_new_stylesheet(steam_path)
        if not file:
            return False

        with open(file, 'rb') as f:
            data = f.read().decode('utf-8')

        modified_data = get_modified_steam_css(data, target_class)

        if modified_data != data:
            # A read-only file can't be replaced on Windows
            mode = stat.S_IMODE(os.stat(file).st_mode) | stat.S_IWUSR
            os.chmod(file, mode)
            # An incomplete stylesheet would break Steam's window
            with replace_when_complete(file) as temp_path:
                with open(temp_path, 'wb') as f:
                    f.write(modified_data.encode('utf-8'))
                os.chmod(temp_path, mode)
        return "." + target_class + "{" + new_guts in modified_data
    except Exception as e:
        print(e)
        return False


if __name__ == "__main__":
    # If the script is executed directly, call the main function
    print("Removing 'What's New' shelf from Steam library.")
    remove_whats_new()
