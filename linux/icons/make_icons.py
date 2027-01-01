"""Draws the SharpManager Reloaded icon: a small pocket computer with a data transfer badge.

Run:  python3 icons/make_icons.py   (needs Pillow)
"""
from pathlib import Path

from PIL import Image, ImageDraw

SIZE = 1024          # drawn large and scaled down for smooth edges
HERE = Path(__file__).parent


def draw():
    image = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    d = ImageDraw.Draw(image)
    # soft shadow
    d.rounded_rectangle((90, 190, 934, 850), radius=90, fill=(0, 0, 0, 60))
    # body: landscape pocket computer
    d.rounded_rectangle((70, 150, 914, 800), radius=100, fill=(46, 52, 64, 255), outline=(25, 28, 36, 255), width=10)
    d.rounded_rectangle((90, 170, 894, 780), radius=85, outline=(76, 86, 106, 255), width=8)
    # LCD
    d.rounded_rectangle((150, 215, 834, 395), radius=34, fill=(150, 183, 130, 255), outline=(20, 24, 20, 255), width=8)
    for i, width in enumerate((470, 330)):               # two lines of "text"
        y = 262 + i * 62
        d.rounded_rectangle((190, y, 190 + width, y + 30), radius=12, fill=(48, 68, 44, 255))
    # keys: three rows
    colors = [(210, 214, 222, 255)] * 5
    for row in range(3):
        for col in range(8):
            x = 150 + col * 86
            y = 440 + row * 105
            fill = (222, 120, 70, 255) if (row == 2 and col == 7) else (210, 214, 222, 255)
            d.rounded_rectangle((x, y, x + 66, y + 70), radius=18, fill=fill, outline=(120, 126, 140, 255), width=5)
    # transfer badge: blue circle with two opposite arrows
    cx, cy, r = 800, 760, 190
    d.ellipse((cx - r - 12, cy - r - 12, cx + r + 12, cy + r + 12), fill=(255, 255, 255, 255))
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(32, 118, 210, 255))
    white = (255, 255, 255, 255)
    # upper arrow points right, lower arrow points left
    d.rectangle((cx - 110, cy - 72, cx + 40, cy - 40), fill=white)
    d.polygon([(cx + 30, cy - 120), (cx + 110, cy - 56), (cx + 30, cy + 8)], fill=white)
    d.rectangle((cx - 40, cy + 40, cx + 110, cy + 72), fill=white)
    d.polygon([(cx - 30, cy - 8), (cx - 110, cy + 56), (cx - 30, cy + 120)], fill=white)
    return image


def main():
    image = draw()
    for size in (256, 128, 64, 48, 32):
        image.resize((size, size), Image.LANCZOS).save(HERE / f"sharpmanager-{size}.png")
    print("icons written to", HERE)


if __name__ == "__main__":
    main()
