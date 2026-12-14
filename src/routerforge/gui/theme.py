"""Light/dark themes (Qt style sheet + palette). Switching is live: call apply_theme() again."""

TOKENS = {
    # Graphite surfaces and orange highlights from the approved RouterForge.html concept.
    "dark": dict(bg="#202020", panel="#191919", card="#252525", card2="#292929", border="#414141", text="#eeeeee",
                 muted="#aaaaaa", accent="#ff7900", accent_text="#151515", accent_soft="#392b20", accent_ink="#ffad66",
                 danger="#ef8c81", danger_soft="#482d2b", warn="#e3b46d", warn_soft="#443727", ok="#63d887",
                 input="#262626", hover="#303030"),
    "light": dict(bg="#f4f6f3", panel="#ffffff", card="#ffffff", card2="#f4f6f2", border="#e2e8e0", text="#202923",
                  muted="#6f7b73", accent="#c65b00", accent_text="#ffffff", accent_soft="#fff0e2", accent_ink="#a34800",
                  danger="#b64b42", danger_soft="#faecea", warn="#a76b20", warn_soft="#fbf2e4", ok="#c65b00",
                  input="#f7f8f5", hover="#eef3ee"),
}


def resolve(mode: str, system_is_dark: bool) -> str:
    return mode if mode in TOKENS else ("dark" if system_is_dark else "light")


def apply_theme(app, mode: str) -> None:
    """Set the style sheet and a matching palette on the whole application (works at any time)."""
    from PySide6.QtGui import QColor, QPalette
    c = TOKENS[mode]
    pal = QPalette()
    for role, key in ((QPalette.Window, "bg"), (QPalette.Base, "input"), (QPalette.AlternateBase, "card2"),
                      (QPalette.Button, "card"), (QPalette.Text, "text"), (QPalette.WindowText, "text"),
                      (QPalette.ButtonText, "text"), (QPalette.ToolTipBase, "card"), (QPalette.ToolTipText, "text"),
                      (QPalette.Highlight, "accent"), (QPalette.HighlightedText, "accent_text"),
                      (QPalette.PlaceholderText, "muted")):
        pal.setColor(role, QColor(c[key]))
    app.setPalette(pal)
    app.setStyleSheet(qss(mode))


