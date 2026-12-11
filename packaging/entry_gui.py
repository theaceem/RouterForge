"""PyInstaller entry point: double-click -> GUI."""
import sys

from routerforge.cli import main

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:] or ["gui"]))
