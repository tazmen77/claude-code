"""Room rectangles confirmed by the printed dimensions.

Coloured dimension lines drawn inside a room, and door openings with no door leaf, make the flood-filled outline
too small or let it leak into the next space. For a rectangular room the wall faces can be found instead by
casting rays from the label across the walls-only mask; when the drawing prints both the width and the depth
of that rectangle as dimension figures nearby, the printed figures are taken as the room size."""
from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import pymupdf

NUM_RE = re.compile(r"^\d{3,5}$")
_CACHE: dict = {}


def numbers(pdf_path: Path, index: int) -> list[tuple[int, float, float, bool]]:
    """Dimension figures on a page: (value_mm, x, y, horizontal) in display space."""
    key = (str(pdf_path), index)
    if key not in _CACHE:
        if len(_CACHE) > 16:
            _CACHE.clear()
        out = []
        with pymupdf.open(pdf_path) as doc:
            page = doc[index]
            mat = page.rotation_matrix
            for b in page.get_text("dict")["blocks"]:
                for ln in b.get("lines", []):
                    t = "".join(s["text"] for s in ln["spans"]).strip()
                    if not NUM_RE.match(t):
                        continue
                    r = pymupdf.Rect(ln["bbox"]) * mat
                    dx, dy = ln["dir"]
                    p0, p1 = pymupdf.Point(0, 0) * mat, pymupdf.Point(dx, dy) * mat
                    out.append((int(t), (r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2, abs(p1.x - p0.x) >= abs(p1.y - p0.y)))
        _CACHE[key] = out
    return _CACHE[key]


def _hit(m: np.ndarray, x: int, y: int, dx: int, dy: int, limit: int) -> int | None:
    """Pixels from (x, y) to the first wall pixel in direction (dx, dy), or None within limit."""
    h, w = m.shape
    if not (0 <= x < w and 0 <= y < h):
        return None
    if dx:
        line = m[y, x + 1:min(x + 1 + limit, w)] if dx > 0 else m[y, max(x - limit, 0):x][::-1]
    else:
        line = m[y + 1:min(y + 1 + limit, h), x] if dy > 0 else m[max(y - limit, 0):y, x][::-1]
    idx = np.flatnonzero(line)
    return int(idx[0]) + 1 if idx.size else None


SIDES = ((-1, 0), (0, -1), (1, 0), (0, 1))   # left, top, right, bottom


def _side_hits(m: np.ndarray, cx: int, cy: int, box: list[int], side: int, limit: int, n: int = 17) -> list[int | None]:
    """Where rays from the label's centre lines, spread across the box, first meet ink on one side."""
    dx, dy = SIDES[side]
    h, w = m.shape
    if dx:
        starts = [(cx, int(y)) for y in np.linspace(box[1], box[3], n + 4)[2:-2] if 0 <= int(y) < h]
    else:
        starts = [(int(x), cy) for x in np.linspace(box[0], box[2], n + 4)[2:-2] if 0 <= int(x) < w]
    out: list[int | None] = []
    for x, y in starts:
        if m[y, x]:
            continue
        d = _hit(m, x, y, dx, dy, limit)
        out.append(None if d is None else (x + dx * d if dx else y + dy * d))
    return out


def _faces(hits: list[int | None], toward: int, tol: int, support: float) -> list[int]:
    """Candidate wall faces on one side: positions where a good share of the rays stop together. A wall stops
    rays at one line; furniture and fixtures stop them at scattered places; a door opening lets them through
    to something further away. Nearest first."""
    vals = sorted(v for v in hits if v is not None)
    if not hits or not vals:
        return []
    groups: list[list[int]] = []
    for v in vals:
        if groups and v - groups[-1][-1] <= tol:
            groups[-1].append(v)
        else:
            groups.append([v])
    # the face of a group is its innermost line of ink: the room side of the wall
    faces = [max(g) if toward < 0 else min(g) for g in groups if len(g) >= support * len(hits)]
    return sorted(faces, key=lambda f: -f if toward < 0 else f)


def _match(values: list[tuple[int, float, float, bool]], size_mm: float, horizontal: bool,
           span: tuple[float, float], across: tuple[float, float], px_mm: float = 0.0) -> int | None:
    """The printed figure for a room width (horizontal) or depth: same reading direction, value within
    max(25 mm, 1.5 %, two pixels per face) of the measured size, printed along the room's extent and not far
    off its sides."""
    best = None
    for v, x, y, hz in values:
        if hz != horizontal:
            continue
        along, off = (x, y) if horizontal else (y, x)
        if not (span[0] <= along <= span[1] and across[0] <= off <= across[1]):
            continue
        err = abs(v - size_mm)
        if err <= max(25.0, 0.015 * v, 4.5 * px_mm) and (best is None or err < best[0]):
            best = (err, v)
    return best[1] if best else None


def candidate_rects(mask: np.ndarray, ppu: float, mm: float, pos: tuple[float, float],
                    values: list[tuple[int, float, float, bool]], max_each: int = 3) -> list[list[list[float]]]:
    """Rectangles (page units) around a label whose width and depth both match printed figures, sized to those
    figures, largest first. Wall faces come from rays cast across the room; every pairing of the candidate faces
    on opposite sides is tried and the printed dimensions decide which pairing is the room."""
    cx, cy = round(pos[0] * ppu), round(pos[1] * ppu)
    h, w = mask.shape
    if not (0 <= cx < w and 0 <= cy < h) or mask[cy, cx]:
        return []
    limit = int(15000 / mm * ppu)          # no room side runs past 15 m from its label
    tol = max(2, round(40 / mm * ppu))
    # first guess from a band of rays around the label, then rays across that box
    band = int(400 / mm * ppu)
    box = [cx - band, cy - band, cx + band, cy + band]
    for _ in range(2):
        near = []
        for side in range(4):
            hits = _side_hits(mask, cx, cy, box, side, limit)
            f = _faces(hits, SIDES[side][0] + SIDES[side][1], tol, 0.25)
            if f:
                near.append(f[0])
                continue
            # nothing agreed (the band sits in front of a door opening): take a rough extent for now, the
            # rays across the full width on the next pass find the wall stubs beside the opening
            got = [v for v in hits if v is not None]
            if got:
                near.append(int(np.median(got)))
            else:                           # nothing at all out there: run to the search limit
                dx, dy = SIDES[side]
                near.append(int(np.clip(cx + dx * limit, 0, w - 1)) if dx else int(np.clip(cy + dy * limit, 0, h - 1)))
        box = near
    cands = []
    for side in range(4):
        hits = _side_hits(mask, cx, cy, box, side, limit)
        cands.append(_faces(hits, SIDES[side][0] + SIDES[side][1], tol, 0.15)[:max_each])
    reach = 3500 / mm                       # dimension chains sit inside the room or just outside it
    xs, ys = [], []
    for lf in cands[0]:
        for rf in cands[2]:
            l, r = (lf + 1) / ppu, rf / ppu
            if (r - l) * mm < 700:
                continue
            xs.append((l, r))
    for tf in cands[1]:
        for bf in cands[3]:
            t, b = (tf + 1) / ppu, bf / ppu
            if (b - t) * mm < 700:
                continue
            ys.append((t, b))
    out = []
    for l, r in xs:
        for t, b in ys:
            pw = _match(values, (r - l) * mm, True, (l, r), (t - reach, b + reach), mm / ppu)
            pd = _match(values, (b - t) * mm, False, (t, b), (l - reach, r + reach), mm / ppu)
            if pw is None or pd is None:
                continue
            mx, my = (l + r) / 2, (t + b) / 2
            hw, hd = pw / mm / 2, pd / mm / 2
            out.append([[mx - hw, my - hd], [mx + hw, my - hd], [mx + hw, my + hd], [mx - hw, my + hd]])
    out.sort(key=lambda q: -(q[2][0] - q[0][0]) * (q[2][1] - q[0][1]))
    return out


def free_fraction(mask: np.ndarray, ppu: float, rect: list[list[float]], inset_px: int = 3) -> float:
    """Share of the rectangle's interior with no wall ink: a true room is almost empty on the walls-only mask."""
    x0, y0 = int(rect[0][0] * ppu) + inset_px, int(rect[0][1] * ppu) + inset_px
    x1, y1 = int(rect[2][0] * ppu) - inset_px, int(rect[2][1] * ppu) - inset_px
    if x1 <= x0 or y1 <= y0:
        return 0.0
    return 1.0 - float(mask[y0:y1, x0:x1].astype(bool).mean())


def wall_cover(mask: np.ndarray, ppu: float, mm: float, rect: list[list[float]]) -> float:
    """The least-walled side of the rectangle: the share of points along it with ink just outside (a wall).
    A room's sides are walls broken only by doors and openings; a rectangle that only matches figures for a
    part of a larger room has a side running across open floor."""
    h, w = mask.shape
    l, t, r, b = rect[0][0] * ppu, rect[0][1] * ppu, rect[2][0] * ppu, rect[2][1] * ppu
    inn, out = max(1, int(60 / mm * ppu)), max(2, int(300 / mm * ppu))
    worst = 1.0
    for side in range(4):
        if side in (0, 2):
            edge = l if side == 0 else r
            sgn = -1 if side == 0 else 1
            pts = np.linspace(t, b, 42)[1:-1]
            hits = 0
            for y in pts:
                yi = int(y)
                a, z = sorted((int(edge - sgn * inn), int(edge + sgn * out)))
                hits += bool(0 <= yi < h and mask[yi, max(a, 0):min(z + 1, w)].any())
        else:
            edge = t if side == 1 else b
            sgn = -1 if side == 1 else 1
            pts = np.linspace(l, r, 42)[1:-1]
            hits = 0
            for x in pts:
                xi = int(x)
                a, z = sorted((int(edge - sgn * inn), int(edge + sgn * out)))
                hits += bool(0 <= xi < w and mask[max(a, 0):min(z + 1, h), xi].any())
        worst = min(worst, hits / len(pts))
    return worst
