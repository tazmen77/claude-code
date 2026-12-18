"""Kitchen counter run measurement from vector drawings.

Counters on plans are drawn as a thin "front" line running parallel to a wall at the worktop depth
(~600 mm). We find vector line segments near the room, merge collinear pieces into runs, and keep the
runs whose distance to the nearest solid wall stays inside the worktop-depth band along their length.
Each run is then extended at its ends to any wall it meets within one worktop depth (the L / U corner),
so the result is the length of wall behind the counter: the run of the tiled splashback band.

Only vector PDFs are measured; scanned sheets have no reliable line data and return None.
"""
from __future__ import annotations

import math
import re
from pathlib import Path

import cv2
import numpy as np
import pymupdf

DEPTH_MM = (450.0, 780.0)   # worktop depth band (front line to wall face)
MIN_RUN_MM = 500.0
BUFFER_MM = 900.0           # how far outside the detected room outline to look (outlines stop at fittings)
ROOM_GROW_MM = 250.0        # tolerance on the room outline for "the worktop faces into this room"
WALL_MM = 80.0              # thinnest solid wall kept in the solid mask
MIN_WALL_RUN_MM = 2000.0    # solid blobs shorter than this are fixtures / tags, not walls
LONG_CAVITY_MM = 1500.0
CAVITY_MM = 230.0           # double-line walls up to this thickness are filled solid
MAX_GAP_MM = 1500.0         # a sink / hob / fridge blob may interrupt a run for this long
DEBUG: list | None = None   # tuning hook: per-run samples

# CAD layers that never hold a worktop edge (when the PDF keeps its layers)
SKIP_LAYER = re.compile(r"GRID|DIM|DEMIN|DIAMEN|TEXT|TXT|HATCH|HACH|PATT|ELEV|TILE|CUT|IDEN|ANNO|SYMB|CLNG|CEIL|"
                        r"AREA|NOTE|TITLE|BORDER|SECT|LEVEL|BREAK", re.I)


def page_segments(pdf_path: Path, index: int, cache_dir: Path | None = None) -> np.ndarray:
    """All straight stroke segments of the page in display space (rotation applied), as Nx4 float32."""
    cache = cache_dir / "segments_v1.npy" if cache_dir else None
    if cache is not None and cache.exists():
        return np.load(cache)
    doc = pymupdf.open(pdf_path)
    page = doc[index]
    mat = page.rotation_matrix
    rot = page.rotation != 0
    out: list[tuple[float, float, float, float]] = []

    def add(a, b):
        if rot:
            a, b = a * mat, b * mat
        if abs(a.x - b.x) + abs(a.y - b.y) > 0.5:
            out.append((a.x, a.y, b.x, b.y))

    for d in page.get_drawings():
        if "s" not in (d.get("type") or "s"):   # fill-only paths are hatching / solid walls
            continue
        if d.get("layer") and SKIP_LAYER.search(d["layer"]):
            continue
        col = d.get("color") or (0, 0, 0)
        if len(col) == 3 and max(col) - min(col) > 0.4:   # saturated colour: dimensions / annotation
            continue
        for it in d["items"]:
            op = it[0]
            if op == "l":
                add(it[1], it[2])
            elif op == "re":
                r = it[1]
                add(r.tl, r.tr), add(r.tr, r.br), add(r.br, r.bl), add(r.bl, r.tl)
            elif op == "qu":
                q = it[1]
                add(q.ul, q.ur), add(q.ur, q.lr), add(q.lr, q.ll), add(q.ll, q.ul)
    doc.close()
    arr = np.array(out, dtype=np.float32).reshape(-1, 4)
    if cache is not None:
        np.save(cache, arr)
    return arr


