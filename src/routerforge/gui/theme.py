"""Dark/light theme (Qt style sheets)."""

TOKENS = {
    "dark": dict(bg="#14171c", panel="#1c2027", card="#222834", border="#2c3340", text="#e8ecf2", muted="#8b95a7",
                 accent="#2dd4bf", accent_text="#06201c", danger="#f87171", warn="#fbbf24", ok="#34d399", input="#171b22"),
    "light": dict(bg="#f4f6f9", panel="#ffffff", card="#ffffff", border="#dde2ea", text="#1b2230", muted="#667085",
                  accent="#0d9488", accent_text="#ffffff", danger="#dc2626", warn="#b45309", ok="#059669", input="#f8fafc"),
}


def resolve(mode: str, palette_is_dark: bool) -> str:
    return mode if mode in TOKENS else ("dark" if palette_is_dark else "light")


def qss(mode: str) -> str:
    c = TOKENS[mode]
    return f"""
* {{ font-family: "Segoe UI", "Inter", "Noto Sans", sans-serif; font-size: 13px; }}
QMainWindow, QWidget#root {{ background: {c['bg']}; color: {c['text']}; }}
QWidget {{ color: {c['text']}; }}
QFrame#sidebar {{ background: {c['panel']}; border-right: 1px solid {c['border']}; }}
QLabel#brand {{ font-size: 17px; font-weight: 700; padding: 18px 16px 10px 16px; }}
QPushButton#nav {{ text-align: left; padding: 10px 16px; border: none; border-radius: 8px; margin: 2px 10px; background: transparent; color: {c['muted']}; }}
QPushButton#nav:hover {{ background: {c['card']}; color: {c['text']}; }}
QPushButton#nav:checked {{ background: {c['card']}; color: {c['accent']}; font-weight: 600; }}
QFrame#card {{ background: {c['card']}; border: 1px solid {c['border']}; border-radius: 12px; }}
QLabel#h1 {{ font-size: 20px; font-weight: 700; }}
QLabel#h2 {{ font-size: 14px; font-weight: 600; }}
QLabel#muted {{ color: {c['muted']}; }}
QLabel#badge {{ background: {c['warn']}; color: #1b1300; border-radius: 6px; padding: 2px 8px; font-size: 11px; font-weight: 600; }}
QLineEdit, QPlainTextEdit, QComboBox, QListWidget, QTableWidget {{ background: {c['input']}; border: 1px solid {c['border']}; border-radius: 8px; padding: 7px 9px; selection-background-color: {c['accent']}; selection-color: {c['accent_text']}; }}
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus {{ border: 1px solid {c['accent']}; }}
QComboBox QAbstractItemView {{ background: {c['card']}; border: 1px solid {c['border']}; selection-background-color: {c['accent']}; selection-color: {c['accent_text']}; }}
QPushButton {{ background: {c['card']}; border: 1px solid {c['border']}; border-radius: 8px; padding: 8px 16px; }}
QPushButton:hover {{ border-color: {c['accent']}; }}
QPushButton:disabled {{ color: {c['muted']}; }}
QPushButton#primary {{ background: {c['accent']}; color: {c['accent_text']}; border: none; font-weight: 700; padding: 10px 22px; }}
QPushButton#primary:hover {{ background: {c['accent']}; }}
QPushButton#primary:disabled {{ background: {c['border']}; color: {c['muted']}; }}
QPushButton#danger {{ color: {c['danger']}; }}
QPushButton#link {{ border: none; background: transparent; color: {c['accent']}; padding: 4px 0; text-align: left; }}
QListWidget#steps {{ border: none; background: transparent; }}
QListWidget#steps::item {{ padding: 7px 4px; }}
QPlainTextEdit#log {{ font-family: "Cascadia Mono", "Consolas", "DejaVu Sans Mono", monospace; font-size: 12px; }}
QHeaderView::section {{ background: {c['panel']}; border: none; padding: 6px; color: {c['muted']}; }}
QCheckBox {{ spacing: 8px; }}
QScrollBar:vertical {{ background: transparent; width: 10px; }}
QScrollBar::handle:vertical {{ background: {c['border']}; border-radius: 5px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
"""