def qss(mode: str) -> str:
    c = TOKENS[mode]
    return f"""
* {{ font-family: "JetBrains Mono", "Cascadia Mono", "DejaVu Sans Mono", monospace; font-size: 14px; }}
QMainWindow, QWidget#root, QDialog {{ background: {c['bg']}; }}
QWidget {{ color: {c['text']}; }}
QLabel {{ background: transparent; }}
QToolTip {{ background: {c['card']}; color: {c['text']}; border: 1px solid {c['border']}; padding: 4px 6px; }}
QMessageBox {{ background: {c['card']}; }}

/* ---- application shell ---- */
QFrame#appHeader {{ background: {c['bg']}; border: 0; border-bottom: 1px solid {c['border']}; }}
QFrame#sidebar {{ background: {c['panel']}; border-right: 1px solid {c['border']}; }}
QLabel#brand {{ font-size: 20px; font-weight: 700; }}
QLabel#brandVer {{ font-size: 11px; color: {c['muted']}; }}
QPushButton#nav {{ text-align: left; padding: 14px 13px; border: none; border-left: 3px solid transparent;
                   background: transparent; color: {c['text']}; font-weight: 600; }}
QPushButton#nav:hover {{ background: {c['hover']}; color: {c['accent_ink']}; }}
QPushButton#nav:focus {{ border-bottom: 1px solid {c['accent']}; }}
QPushButton#nav:checked {{ background: {c['accent_soft']}; color: {c['accent_ink']}; border-left-color: {c['accent']}; }}

/* ---- text ---- */
QLabel#h1 {{ font-size: 28px; font-weight: 750; }}
QLabel#h2 {{ font-size: 15px; font-weight: 700; }}
QLabel#subtitle {{ color: {c['muted']}; font-size: 13px; }}
QLabel#muted {{ color: {c['muted']}; font-size: 12px; font-weight: 600; }}
QLabel#helper {{ color: {c['muted']}; font-size: 11px; }}
QLabel#sectionTitle {{ font-size: 14px; font-weight: 700; }}
QLabel#bannerTitle {{ font-size: 17px; font-weight: 750; }}
QLabel#kvValue {{ font-size: 14px; font-weight: 650; }}

/* ---- cards / banners / pills ---- */
QFrame#card {{ background: {c['card']}; border: 1px solid {c['border']}; border-radius: 0; }}
QFrame#hline {{ background: {c['border']}; max-height: 1px; min-height: 1px; border: none; }}
QFrame#banner {{ border-radius: 0; border: none; background: {c['card2']}; }}
QFrame#banner[tone="ok"] {{ background: {c['accent_soft']}; }}
QFrame#banner[tone="warn"] {{ background: {c['warn_soft']}; }}
QFrame#banner[tone="fail"] {{ background: {c['danger_soft']}; }}
QLabel#bannerTitle[tone="ok"] {{ color: {c['accent_ink']}; }}
QLabel#bannerTitle[tone="warn"] {{ color: {c['warn']}; }}
QLabel#bannerTitle[tone="fail"] {{ color: {c['danger']}; }}
QLabel#pill {{ background: {c['card2']}; color: {c['muted']}; border-radius: 0; padding: 3px 9px; font-size: 11px; font-weight: 700; }}
QLabel#pill[tone="ok"] {{ background: {c['accent_soft']}; color: {c['accent_ink']}; }}
QLabel#pill[tone="run"] {{ background: {c['accent']}; color: {c['accent_text']}; }}
QLabel#pill[tone="warn"] {{ background: {c['warn_soft']}; color: {c['warn']}; }}
QLabel#pill[tone="fail"] {{ background: {c['danger_soft']}; color: {c['danger']}; }}

/* ---- steps ---- */
QFrame#stepRow {{ border: none; border-bottom: 1px solid {c['border']}; background: transparent; }}
QLabel#stepMark {{ border-radius: 0; background: {c['card2']}; color: {c['muted']}; font-size: 11px; font-weight: 800;
                   border: 1px solid {c['border']}; }}
QLabel#stepMark[state="run"] {{ background: {c['accent']}; color: {c['accent_text']}; border: none; }}
QLabel#stepMark[state="done"] {{ background: {c['accent_soft']}; color: {c['accent']}; border: none; }}
QLabel#stepMark[state="fail"] {{ background: {c['danger_soft']}; color: {c['danger']}; border: none; }}
QLabel#stepName {{ font-weight: 600; color: {c['muted']}; }}
QLabel#stepName[state="run"], QLabel#stepName[state="done"], QLabel#stepName[state="fail"] {{ color: {c['text']}; }}
QLabel#stepSub {{ color: {c['muted']}; font-size: 11px; }}
QLabel#stepTime {{ color: {c['muted']}; font-size: 11px; }}
QProgressBar#progress {{ background: {c['card2']}; border: none; border-radius: 3px; min-height: 6px; max-height: 6px; }}
QProgressBar#progress::chunk {{ background: {c['accent']}; border-radius: 3px; }}

/* ---- inputs ---- */
QLineEdit, QPlainTextEdit, QComboBox, QListWidget, QTableWidget {{ background: {c['input']}; border: 1px solid {c['border']};
        border-radius: 0; padding: 8px 10px; selection-background-color: {c['accent']}; selection-color: {c['accent_text']}; }}
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus {{ border: 1px solid {c['accent']}; }}
QLineEdit:disabled, QComboBox:disabled {{ color: {c['muted']}; }}
QComboBox {{ padding: 7px 10px; }}
QComboBox QAbstractItemView {{ background: {c['card']}; border: 1px solid {c['border']}; padding: 4px;
        selection-background-color: {c['accent_soft']}; selection-color: {c['accent_ink']}; outline: none; }}
QCheckBox {{ spacing: 9px; }}

/* ---- buttons ---- */
QPushButton {{ background: {c['card']}; border: 1px solid {c['border']}; border-radius: 0; padding: 8px 16px; font-weight: 600; }}
QPushButton:hover {{ border-color: {c['accent']}; background: {c['hover']}; }}
QPushButton:disabled {{ color: {c['muted']}; background: {c['card2']}; border-color: {c['border']}; }}
QPushButton#primary {{ background: {c['accent']}; color: {c['accent_text']}; border: none; font-weight: 750; padding: 10px 26px; }}
QPushButton#primary:hover {{ background: {c['accent']}; }}
QPushButton#primary:disabled {{ background: {c['border']}; color: {c['muted']}; }}
QPushButton#danger {{ color: {c['danger']}; border-color: {c['danger']}; background: transparent; }}
QPushButton#danger:hover {{ background: {c['danger_soft']}; }}
QPushButton#danger:disabled {{ color: {c['muted']}; border-color: {c['border']}; background: transparent; }}
QPushButton#link {{ border: none; background: transparent; color: {c['accent']}; padding: 4px 0; text-align: left; font-weight: 650; }}
QPushButton#link:hover {{ background: transparent; color: {c['accent_ink']}; }}
QPushButton#tile {{ text-align: left; padding: 0; border-radius: 0; background: {c['card']}; }}
QPushButton#tile:hover {{ border-color: {c['accent']}; background: {c['hover']}; }}
QPushButton#tile:disabled {{ background: {c['card2']}; }}
QLabel#tileTitle {{ font-size: 14px; font-weight: 700; }}
QLabel#tileDesc {{ color: {c['muted']}; font-size: 12px; }}
QPushButton#tile:disabled QLabel {{ color: {c['muted']}; }}

/* ---- log / table / scroll ---- */
QPlainTextEdit#log {{ font-family: "JetBrains Mono", "Cascadia Mono", "DejaVu Sans Mono", monospace; font-size: 12px; color: {c['muted']}; }}
QTableWidget {{ padding: 4px; gridline-color: {c['border']}; alternate-background-color: {c['card2']}; }}
QTableWidget::item {{ padding: 8px 6px; border: none; }}
QTableWidget::item:selected {{ background: {c['accent_soft']}; color: {c['accent_ink']}; }}
QHeaderView::section {{ background: transparent; border: none; border-bottom: 1px solid {c['border']}; padding: 8px 6px;
        color: {c['muted']}; font-weight: 700; }}
QScrollArea#flat {{ background: transparent; border: none; }}
QScrollArea#flat > QWidget > QWidget {{ background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {c['border']}; border-radius: 4px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: {c['muted']}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar:horizontal {{ height: 0; }}
"""
