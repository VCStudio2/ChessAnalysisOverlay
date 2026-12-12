"""Спільні функції ознак силуету фігури (використовуються і у vision.py, і у tools/make_shapes.py)."""
import numpy as np
import cv2

TYPES = "PNBRQK"


def fill_silhouette(mask):
    """Замикає контур і заповнює його: біла фігура з тонким контуром теж стає суцільною плямою."""
    m = mask.astype(np.uint8) * 255
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    cnts, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    out = np.zeros_like(m)
    if cnts:
        big = max(cv2.contourArea(c) for c in cnts)
        for c in cnts:
            if cv2.contourArea(c) >= 0.15 * big:
                cv2.drawContours(out, [c], -1, 255, -1)
    return out > 0


def bbox_height_frac(filled):
    ys = np.nonzero(filled.any(axis=1))[0]
    return 0.0 if len(ys) == 0 else (ys[-1] - ys[0] + 1) / filled.shape[0]


def shape_feature(filled):
    ys, xs = np.nonzero(filled)
    if len(ys) < 20:
        return None
    y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    crop = filled[y0:y1, x0:x1].astype(np.float32)
    h, w = crop.shape
    g = cv2.resize(crop, (14, 14), interpolation=cv2.INTER_AREA).flatten()
    return np.concatenate([g, [2.0 * w / h, 3.0 * h / filled.shape[0]]]).astype(np.float32)
