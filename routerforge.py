"""Запуск RouterForge. `python routerforge.py --demo` — прогон на эмуляторе без роутера."""
import sys

if __name__ == "__main__":
    import rf_gui
    rf_gui.main(demo="--demo" in sys.argv)
