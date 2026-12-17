import os
import stat

from filemanagers.atomic_file import replace_when_complete
from steam.steam_directory_finder import get_steam_path


paths = ['steamui', 'css', 'sp.css']
css_class_name = "_17uEBe5Ri8TMsnfELvs8-N"
new_guts = "display: none !important;"

def get_modified_steam_css(data):
    search = css_class_name + "{"
    index_start = data.find(search)
    if index_start == -1:
        print("String '{}' not found.".format(search))
        return data

    index_end = data.find("}", index_start)
    if index_end == -1:
        print("Closing brace '}}' not found after '{}'.".format(search))
        return data

    padding = ""
    guts = data[index_start + len(search):index_end]
    while len(guts) > len(new_guts) + len(padding):
        padding += " "

    return data[:index_start] + search + new_guts + padding + data[index_end:]

def remove_whats_new():
    """Returns True if the section is hidden."""
    steam_path = get_steam_path()
    if not steam_path:
        print("Steam installation not found.")
        return False
    file = os.path.join(steam_path, *paths)
    # print('Modifying %s', file)
    try:
        if not os.path.exists(file):
            print("Steam stylesheet not found: '{}'. A Steam update may have renamed it.".format(file))
            return False

        with open(file, 'rb') as f:
            data = f.read().decode('utf-8')

        modified_data = get_modified_steam_css(data)

        if modified_data != data:
            # A read-only file can't be replaced on Windows
            mode = stat.S_IMODE(os.stat(file).st_mode) | stat.S_IWUSR
            os.chmod(file, mode)
            # An incomplete stylesheet would break Steam's window
            with replace_when_complete(file) as temp_path:
                with open(temp_path, 'wb') as f:
                    f.write(modified_data.encode('utf-8'))
                os.chmod(temp_path, mode)
        return css_class_name + "{" + new_guts in modified_data
    except Exception as e:
        print(e)
        return False

if __name__ == "__main__":
    # If the script is executed directly, call the main function
    print("Removing 'What's New' shelf from Steam library.")
    remove_whats_new()
