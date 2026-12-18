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

CHROMA_MIN = 70          # max-min of R,G,B above this is a coloured (annotation) stroke
THIN_COLOUR_PT = 2.0     # coloured strokes thinner than this (page points) are dropped from the wall mask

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


@lru_cache(maxsize=12)
def _wall_mask(img_path: str, mtime: float, words_key: tuple, px_per_unit: float,
               drop_colour: bool = False) -> np.ndarray:
    color = cv2.imread(img_path, cv2.IMREAD_COLOR)
    if color is None:
        raise FileNotFoundError(img_path)
    img = cv2.cvtColor(color, cv2.COLOR_BGR2GRAY)
    # adaptive-ish threshold: anything clearly darker than paper is ink
    otsu_val, _ = cv2.threshold(img, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    thr = max(min(otsu_val, 215), 120)
    ink = (img < thr).astype(np.uint8) * 255
    # drop_colour: thin saturated-colour strokes are usually annotation (dimension lines, grids, section
    # lines, finish tags); thick coloured fills are kept. Without it, rooms on sets with coloured dimensions
    # stop at the dimension lines drawn inside them (RC5 check on project 2709). Some sets draw a wall face
    # as a coloured boundary line, so detection tries both masks per room (detect.py).
    c16 = color.astype(np.int16)
    chroma = ((c16.max(axis=2) - c16.min(axis=2)) > CHROMA_MIN).astype(np.uint8)
    if drop_colour and chroma.any():
        k = max(3, int(round(THIN_COLOUR_PT * px_per_unit)))
        thick = cv2.morphologyEx(chroma, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (k, k)))
        ink[(chroma > 0) & (thick == 0)] = 0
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
    # drop glyph-sized thin blobs (outlined / scanned text, tags, ticks, hatch fragments). Solid small
    # blobs (columns, wall stubs between windows) are kept.
    lim = 5.0 * px_per_unit
    n, lab, stats, _ = cv2.connectedComponentsWithStats((ink > 0).astype(np.uint8), connectivity=8)
    w, h, a = stats[:, cv2.CC_STAT_WIDTH], stats[:, cv2.CC_STAT_HEIGHT], stats[:, cv2.CC_STAT_AREA]
    small = (np.maximum(w, h) < lim) & (a < 0.45 * w * h)
    small[0] = False
    ink[small[lab]] = 0
    return ink


def wall_mask(img_path: Path, words: list, px_per_unit: float, drop_colour: bool = False) -> np.ndarray:
    key = tuple(tuple(w[:4]) for w in words)
    return _wall_mask(str(img_path), img_path.stat().st_mtime, key, px_per_unit, drop_colour)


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

    def tree(self, variant: str, dil_px: int) -> dict:
        """Containment tree of the (dilated) ink: ink outlines and the enclosed holes (rooms, furniture
        interiors, ...). RETR_TREE alternates ink (even depth) and holes (odd depth)."""
        key = ("tree", variant, dil_px)
        if key not in self._cache:
            m = self.get(variant, dil_px)
            contours, hier = cv2.findContours((m > 0).astype(np.uint8), cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)
            hier = hier[0] if hier is not None else np.zeros((0, 4), int)
            n = len(contours)
            depth = np.zeros(n, int)
            for i in range(n):
                d, p = 0, hier[i][3]
                while p != -1:
                    d += 1
                    p = hier[p][3]
                depth[i] = d
            rects = np.array([cv2.boundingRect(c) for c in contours]).reshape(-1, 4)
            self._cache[key] = {"contours": contours, "hier": hier, "depth": depth, "rects": rects}
        return self._cache[key]


