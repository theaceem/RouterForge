# Building and running

## Everyday use: the ready-made .exe
Download `RouterForge.exe` from the GitHub **Releases** page and double-click it. No Python needed.
`routerforge-cli.exe` is the same program for the console / scripts.

## From source
```
pip install -e .[gui,secure,pdf]
routerforge            # opens the GUI
routerforge --help     # all commands
```
`scripts/run.bat` (Windows) and `scripts/run.sh` (Linux/macOS) create a virtualenv and start the GUI.

## Building the .exe yourself
```
pip install -e .[gui,secure,pdf,build]
pyinstaller packaging/routerforge.spec
```
The release workflow (`.github/workflows/release.yml`) does this on every `v*` tag.
A tagged release builds both portable executables and a per-user Windows installer with a Start menu shortcut. The installer is attached to the GitHub Release.
If PyInstaller complains about missing data files, check the `datas` line in the spec
(`src/routerforge/data` must end up inside the bundle).

## Tests
```
python -m unittest discover -s tests -v
```
Linux/macOS run everything, including the router emulator (needs a POSIX `sh`). Windows runs the unit tests.
`tests/test_gui.py` needs PySide6 and runs headless (`QT_QPA_PLATFORM=offscreen`).
