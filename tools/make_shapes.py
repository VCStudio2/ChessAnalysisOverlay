"""Генерує shapes.npz — навчальні силуети фігур зі шрифтових гліфів ♔♕♖♗♘♙ ♚♛♜♝♞♟.

Запуск:  py tools/make_shapes.py [шрифт1.ttf шрифт2.ttf ...]
Без аргументів пробує типові шрифти Windows/Linux. Потрібен Pillow (pip install pillow).
"""
import os
import sys
import numpy as np
import cv2
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from shapefeat import fill_silhouette, shape_feature, TYPES

INNER = 54
SOLID = {"K": "\u265a", "Q": "\u265b", "R": "\u265c", "B": "\u265d", "N": "\u265e", "P": "\u265f"}
OUTLINE = {"K": "\u2654", "Q": "\u2655", "R": "\u2656", "B": "\u2657", "N": "\u2658", "P": "\u2659"}
DEFAULT_FONTS = [
    r"C:\Windows\Fonts\seguisym.ttf", r"C:\Windows\Fonts\DejaVuSans.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/freefont/FreeMono.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSerif.ttf",
    "/usr/share/fonts/opentype/unifont/unifont.otf",
]


def render(font_path, ch, size):
    f = ImageFont.truetype(font_path, size)
    im = Image.new("L", (size * 2, size * 2), 0)
    d = ImageDraw.Draw(im)
    d.text((size // 2, size // 2), ch, font=f, fill=255)
    a = np.array(im)
    ys, xs = np.nonzero(a > 127)
    if len(ys) == 0:
        return None
    return a[ys.min():ys.max() + 1, xs.min():xs.max() + 1]


def sample(glyph, king_h, rng):
    """Кладе гліф у клітинку INNERxINNER, низ біля нижнього краю, з випадковою аугментацією."""
    scale = INNER * 0.84 / king_h * rng.uniform(0.85, 1.15)
    sx, sy = scale * rng.uniform(0.9, 1.1), scale
    if rng.random() < 0.5:
        glyph = glyph[:, ::-1]
    h, w = glyph.shape
    nh, nw = max(4, int(h * sy)), max(4, int(w * sx))
    g = cv2.resize(glyph, (nw, nh), interpolation=cv2.INTER_AREA)
    canvas = np.zeros((INNER, INNER), np.uint8)
    nw, nh = min(nw, INNER), min(nh, INNER)
    g = g[:nh, :nw]
    bottom = int(INNER * rng.uniform(0.90, 0.97))
    y0 = max(0, bottom - nh)
    x0 = max(0, (INNER - nw) // 2 + int(rng.integers(-2, 3)))
    canvas[y0:y0 + nh, x0:x0 + nw] = g[:INNER - y0, :INNER - x0]
    m = canvas > 127
    k = rng.integers(0, 3)
    if k == 1:
        m = cv2.dilate(m.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    elif k == 2:
        m = cv2.erode(m.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    return shape_feature(fill_silhouette(m))


def build(fonts, per_class, rng):
    X, y = [], []
    for fp in fonts:
        kh = render(fp, SOLID["K"], 200)
        if kh is None:
            continue
        king_h = kh.shape[0] / 200 * 200  # висота короля при розмірі 200
        for t, name in enumerate(TYPES):
            for table in (SOLID, OUTLINE):
                g = render(fp, table[name], 200)
                if g is None:
                    continue
                for _ in range(per_class):
                    f = sample(g, king_h, rng)
                    if f is not None:
                        X.append(f)
                        y.append(t)
    return np.array(X, np.float32), np.array(y, np.int8)


if __name__ == "__main__":
    fonts = [p for p in (sys.argv[1:] or DEFAULT_FONTS) if os.path.isfile(p)]
    if not fonts:
        sys.exit("Не знайдено жодного шрифту з шаховими гліфами.")
    X, y = build(fonts, 120, np.random.default_rng(1))
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "shapes.npz")
    np.savez_compressed(out, X=X, y=y)
    print("fonts:", fonts, "samples:", len(X))
