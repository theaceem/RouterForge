"""One-page PDF for the client: network name, password, QR code to join Wi-Fi. Needs `reportlab`."""
from __future__ import annotations

import os
import sys
from pathlib import Path

TEXT = {
    "en": {"title": "Your Wi-Fi network", "ssid": "Network name", "pw": "Password",
           "scan": "Point your phone camera at the code to connect.",
           "tips": ["Keep this page in a safe place.", "Everything is already configured - just connect your devices.",
                    "If something stops working, restart the router (unplug for 10 seconds) and call us."]},
    "ru": {"title": "Ваша сеть Wi-Fi", "ssid": "Название сети", "pw": "Пароль",
           "scan": "Наведите камеру телефона на код, чтобы подключиться.",
           "tips": ["Храните эту страницу в надёжном месте.", "Всё уже настроено - просто подключите устройства.",
                    "Если что-то перестало работать, перезагрузите роутер (выключите на 10 секунд) и свяжитесь с нами."]},
}

FONT_CANDIDATES = [
    "C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/segoeui.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/dejavu/DejaVuSans.ttf",
    "/Library/Fonts/Arial.ttf", "/System/Library/Fonts/Supplemental/Arial.ttf",
]
BOLD_CANDIDATES = [
    "C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/segoeuib.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
    "/Library/Fonts/Arial Bold.ttf", "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
]


def wifi_qr_payload(ssid: str, password: str) -> str:
    esc = lambda s: "".join("\\" + c if c in '\\;,:"' else c for c in s)
    return f"WIFI:T:WPA;S:{esc(ssid)};P:{esc(password)};;"


def _font(cands):
    return next((p for p in cands if os.path.isfile(p)), None)


def make_handout(path, ssid: str, password: str, lang: str = "en", brand: str = "", contact: str = "") -> Path:
    from reportlab.graphics import renderPDF
    from reportlab.graphics.barcode.qr import QrCodeWidget
    from reportlab.graphics.shapes import Drawing
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen import canvas

    regular, bold = _font(FONT_CANDIDATES), _font(BOLD_CANDIDATES)
    if not regular:
        raise RuntimeError("no TrueType font with Cyrillic found for the PDF")
    pdfmetrics.registerFont(TTFont("RF", regular))
    pdfmetrics.registerFont(TTFont("RF-B", bold or regular))
    tx = TEXT.get(lang, TEXT["en"])
    w, h = A4
    c = canvas.Canvas(str(path), pagesize=A4)
    y = h - 90
    if brand:
        c.setFont("RF-B", 14)
        c.drawString(60, h - 50, brand)
    c.setFont("RF-B", 26)
    c.drawString(60, y, tx["title"])
    y -= 60
    for label, value in ((tx["ssid"], ssid), (tx["pw"], password)):
        c.setFont("RF", 12)
        c.setFillGray(0.4)
        c.drawString(60, y, label)
        c.setFillGray(0)
        c.setFont("RF-B", 20)
        c.drawString(60, y - 26, value)
        y -= 70
    qr = QrCodeWidget(wifi_qr_payload(ssid, password))
    x0, y0, x1, y1 = qr.getBounds()
    size = 220
    d = Drawing(size, size, transform=[size / (x1 - x0), 0, 0, size / (y1 - y0), 0, 0])
    d.add(qr)
    renderPDF.draw(d, c, 60, y - size + 10)
    c.setFont("RF", 11)
    c.drawString(60, y - size - 12, tx["scan"])
    y -= size + 60
    c.setFont("RF", 11)
    for tip in tx["tips"]:
        c.drawString(60, y, "• " + tip)
        y -= 18
    if contact:
        c.setFont("RF-B", 11)
        c.drawString(60, 60, contact)
    c.showPage()
    c.save()
    return Path(path)
