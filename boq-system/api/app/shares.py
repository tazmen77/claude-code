"""Shared floors: one outline holding two named spaces (open plans such as 'KITCHEN & DINING / LIVING HALL').

RC5 rule (Logic-RC5 §2): a continuous finish is measured once over the whole footprint; a straight divider
is used only when the two parts are priced separately (different finish codes). The divider is entered as
x1,y1,x2,y2 in percent of the outline's enclosing rectangle (left to right, top to bottom), not the sheet.
The infinite line through those points must put the two room markers on opposite sides. The outline is
clipped to each side with signed cross products, the first share is the total times the shoelace area ratio
on the first marker's side (rounded to 0.001 m2), and the second share is the residual, so the shares always
add up to the parent and are never counted with it. The divider is not a wall: it adds no wall length.
"""
from __future__ import annotations

import math

EPS = 1e-9


class SplitError(ValueError):
    pass


def bbox(poly: list[list[float]]) -> tuple[float, float, float, float]:
    xs, ys = [p[0] for p in poly], [p[1] for p in poly]
    return min(xs), min(ys), max(xs), max(ys)


def line_points(poly: list[list[float]], line_pct: list[float]) -> tuple[tuple[float, float], tuple[float, float]]:
    """Divider endpoints in page units from percentages of the enclosing rectangle."""
    if len(line_pct) != 4 or any(not isinstance(v, (int, float)) or math.isnan(v) for v in line_pct):
        raise SplitError("divider needs four numbers: x1,y1,x2,y2 in percent")
    x0, y0, x1, y1 = bbox(poly)
    w, h = x1 - x0, y1 - y0
    a = (x0 + w * line_pct[0] / 100, y0 + h * line_pct[1] / 100)
    b = (x0 + w * line_pct[2] / 100, y0 + h * line_pct[3] / 100)
    if math.hypot(b[0] - a[0], b[1] - a[1]) < EPS:
        raise SplitError("the two divider points are the same")
    return a, b


def side(a, b, p) -> float:
    """Signed cross product: > 0 on one side of the line a->b, < 0 on the other."""
    return (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])


def clip(poly: list[list[float]], a, b, sign: float) -> list[list[float]]:
    """Part of the polygon on the given side of the infinite line a-b (Sutherland-Hodgman, one edge)."""
    out: list[list[float]] = []
    n = len(poly)
    for i in range(n):
        p, q = poly[i], poly[(i + 1) % n]
        sp, sq = side(a, b, p) * sign, side(a, b, q) * sign
        if sp >= 0:
            out.append([p[0], p[1]])
        if (sp >= 0) != (sq >= 0) and abs(sp - sq) > EPS:
            t = sp / (sp - sq)
            out.append([p[0] + t * (q[0] - p[0]), p[1] + t * (q[1] - p[1])])
    return out


def shoelace(poly: list[list[float]]) -> float:
    n = len(poly)
    if n < 3:
        return 0.0
    return abs(sum(poly[i][0] * poly[(i + 1) % n][1] - poly[(i + 1) % n][0] * poly[i][1] for i in range(n))) / 2


def wall_length(poly: list[list[float]], a, b) -> float:
    """Perimeter of a clipped share without the edges lying on the divider (no fictitious wall)."""
    n = len(poly)
    L = math.hypot(b[0] - a[0], b[1] - a[1])
    tol = 1e-6 * max(L, 1.0) * max(L, 1.0)
    total = 0.0
    for i in range(n):
        p, q = poly[i], poly[(i + 1) % n]
        if abs(side(a, b, p)) <= tol and abs(side(a, b, q)) <= tol:
            continue
        total += math.hypot(q[0] - p[0], q[1] - p[1])
    return total


def split(poly: list[list[float]], line_pct: list[float], markers: list[list[float]]) -> dict:
    """Area and wall-length fractions of the two shares. markers: the two room label points (page units)."""
    if not poly or len(poly) < 3:
        raise SplitError("the room has no outline to divide")
    if not markers or len(markers) != 2:
        raise SplitError("two room markers are needed")
    a, b = line_points(poly, line_pct)
    s0, s1 = side(a, b, markers[0]), side(a, b, markers[1])
    if abs(s0) < EPS or abs(s1) < EPS:
        raise SplitError("a room marker lies on the divider")
    if (s0 > 0) == (s1 > 0):
        raise SplitError("the divider must put the two room markers on opposite sides")
    sign0 = 1.0 if s0 > 0 else -1.0
    p0, p1 = clip(poly, a, b, sign0), clip(poly, a, b, -sign0)
    whole = shoelace(poly)
    if whole <= 0:
        raise SplitError("the outline has no area")
    a0 = shoelace(p0)
    if a0 <= EPS or shoelace(p1) <= EPS:
        raise SplitError("the divider does not cross the outline")
    per = sum(math.hypot(poly[(i + 1) % len(poly)][0] - poly[i][0], poly[(i + 1) % len(poly)][1] - poly[i][1])
              for i in range(len(poly)))
    w0, w1 = wall_length(p0, a, b), wall_length(p1, a, b)
    return {"area_ratio": a0 / whole, "wall_ratio": (w0 / per, w1 / per) if per else (0.5, 0.5),
            "polygons": (p0, p1), "line": (list(a), list(b))}


def share_areas(total: float, area_ratio: float) -> tuple[float, float]:
    """First share rounded to 0.001 m2; the second is the residual so both always add up to the total."""
    first = round(total * area_ratio, 3)
    return first, round(total - first, 3)


def proposed_line(poly: list[list[float]], m0: list[float], m1: list[float]) -> list[float]:
    """Initial estimate (RC4 open plans): a cut halfway between the two label centres, across the outline,
    vertical when the labels sit side by side, horizontal when one is above the other."""
    x0, y0, x1, y1 = bbox(poly)
    w, h = max(x1 - x0, EPS), max(y1 - y0, EPS)
    if abs(m1[0] - m0[0]) >= abs(m1[1] - m0[1]):
        x = ((m0[0] + m1[0]) / 2 - x0) / w * 100
        return [round(x, 2), 0.0, round(x, 2), 100.0]
    y = ((m0[1] + m1[1]) / 2 - y0) / h * 100
    return [0.0, round(y, 2), 100.0, round(y, 2)]
