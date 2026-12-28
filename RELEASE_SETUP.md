# Releases

Devices with automatic updates install the latest GitHub release the next time the app runs. **Publishing a release therefore runs it on all of these devices.**

## Publishing a release

1. Merge your changes into `main`.
2. Go to GitHub → Actions → Release → Run workflow.
3. Choose which part of the version number to increase, and click "Run workflow".

The workflow runs the tests, builds the executables, checks that they start, and only then publishes the release with all files. It needs no tokens or other setup.

You don't need to edit `src/version.py`: the workflow puts the version number in the executables. The `0.0.0.dev0` in the repository marks your own builds, which never update themselves.

## If a release is broken

Publish a fixed one. Devices also look for it if the broken one crashes at the start. They only ever install a higher version number, so deleting the release only helps devices that haven't updated yet. If you delete one, keep its tag: the workflow counts up from the highest tag, so that the fixed release gets a new number.

For the same reason, don't create releases or tags with a version number by hand: devices never leave one that is too high.

## Trying a version first

Tick "Pre-release" when you run the workflow. Devices don't install it automatically, so download it by hand where you want to try it. If it works, edit the release on GitHub, untick "Set as a pre-release" and tick "Set as the latest release". Devices then install it.

## What a release contains

- `Setup_SteamBeautifier.exe`: the Windows installer, made by Inno Setup from `packaging/windows/steam_beautifier.iss`. Inno Setup is part of the Windows systems that GitHub runs the workflow on.
- `steam_beautifier_linux.tar.gz`: both Linux executables, their icons and `install_steambeautifier_linux.sh`. `scripts/build_linux.sh` creates it.
- `install_steambeautifier_linux.sh`: also downloads the package if the app isn't next to it. `scripts/prepare_linux_installer.sh` writes the version and the SHA-256 checksum of the package in it, so it only installs the package of its own release. The copies in the repository and in the package don't have these.
- The executables as single files. The updater downloads these, and people can use them without installing.

The workflow installs the installer and unpacks the package, and checks that the apps in them start.

The files are not signed, so Windows warns about them the first time.

## What the updater relies on

- `/releases/latest` of the GitHub API, which leaves out drafts and pre-releases.
- The names `steam_beautifier` and `steam_beautifier_config` (with `.exe` for Windows). Don't rename them. It ignores the other files of a release.
- The SHA-256 checksum that GitHub calculates for each file.
- `--version`, which has to print the version number of the release and nothing else.

## Dependencies

The workflow only installs the exact files that are listed with their checksums in `packaging/requirements`. After you change `requirements.txt`, `requirements-windows.txt` or `packaging/requirements/build.in`, or to get newer versions of the indirect dependencies (add `--upgrade`), generate the lists again. The workflow stops if they don't fit.

```
pip install uv
uv pip compile --generate-hashes --python-version 3.12 --universal packaging/requirements/build.in -o packaging/requirements/build.txt
uv pip compile --generate-hashes --python-version 3.12 --python-platform linux requirements.txt -o packaging/requirements/linux.txt
uv pip compile --generate-hashes --python-version 3.12 --python-platform windows requirements-windows.txt -o packaging/requirements/windows.txt
```

## Security

The checksum protects against damaged and incomplete downloads, but anyone who can publish a release in this repository can run code on your devices. To protect it:

- Use two-factor authentication or a passkey for your GitHub account.
- Turn on Settings → General → Releases → "Enable release immutability", so that the files of a published release can't be replaced.

## Linux

The Linux executables need the glibc version of the system that builds them, or a newer one. Before you move the build to a newer Ubuntu, check that the Steam Deck has at least that version (`ldd --version`).