def solid_mask(ink: np.ndarray, ppu: float, mm_per_unit: float, fill_cavities: bool = True) -> np.ndarray:
    """Walls as solid blobs: close hatching, fill hollow (double-line) walls, drop anything thinner than a
    wall and compact blobs (fixtures, tags)."""
    close = max(3, int(round(1.6 * ppu)))           # hatch spacing ~1.5 pt
    m = cv2.morphologyEx(ink, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (close, close)))
    # hollow (double-line) walls: free space narrower than a wall cavity is filled when it is closed off
    # (an enclosed cavity) or runs on for a wall's length (a cavity open at a door or corner)
    free = (m == 0).astype(np.uint8) if fill_cavities else np.zeros_like(m)
    r = max(1, int(CAVITY_MM / 2 / mm_per_unit * ppu))
    wide = cv2.morphologyEx(free, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1)))
    narrow = ((free > 0) & (wide == 0)).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(narrow, connectivity=4)
    long_ = np.maximum(st[:, cv2.CC_STAT_WIDTH], st[:, cv2.CC_STAT_HEIGHT]) >= LONG_CAVITY_MM / mm_per_unit * ppu
    long_[0] = False
    fill = long_[lab]
    n, lab, st, _ = cv2.connectedComponentsWithStats(free, connectivity=4)
    if n > 1:
        dt = cv2.distanceTransform(free, cv2.DIST_L2, 3)
        maxr = np.zeros(n, np.float32)
        np.maximum.at(maxr, lab.ravel(), dt.ravel())
        x, y, w, h = (st[:, i] for i in range(4))
        H, W = m.shape
        enclosed = (x > 0) & (y > 0) & (x + w < W) & (y + h < H) & (maxr <= r + 0.5)
        enclosed[0] = False
        fill |= enclosed[lab]
    m[fill & (free > 0)] = 255
    k = max(3, int(round(WALL_MM / mm_per_unit * ppu)))
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (k, k)))
    n, lab, st, _ = cv2.connectedComponentsWithStats((m > 0).astype(np.uint8), connectivity=8)
    small = np.maximum(st[:, cv2.CC_STAT_WIDTH], st[:, cv2.CC_STAT_HEIGHT]) < MIN_WALL_RUN_MM / mm_per_unit * ppu
    small[0] = False
    m[small[lab]] = 0
    return m


def _merge_runs(segs: np.ndarray, mm: float) -> list[dict]:
    """Merge collinear, overlapping/near-touching segments into runs (page units)."""
    items = []
    for x0, y0, x1, y1 in segs:
        dx, dy = x1 - x0, y1 - y0
        th = math.atan2(dy, dx) % math.pi
        if th > math.pi - math.radians(2):   # near-horizontal either way: one orientation, so rho / t compare
            th -= math.pi
        ux, uy = math.cos(th), math.sin(th)
        rho = -uy * x0 + ux * y0
        t0, t1 = sorted((ux * x0 + uy * y0, ux * x1 + uy * y1))
        items.append([th, rho, t0, t1])
    items.sort(key=lambda r: (round(r[0], 2), r[1], r[2]))
    ang_tol, rho_tol, gap = math.radians(2), 30 / mm, 250 / mm
    runs: list[dict] = []
    for th, rho, t0, t1 in items:
        for r in runs:
            dth = abs(r["th"] - th)
            dth = min(dth, math.pi - dth)
            if dth < ang_tol and abs(r["rho"] - rho) < rho_tol and t0 <= r["t1"] + gap and t1 >= r["t0"] - gap:
                r["t0"], r["t1"] = min(r["t0"], t0), max(r["t1"], t1)
                r["pieces"].append((t0, t1))
                break
        else:
            runs.append({"th": th, "rho": rho, "t0": t0, "t1": t1, "pieces": [(t0, t1)]})
    return runs


def _spans(cls: np.ndarray, step_mm: float) -> list[tuple[int, int]]:
    """Sample index spans of a counter run. cls per sample: 1 in the depth band, 2 a fixture (sink, hob,
    fridge) sits closer than the wall, 0 break (in a wall, outside the room, opening / wall turns away).
    Fixture stretches up to MAX_GAP_MM between in-band samples are bridged."""
    out, i, n = [], 0, len(cls)
    max_gap = int(MAX_GAP_MM / step_mm)
    while i < n:
        if cls[i] != 1:
            i += 1
            continue
        a = j = last = i
        while j < n and cls[j]:
            if cls[j] == 1:
                last = j
            elif j - last > max_gap:
                break
            j += 1
        b = last + 1
        if (b - a) * step_mm >= MIN_RUN_MM and (cls[a:b] == 1).mean() >= 0.4:
            # a sink / hob at either end of the drawn line is still on the worktop
            a0, b0 = a, b
            while a0 > 0 and cls[a0 - 1] == 2 and a - a0 < max_gap:
                a0 -= 1
            while b0 < n and cls[b0] == 2 and b0 - b < max_gap:
                b0 += 1
            out.append((a0, b0))
        i = b
    return out


