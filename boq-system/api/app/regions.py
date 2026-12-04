"""Room region detection on the page raster: wall mask + flood fill from a seed point.

Works for both vector PDFs (rendered) and scanned images. Text is masked out using the word boxes
so labels don't block the fill. Door openings are bridged by progressively dilating the wall mask
until the filled area stops "leaking" into neighbouring spaces.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

# dilation radii in page points (doors up to ~1.2 m at 1:100 / 0.6 m at 1:50 get bridged)
DILATE_STEPS_PT = (0, 0.7, 1.5, 2.5, 4, 6, 9, 13, 17, 22)


@dataclass
class Region:
    polygon: list[list[float]]   # page units
    area_units: float            # net area (holes such as columns/shafts excluded), page units^2
    perimeter_units: float       # outer boundary length, page units
    bbox_units: tuple[float, float, float, float]
    dilation: int
    touches_border: bool


@lru_cache(maxsize=8)
def _wall_mask(img_path: str, mtime: float, words_key: tuple, px_per_unit: float) -> np.ndarray:
    img = cv2.imread(img_path, cv2.IMREAD_GRAYSCALE)
    if img is None:
        raise FileNotFoundError(img_path)
    # adaptive-ish threshold: anything clearly darker than paper is ink
    otsu_val, _ = cv2.threshold(img, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    thr = max(min(otsu_val, 215), 120)
    ink = (img < thr).astype(np.uint8) * 255
    # erase text (labels inside rooms would otherwise block the fill) — but only glyph-sized ink:
    # strokes that extend well beyond the word box (walls a label overlaps) are kept.
    if words_key:
        text = np.zeros_like(ink)
        hs = []
        for x0, y0, x1, y1 in words_key:
            a0, b0 = max(int(x0 * px_per_unit) - 1, 0), max(int(y0 * px_per_unit) - 1, 0)
            a1, b1 = int(x1 * px_per_unit) + 2, int(y1 * px_per_unit) + 2
            text[b0:b1, a0:a1] = 255
            hs.append(b1 - b0)
        th = float(np.median(hs)) if hs else 10.0
        n, lab, stats, _ = cv2.connectedComponentsWithStats((ink > 0).astype(np.uint8), connectivity=8)
        big = (stats[:, cv2.CC_STAT_WIDTH] > 4 * th) | (stats[:, cv2.CC_STAT_HEIGHT] > 2.5 * th)
        big[0] = True
        keep = big[lab]
        ink[(text > 0) & ~keep] = 0
    return ink


def wall_mask(img_path: Path, words: list, px_per_unit: float) -> np.ndarray:
    key = tuple(tuple(w[:4]) for w in words)
    return _wall_mask(str(img_path), img_path.stat().st_mtime, key, px_per_unit)


class MaskSet:
    """Wall mask plus lazily computed variants: dilated (door bridging) and de-hatched (thin lines removed)."""

    def __init__(self, mask: np.ndarray, px_per_unit: float):
        self.base = mask
        self.ppu = px_per_unit
        self._cache: dict = {}

    def get(self, variant: str, dil_px: int) -> np.ndarray:
        key = (variant, dil_px)
        if key not in self._cache:
            if variant == "base" and dil_px == 0:
                m = self.base
            elif variant == "open" and dil_px == 0:
                k = max(2, int(round(self.ppu * 0.9)))  # strokes thinner than ~0.9 pt are hatch / tile grid
                m = cv2.morphologyEx(self.base, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (k, k)))
            else:
                src = self.get(variant, 0)
                m = cv2.dilate(src, cv2.getStructuringElement(cv2.MORPH_RECT, (2 * dil_px + 1, 2 * dil_px + 1)))
            self._cache[key] = m
        return self._cache[key]

    def steps(self) -> list[int]:
        return sorted({int(round(d * self.ppu)) for d in DILATE_STEPS_PT})


def _fill(ms: MaskSet, variant: str, seed: tuple[int, int], dil: int) -> np.ndarray | None:
    mask = ms.get(variant, 0)
    m = ms.get(variant, dil)
    h, w = m.shape
    sx, sy = seed
    if m[sy, sx] != 0:
        # seed landed on ink (glyph remnant / hatch / dilation band): nearest free pixel
        found = False
        for r in range(2, 30 + dil, 2):
            y0, x0 = max(sy - r, 0), max(sx - r, 0)
            ys, xs = np.nonzero(m[y0:sy + r + 1, x0:sx + r + 1] == 0)
            if len(xs):
                i = int(np.argmin((ys + y0 - sy) ** 2 + (xs + x0 - sx) ** 2))
                sx, sy = x0 + int(xs[i]), y0 + int(ys[i])
                found = True
                break
        if not found:
            return None
    ff = np.zeros((h + 2, w + 2), np.uint8)
    ff[1:-1, 1:-1] = (m > 0).astype(np.uint8)
    cv2.floodFill(np.zeros((h, w), np.uint8), ff, (sx, sy), 1, flags=4 | (2 << 8) | cv2.FLOODFILL_MASK_ONLY)
    region = (ff[1:-1, 1:-1] == 2).astype(np.uint8)
    if dil > 0:
        # grow back over the dilation band, but never into real ink, and stay connected to the seed
        k = cv2.getStructuringElement(cv2.MORPH_RECT, (2 * dil + 1, 2 * dil + 1))
        region = cv2.dilate(region, k) & (mask == 0).astype(np.uint8)
        n, lab = cv2.connectedComponents(region, connectivity=4)
        if n > 2:
            lv = lab[sy, sx]
            if lv == 0:
                vals, counts = np.unique(lab[lab > 0], return_counts=True)
                lv = vals[np.argmax(counts)]
            region = (lab == lv).astype(np.uint8)
    return region


def _to_region(region: np.ndarray, px_per_unit: float, dil: int) -> Region | None:
    contours, hier = cv2.findContours(region, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None
    c = max(contours, key=cv2.contourArea)
    eps = max(1.5, 0.004 * cv2.arcLength(c, True))
    approx = cv2.approxPolyDP(c, eps, True).reshape(-1, 2)
    if len(approx) < 3:
        return None
    s = 1.0 / px_per_unit
    poly = [[round(float(x) * s, 2), round(float(y) * s, 2)] for x, y in approx]
    area_px = float(region.sum())
    per_px = float(cv2.arcLength(approx.reshape(-1, 1, 2), True))
    x, y, w, h = cv2.boundingRect(c)
    H, W = region.shape
    touches = x <= 1 or y <= 1 or x + w >= W - 1 or y + h >= H - 1
    return Region(poly, area_px * s * s, per_px * s, (x * s, y * s, (x + w) * s, (y + h) * s), dil, touches)


def detect_region(ms: MaskSet, seed_units: tuple[float, float], expected_area_units: float | None = None,
                  min_area_units: float | None = None, max_area_frac: float = 0.25) -> Region | None:
    """Flood-fill the room containing seed.

    Candidates = {plain mask, mask without thin hatch lines} x {increasing dilations that bridge door
    gaps}. A candidate 'leaks' when it touches the sheet border or exceeds max_area_frac of the sheet.
    With an expected area (from a 'BATH 1800x2000' label) the closest candidate wins. Otherwise the
    smallest *stable* candidate wins (area barely changes at the next dilation step): leaks through a
    door collapse once the gap is bridged, after which the room itself stays stable.
    """
    px = ms.ppu
    H, W = ms.base.shape
    sx = int(min(max(seed_units[0] * px, 0), W - 1))
    sy = int(min(max(seed_units[1] * px, 0), H - 1))
    total = float(H * W)
    min_px = max(50.0, (min_area_units or 0) * px * px)

    def ok(reg: np.ndarray, a: float) -> bool:
        return min_px <= a <= total * max_area_frac and not (reg[[0, -1], :].any() or reg[:, [0, -1]].any())

    best: tuple | None = None
    for variant in ("base", "open"):
        series = []
        for dil in ms.steps():
            reg = _fill(ms, variant, (sx, sy), dil)
            if reg is None:
                series.append((dil, None, 0.0))
                continue
            series.append((dil, reg, float(reg.sum())))
        good = [(i, d, r, a) for i, (d, r, a) in enumerate(series) if r is not None and ok(r, a)]
        if not good:
            continue
        if expected_area_units:
            exp_px = expected_area_units * px * px
            i, d, r, a = min(good, key=lambda t: abs(np.log(t[3] / exp_px)))
            err = abs(np.log(a / exp_px))
            if best is None or err < best[0]:
                best = (err, r, d)
            continue
        stable = []
        for i, d, r, a in good:
            nxt = series[i + 1][2] if i + 1 < len(series) else a
            if nxt >= 0.85 * a:
                stable.append((a, d, r))
        if stable:
            a, d, r = min(stable, key=lambda t: t[0])
            return _to_region(r, px, d)
    if best is not None:
        return _to_region(best[1], px, best[2])
    return None


def polygon_area(poly: list[list[float]]) -> float:
    n = len(poly)
    if n < 3:
        return 0.0
    s = 0.0
    for i in range(n):
        x0, y0 = poly[i]
        x1, y1 = poly[(i + 1) % n]
        s += x0 * y1 - x1 * y0
    return abs(s) / 2.0


def polygon_perimeter(poly: list[list[float]]) -> float:
    n = len(poly)
    if n < 2:
        return 0.0
    return sum(((poly[i][0] - poly[(i + 1) % n][0]) ** 2 + (poly[i][1] - poly[(i + 1) % n][1]) ** 2) ** 0.5
               for i in range(n))


def point_in_polygon(pt: tuple[float, float], poly: list[list[float]]) -> bool:
    x, y = pt
    inside = False
    n = len(poly)
    for i in range(n):
        x0, y0 = poly[i]
        x1, y1 = poly[(i + 1) % n]
        if (y0 > y) != (y1 > y):
            xi = x0 + (y - y0) * (x1 - x0) / (y1 - y0)
            if x < xi:
                inside = not inside
    return inside


def rect_polygon(cx: float, cy: float, w: float, h: float) -> list[list[float]]:
    return [[cx - w / 2, cy - h / 2], [cx + w / 2, cy - h / 2], [cx + w / 2, cy + h / 2], [cx - w / 2, cy + h / 2]]