def _to_region(region: np.ndarray, px_per_unit: float, dil: int, offset: tuple = (0, 0),
               shape: tuple | None = None) -> Region | None:
    contours, hier = cv2.findContours(region, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None
    c = max(contours, key=cv2.contourArea)
    eps = max(1.5, 0.004 * cv2.arcLength(c, True))
    approx = cv2.approxPolyDP(c, eps, True).reshape(-1, 2)
    if len(approx) < 3:
        return None
    s = 1.0 / px_per_unit
    ox, oy = offset
    poly = [[round(float(x + ox) * s, 2), round(float(y + oy) * s, 2)] for x, y in approx]
    area_px = float(region.sum())
    per_px = float(cv2.arcLength(approx.reshape(-1, 1, 2), True))
    x, y, w, h = cv2.boundingRect(c)
    x, y = x + ox, y + oy
    H, W = shape or region.shape
    touches = x <= 1 or y <= 1 or x + w >= W - 1 or y + h >= H - 1
    return Region(poly, area_px * s * s, per_px * s, (x * s, y * s, (x + w) * s, (y + h) * s), dil, touches)


def _deepest_hole(t: dict, sx: int, sy: int) -> int:
    rects, depth = t["rects"], t["depth"]
    if not len(rects):
        return -1
    inside = (rects[:, 0] <= sx) & (sx < rects[:, 0] + rects[:, 2]) & (rects[:, 1] <= sy) & \
             (sy < rects[:, 1] + rects[:, 3]) & (depth % 2 == 1)
    best, best_area = -1, None
    for i in np.nonzero(inside)[0]:
        if cv2.pointPolygonTest(t["contours"][i], (float(sx), float(sy)), False) >= 0:
            a = rects[i][2] * rects[i][3]
            if best_area is None or a < best_area:
                best, best_area = int(i), a
    return best


def _hole_chain(t: dict, h: int, sheet_area: float) -> list[tuple[int, bool]]:
    """Holes from the seed outwards: [(hole, looks_like_room)].

    A hole is a room when the ink around it is the wall network: either much bigger than the hole, or
    lying on the open sheet (not inside another enclosed space). Otherwise it is the inside of furniture
    or a fixture (a table, a shower cubicle) sitting in a room, and the room is further out."""
    out = []
    hier, rects = t["hier"], t["rects"]
    while h != -1:
        ink = hier[h][3]
        if ink == -1:
            break
        hb = rects[h][2] * rects[h][3]
        ib = rects[ink][2] * rects[ink][3]
        outer = hier[ink][3]
        on_sheet = outer == -1 or rects[outer][2] * rects[outer][3] > 0.25 * sheet_area
        out.append((h, ib >= 3.0 * hb or on_sheet))
        h = outer
    return out


def _hole_region(ms: MaskSet, variant: str, t: dict, h: int, dil: int) -> tuple[np.ndarray, tuple, float]:
    """Filled room mask (crop) grown back by the dilation, minus solid islands (columns / shafts).
    Furniture outlines inside the room do not reduce the floor area."""
    H, W = ms.base.shape
    x, y, w, hh = t["rects"][h]
    pad = dil + 3
    x0, y0 = max(x - pad, 0), max(y - pad, 0)
    x1, y1 = min(x + w + pad, W), min(y + hh + pad, H)
    crop = np.zeros((y1 - y0, x1 - x0), np.uint8)
    cv2.drawContours(crop, t["contours"], h, 1, thickness=cv2.FILLED, offset=(-x0, -y0))
    if dil > 0:
        crop = cv2.dilate(crop, cv2.getStructuringElement(cv2.MORPH_RECT, (2 * dil + 1, 2 * dil + 1)))
    base = ms.get(variant, 0)[y0:y1, x0:x1] > 0
    # straighten notches made by fixtures drawn against walls (shower trays, worktops, sofas): fill to the
    # bounding rectangle when what's missing is light linework rather than solid wall / column
    pts = cv2.findNonZero(crop)
    if pts is not None:
        rx, ry, rw, rh = cv2.boundingRect(pts)
        rect = np.zeros_like(crop)
        rect[ry:ry + rh, rx:rx + rw] = 1
        notch = (rect > 0) & (crop == 0)
        if crop.sum() >= 0.8 * rect.sum() and notch.any():
            if base[notch].mean() < 0.35:
                crop = rect
    deduct = 0.0
    # solid islands fully inside the room = columns / shafts (net areas deduct them)
    n, lab, stats, _ = cv2.connectedComponentsWithStats((base & (crop > 0)).astype(np.uint8), connectivity=8)
    for i in range(1, n):
        cx, cy, cw, ch, ca = stats[i]
        if cw < 3 or ch < 3 or cx == 0 or cy == 0 or cx + cw >= crop.shape[1] or cy + ch >= crop.shape[0]:
            continue
        if ca >= 0.6 * cw * ch and ca > 25:
            touches_edge = not crop[max(cy - 2, 0):cy + ch + 2, max(cx - 2, 0):cx + cw + 2].all()
            if not touches_edge:
                deduct += float(ca)
    return crop, (x0, y0), deduct


def detect_region(ms: MaskSet, seed_units: tuple[float, float], expected_area_units: float | None = None,
                  min_area_units: float | None = None, max_area_frac: float = 0.25) -> Region | None:
    """Measure the room around seed.

    For each wall-mask variant (plain / thin hatch removed) and each dilation step (bridges door gaps),
    find the innermost enclosed hole under the seed and walk outwards past furniture interiors to the
    room. With an expected area (from a 'BATH 1800x2000' label) the candidate closest to it wins;
    otherwise the smallest stable candidate wins (a leak through a door collapses once the gap is
    bridged, after which the room itself stays stable).
    """
    px = ms.ppu
    H, W = ms.base.shape
    sx = int(min(max(seed_units[0] * px, 0), W - 1))
    sy = int(min(max(seed_units[1] * px, 0), H - 1))
    total = float(H * W)
    min_px = max(50.0, (min_area_units or 0) * px * px)
    exp_px = expected_area_units * px * px if expected_area_units else None

    cands = []  # (variant, dil, step_index, hole, area_px)
    for variant in ("base", "open"):
        steps = ms.steps()
        for si, dil in enumerate(steps):
            t = ms.tree(variant, dil)
            h = _deepest_hole(t, sx, sy)
            if h == -1:
                cands.append((variant, dil, si, None, 0.0, False))
                continue
            chain = _hole_chain(t, h, total)
            chosen = None
            outermost = None
            for hole, roomish in chain:
                x, y, w, hh = t["rects"][hole]
                if x <= 1 or y <= 1 or x + w >= W - 1 or y + hh >= H - 1:
                    break
                a = float(cv2.contourArea(t["contours"][hole]))
                if a > total * max_area_frac:
                    break
                if exp_px:
                    cands.append((variant, dil, si, hole, a, roomish))
                if a >= min_px * 0.5:
                    outermost = (hole, a)
                if roomish and a >= min_px * 0.5 and chosen is None:
                    chosen = (hole, a)
            # a sheet whose only enclosure is the room itself (no wall network around it)
            chosen = chosen or outermost
            if not exp_px:
                cands.append((variant, dil, si, chosen[0] if chosen else None, chosen[1] if chosen else 0.0, True))

    grown: dict = {}

    def area_back(c) -> float:
        """Area of the hole grown back over the dilation band (what the room really measures)."""
        variant, dil, si, hole, a, _ = c
        if hole is None:
            return 0.0
        key = (variant, dil, hole)
        if key not in grown:
            if dil == 0:
                grown[key] = a
            else:
                crop, _, _ = _hole_region(ms, variant, ms.tree(variant, dil), hole, dil)
                grown[key] = float(crop.sum())
        return grown[key]

    def build(c) -> Region | None:
        variant, dil, si, hole, a, _ = c
        t = ms.tree(variant, dil)
        crop, (x0, y0), deduct = _hole_region(ms, variant, t, hole, dil)
        reg = _to_region(crop, px, dil, offset=(x0, y0), shape=(H, W))
        if reg is not None and deduct:
            reg.area_units = max(reg.area_units - deduct / (px * px), 0.0)
        return reg

    valid = [c for c in cands if c[3] is not None and area_back(c) >= min_px]
    if not valid:
        return None
    if exp_px:
        best = min(valid, key=lambda c: (abs(np.log(area_back(c) / exp_px)) + (0 if c[5] else 0.15)))
        return build(best)
    stable = []
    for variant in ("base", "open"):
        series = [c for c in cands if c[0] == variant]
        for i, c in enumerate(series):
            if c[3] is None or area_back(c) < min_px:
                continue
            nxt = series[i + 1] if i + 1 < len(series) else c
            na = area_back(nxt) if nxt[3] is not None else 0.0
            if na >= 0.85 * area_back(c):
                stable.append(c)
    # the plain mask first (stable, then any); the de-hatched mask also loses thin walls, so it is only
    # used when the plain mask found nothing
    for pool in ([c for c in stable if c[0] == "base"], [c for c in valid if c[0] == "base"],
                 [c for c in stable if c[0] == "open"], valid):
        if pool:
            return build(min(pool, key=area_back))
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


def grow_to_walls(reg: Region, walls: np.ndarray, px_per_unit: float, reach_px: int) -> Region | None:
    """Push an outline out over fixtures to the walls behind them (kitchen counters, bulkhead lines, built-in
    units drawn along a wall). The outline grows only over floor free of walls on the walls-only mask, and only in
    pieces closed off by walls within reach: a piece that runs on to
    the reach limit is open ground (a doorway or window) and is dropped. None when nothing was added."""
    H, W = walls.shape
    s = px_per_unit
    x0, y0, x1, y1 = (int(v * s) for v in reg.bbox_units)
    pad = reach_px + 2
    cx0, cy0, cx1, cy1 = max(x0 - pad, 0), max(y0 - pad, 0), min(x1 + pad + 1, W), min(y1 + pad + 1, H)
    if cx1 - cx0 < 3 or cy1 - cy0 < 3:
        return None
    room = np.zeros((cy1 - cy0, cx1 - cx0), np.uint8)
    pts = np.array([[(x * s - cx0, y * s - cy0) for x, y in reg.polygon]], np.int32)
    cv2.fillPoly(room, pts, 1)
    free = ~walls[cy0:cy1, cx0:cx1].astype(bool)
    dist = cv2.distanceTransform((1 - room).astype(np.uint8), cv2.DIST_L2, 5)
    cand = (dist > 0) & (dist <= reach_px) & free
    n, lab = cv2.connectedComponents(cand.astype(np.uint8), connectivity=4)
    if n <= 1:
        return None
    touch = cv2.dilate(room, np.ones((3, 3), np.uint8)).astype(bool)
    add = np.zeros_like(cand)
    for i in range(1, n):
        piece = lab == i
        if not (piece & touch).any():
            continue                              # not attached to the room
        if (dist[piece] > reach_px - 1.5).any():
            continue                              # runs on past the reach: not closed off by a wall
        add |= piece
    if not add.any():
        return None
    out = _to_region((room.astype(bool) | add).astype(np.uint8), s, reg.dilation, offset=(cx0, cy0), shape=(H, W))
    return out
