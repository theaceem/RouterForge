# PyInstaller spec: a single portable RouterForge.exe (GUI) and routerforge-cli.exe (console).
# Build:  pip install -e .[gui,secure,pdf,build]  &&  pyinstaller packaging/routerforge.spec
# NOTE: not yet verified on a real build machine - see docs/BUILDING.md.
from PyInstaller.utils.hooks import collect_submodules

datas = [("../src/routerforge/data", "routerforge/data")]
hidden = collect_submodules("paramiko") + ["cryptography", "reportlab.graphics.barcode.qr"]

def build(name, console):
    a = Analysis(["entry_gui.py"], pathex=["../src"], datas=datas, hiddenimports=hidden)
    pyz = PYZ(a.pure)
    return EXE(pyz, a.scripts, a.binaries, a.datas, [], name=name, console=console, upx=False,
               icon="../src/routerforge/data/routerforge.ico" if name == "RouterForge" else None)

gui_exe = build("RouterForge", console=False)
cli_exe = build("routerforge-cli", console=True)
