"""Regenerate the checked-in Windows icon; requires Pillow."""
from pathlib import Path

from PIL import Image, ImageDraw


SIZES = (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)
SCALE = 16


def scaled(values):
    return tuple(round(value * SCALE) for value in values)


def build_icon(path):
    # Match the application's orange tile, hexagon and Wi-Fi mark.
    image = Image.new("RGBA", (36 * SCALE, 36 * SCALE))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle(scaled((1, 1, 35, 35)), radius=10 * SCALE, fill="#ff7900")
    ink = "#151515"
    width = round(2.35 * SCALE)
    outline = [(18, 6.5), (28, 12.3), (28, 23.7), (18, 29.5), (8, 23.7), (8, 12.3), (18, 6.5)]
    draw.line([scaled(point) for point in outline], fill=ink, width=width, joint="curve")
    for radius in (4.5, 8.5):
        draw.arc(scaled((18 - radius, 22 - radius, 18 + radius, 22 + radius)),
                 230, 310, fill=ink, width=width)
    draw.ellipse(scaled((16.7, 20.7, 19.3, 23.3)), fill=ink)
    image.save(path, format="ICO", sizes=[(size, size) for size in SIZES])


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    build_icon(root / "src/routerforge/data/routerforge.ico")
