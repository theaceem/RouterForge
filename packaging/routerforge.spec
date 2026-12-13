# Two portable Windows executables: GUI and console CLI.
# Run from the repository root:
#   pip install -e .[gui,secure,pdf,build]
#   pyinstaller packaging/routerforge.spec
from pathlib import Path
from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH).resolve().parent.parent
SRC = ROOT / "src"
DATA = SRC / "routerforge" / "data"
datas = [(str(DATA), "routerforge/data")]
hidden = collect_submodules("paramiko") + ["cryptography", "reportlab.graphics.barcode.qr"]
icon = str(DATA / "routerforge.ico")

def build(entry, name, console):
    analysis = Analysis(
        [str(ROOT / "packaging" / entry)],
        pathex=[str(SRC)],
        datas=datas,
        hiddenimports=hidden,
    )
    pyz = PYZ(analysis.pure)
    return EXE(
        pyz, analysis.scripts, analysis.binaries, analysis.datas, [],
        name=name, console=console, upx=False,
        icon=icon if name == "RouterForge" else None,
    )

gui_exe = build("entry_gui.py", "RouterForge", console=False)
cli_exe = build("entry_cli.py", "routerforge-cli", console=True)
