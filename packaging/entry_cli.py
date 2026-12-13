"""PyInstaller entry point for the console CLI."""
import sys

from routerforge.cli import main

if __name__ == "__main__":
    # Unlike the GUI executable, the console executable should show CLI help
    # when launched without arguments.
    sys.exit(main(sys.argv[1:] or ["--help"]))