def _dashed(r: dict) -> bool:
    """A line made of many short pieces with gaps: grid, section or hidden line, never a worktop edge."""
    if len(r["pieces"]) < 4:
        return False
    cov, end = 0.0, -1e18
    for a, b in sorted(r["pieces"]):
        if b > end:
            cov += b - max(a, end)
            end = b
    return cov < 0.75 * (r["t1"] - r["t0"])


def _pt(r: dict, t: float) -> tuple[float, float]:
    ux, uy = math.cos(r["th"]), math.sin(r["th"])
    return (ux * t - uy * r["rho"], uy * t + ux * r["rho"])


def measure(poly: list[list[float]], segs: np.ndarray, ink: np.ndarray, ppu: float,
            mm_per_unit: float, words: list | None = None, zones: list | None = None) -> dict | None:
    """Counter run length (m) behind the worktop in the room, with the runs found (page units).

    zones: [(x, y, is_kitchen)] label points of an open-plan room ('KITCHEN & DINING' + 'LIVING HALL');
    runs nearer a non-kitchen label are furniture of that part (sofa, TV unit) and are dropped."""
    if not len(poly) or not len(segs) or not mm_per_unit:
        return None
    mm = mm_per_unit
    buf = BUFFER_MM / mm
    xs, ys = [p[0] for p in poly], [p[1] for p in poly]
    bx0, by0, bx1, by1 = min(xs) - buf, min(ys) - buf, max(xs) + buf, max(ys) + buf
    H, W = ink.shape
    cx0, cy0 = max(int(bx0 * ppu), 0), max(int(by0 * ppu), 0)
    cx1, cy1 = min(int(bx1 * ppu) + 1, W), min(int(by1 * ppu) + 1, H)
    if cx1 <= cx0 or cy1 <= cy0:
        return None
    crop = ink[cy0:cy1, cx0:cx1].copy()
    for w in words or ():   # text never forms a wall (dimension figures would close up into one)
        a0, b0 = int(w[0] * ppu) - cx0 - 1, int(w[1] * ppu) - cy0 - 1
        a1, b1 = int(w[2] * ppu) - cx0 + 2, int(w[3] * ppu) - cy0 + 2
        if a1 > 0 and b1 > 0 and a0 < crop.shape[1] and b0 < crop.shape[0]:
            crop[max(b0, 0):b1, max(a0, 0):a1] = 0
    solid = solid_mask(crop, ppu, mm)
    free = (solid == 0).astype(np.uint8)
    dist = cv2.distanceTransform(free, cv2.DIST_L2, 5) / ppu * mm   # mm to nearest solid
    # the room outline, slightly grown (outlines placed from label sizes can sit a little off the walls)
    room = np.zeros_like(free)
    pts = np.array([[(x * ppu - cx0), (y * ppu - cy0)] for x, y in poly], np.int32)
    cv2.fillPoly(room, [pts], 1)
    g = max(1, int(round(ROOM_GROW_MM / mm * ppu)))
    room = cv2.dilate(room, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * g + 1, 2 * g + 1)))

    def sample(x: float, y: float, img: np.ndarray) -> float:
        px, py = int(x * ppu) - cx0, int(y * ppu) - cy0
        if 0 <= px < img.shape[1] and 0 <= py < img.shape[0]:
            return float(img[py, px])
        return -1.0

    # segments touching the search box (not only inside it), so dashed grid / section lines merge into one
    # long broken line and can be told apart from a worktop edge
    sel = segs[(np.maximum(segs[:, 0], segs[:, 2]) >= bx0) & (np.minimum(segs[:, 0], segs[:, 2]) <= bx1) &
               (np.maximum(segs[:, 1], segs[:, 3]) >= by0) & (np.minimum(segs[:, 1], segs[:, 3]) <= by1)]
    if not len(sel):
        return None
    runs = [r for r in _merge_runs(sel, mm) if not _dashed(r)]
    step = 50 / mm
    probe, reach = 150 / mm, 300 / mm
    lo, hi = DEPTH_MM
    found = []
    for r in runs:
        if (r["t1"] - r["t0"]) * mm < MIN_RUN_MM:
            continue
        ts = np.arange(r["t0"] + step / 2, r["t1"], step)
        nx, ny = -math.sin(r["th"]), math.cos(r["th"])
        P = [_pt(r, t) for t in ts]
        ds = np.array([sample(x, y, dist) for x, y in P])
        pa = np.array([sample(x + nx * probe, y + ny * probe, dist) for x, y in P])
        pb = np.array([sample(x - nx * probe, y - ny * probe, dist) for x, y in P])
        band = (ds >= lo) & (ds <= hi)
        if DEBUG is not None:
            DEBUG.append({"run": r, "P": P, "ds": ds, "cls": None, "side": None})
        if band.sum() * step * mm < MIN_RUN_MM:
            continue
        # the wall is on the side where the distance to it shrinks
        side = 1.0 if np.median((pb - pa)[band]) > 0 else -1.0
        wx, wy = nx * side, ny * side
        cls = np.zeros(len(ts), int)
        for i, (x, y) in enumerate(P):
            d = ds[i]
            # the worktop faces into this room: the point in front of the line must be inside the room
            fx, fy = x - wx * reach, y - wy * reach
            if d < 0 or sample(fx, fy, room) <= 0 or sample(fx, fy, dist) < 15 or (pa[i] < 15 and pb[i] < 15):
                continue
            cls[i] = 1 if lo <= d <= hi else 2 if d < lo else 0
        if DEBUG is not None:
            DEBUG[-1].update(cls=cls.copy(), side=side)
        for a, b in _spans(cls, step * mm):
            ds_ok = ds[a:b][cls[a:b] == 1]
            if np.std(ds_ok) > 60:
                continue
            found.append({**r, "t0": ts[a] - step / 2, "t1": ts[b - 1] + step / 2, "wall": (wx, wy),
                          "depth": float(np.median(ds_ok))})
    # parallel lines along the same wall (front edge + kicker, a unit set a little deeper, pieces either side of
    # a hob) count once: union their extents
    found.sort(key=lambda r: r["t0"] - r["t1"])
    kept: list[dict] = []
    for r in found:
        for k in kept:
            dth = abs(k["th"] - r["th"])
            dth = min(dth, math.pi - dth)
            if dth < math.radians(2) and abs(k["rho"] - r["rho"]) * mm < 200 and \
                    r["t0"] <= k["t1"] + 100 / mm and r["t1"] >= k["t0"] - 100 / mm:
                k["t0"], k["t1"] = min(k["t0"], r["t0"]), max(k["t1"], r["t1"])
                break
        else:
            kept.append(dict(r))
    if zones and any(z[2] for z in zones) and not all(z[2] for z in zones):
        def kitchen_side(r):
            x, y = _pt(r, (r["t0"] + r["t1"]) / 2)
            return min(zones, key=lambda z: (z[0] - x) ** 2 + (z[1] - y) ** 2)[2]
        kept = [r for r in kept if kitchen_side(r)]
    total = 0.0
    out = []
    for r in kept:
        ext = [_extend(r, r["t0"], -1, sample, dist, mm), _extend(r, r["t1"], 1, sample, dist, mm)]
        length = (r["t1"] - r["t0"]) * mm + sum(ext)
        total += length
        a = _pt(r, r["t0"] - ext[0] / mm)
        b = _pt(r, r["t1"] + ext[1] / mm)
        out.append({"from": [round(a[0], 2), round(a[1], 2)], "to": [round(b[0], 2), round(b[1], 2)],
                    "length_m": round(length / 1000, 3), "depth_mm": round(r["depth"])})
    return {"length_m": round(total / 1000, 2), "runs": out}


def _extend(r: dict, end: float, sgn: int, sample, dist, mm: float) -> float:
    """How far the worktop carries on past the end of its drawn front line (mm): to a wall met within one
    worktop depth (the corner of an L / U counter), or across a sink / hob / fridge drawn up to that wall.
    0 when the counter simply ends."""
    wx, wy = r["wall"]
    half = r["depth"] / 2 / mm
    e, t, st = 0.0, end, 25.0
    while e <= MAX_GAP_MM:
        x, y = _pt(r, t)
        v = sample(x, y, dist)
        if v < 0:
            return 0.0
        if v < 25:
            return e
        # past one worktop depth, carry on only while a fixture sits between the line and its wall
        if e > r["depth"] + 120:
            h = sample(x + wx * half, y + wy * half, dist)
            if h < 0 or h >= r["depth"] / 2 - 100:
                return 0.0
        t += sgn * st / mm
        e += st
    return 0.0
