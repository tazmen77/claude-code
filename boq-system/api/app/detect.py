"""Room detection pipeline for one page: labels -> regions -> scale inference -> Room rows."""
from __future__ import annotations

import re
import statistics
from pathlib import Path

from sqlalchemy.orm import Session

from . import counters, dims, regions, shares, vision
from .db import Page, Room
from .ingest import PT_TO_MM, SCALE_RE, parse_dims
from .finishes import assign_room_tags
from .rules import classify, merged_settings


def page_image(data_dir: Path, page: Page) -> Path:
    return data_dir / "pages" / page.id / "full.png"


_MASKS: dict = {}
OPEN_PLAN = re.compile(r"KITCHEN|DINING|LIVING|FAMILY|LOUNGE|SITTING|MAJLIS|RECEPTION|\bHALL\b|مطبخ|طعام|معيشة|مجلس", re.I)


def get_mask(data_dir: Path, page: Page, drop_colour: bool = False, walls_only: bool = False,
             cavities: bool = True) -> regions.MaskSet:
    """Ink mask for room detection. walls_only keeps solid and hollow (double-line) walls only, dropping
    furniture, fixtures, dimensions and other thin lines; it needs the page scale."""
    a = page.analysis or {}
    img = page_image(data_dir, page)
    boxes = a.get("words", []) + a.get("vision_boxes", [])
    mm = page.mm_per_unit if walls_only else None
    key = (str(img), img.stat().st_mtime, len(boxes), drop_colour, round(mm, 4) if mm else None, cavities)
    if key not in _MASKS:
        if len(_MASKS) > 8:
            _MASKS.clear()
        ppu = a.get("px_per_unit", 1.0)
        ink = regions.wall_mask(img, boxes, ppu, drop_colour or walls_only)
        if walls_only:
            ink = counters.solid_mask(ink, ppu, mm, fill_cavities=cavities)
        _MASKS[key] = regions.MaskSet(ink, ppu)
    return _MASKS[key]


def _region(masks: tuple, lb: dict, exp: float | None, min_area: float | None, others: list) -> regions.Region | None:
    """Room outline from the full ink mask, or from a cleaner mask when that one is better: the mask without
    thin coloured strokes (coloured dimension lines drawn inside a room cut it short) and the walls-only mask
    (grey furniture, counters and fixture outlines do). A cleaner outline is trusted only when it stays
    closed: no other room's label inside, not on the sheet edge, not wildly larger."""
    full, *cleaner = masks
    reg = regions.detect_region(full, tuple(lb["pos"]), exp, min_area)
    for m in reversed([c for c in cleaner if c is not None]):   # walls-only first, then colour-free
        alt = regions.detect_region(m, tuple(lb["pos"]), exp, min_area)
        if alt is None or alt.touches_border:
            continue
        if any(regions.point_in_polygon(tuple(o), alt.polygon) for o in others):
            continue
        if reg is None:
            return alt
        if exp:
            if abs(alt.area_units / exp - 1) < abs(reg.area_units / exp - 1):
                return alt
            continue
        if reg.area_units * 0.98 <= alt.area_units <= reg.area_units * 4:
            return alt
    return reg


def _dims_rect(data_dir: Path, page: Page, lb: dict, reg: regions.Region | None, masks_for, others: list):
    """A rectangle sized by the printed dimensions, used in place of the traced outline when that outline was
    cut short (coloured dimension lines, fixtures) or leaked through an open doorway. Rooms with a size on
    their label already have an authoritative size, so they are left alone."""
    mm = page.mm_per_unit
    pdf = page_pdf(page) if page.has_text else None
    if lb.get("dims_mm") or not mm or pdf is None or not lb.get("pos"):
        return None
    ms = masks_for()
    rays, walls = ms[1], ms[3]
    if rays is None or walls is None:
        return None
    wm = walls.base.astype(bool)
    rect = None
    # rays run on the mask without coloured strokes: it keeps thin partitions the walls-only mask loses, and
    # coloured dimension lines inside the room are gone; the walls-only mask then checks the room is empty
    rm = rays.base.astype(bool)
    for cand in dims.candidate_rects(rm, rays.ppu, mm, tuple(lb["pos"]), dims.numbers(pdf, page.index)):
        if dims.free_fraction(wm, walls.ppu, cand) < 0.975 or dims.wall_cover(rm, rays.ppu, mm, cand) < 0.4:
            continue
        if any(regions.point_in_polygon(tuple(o), cand) for o in others):
            continue
        rect = cand
        break
    if rect is None:
        return None
    area = regions.polygon_area(rect)
    if reg is None:
        return rect
    ratio = reg.area_units / area
    if 0.92 <= ratio <= 1.05:
        return None          # close enough that the outline's own shape (a notch, a duct) is more likely right
    tol = 150 / mm
    x0, y0, x1, y1 = rect[0][0] - tol, rect[0][1] - tol, rect[2][0] + tol, rect[2][1] + tol
    if ratio < 0.92:                                  # cut short: the outline must lie inside the rectangle
        return rect if all(x0 <= x <= x1 and y0 <= y <= y1 for x, y in reg.polygon) else None
    # leaked: the rectangle must lie inside the outline and still hold most of it
    if ratio > 2.0 or dims.wall_cover(wm, walls.ppu, mm, rect) < 0.4:
        return None          # shrinking a traced outline needs real walls, not a glass screen or low partition
    cx, cy = (rect[0][0] + rect[2][0]) / 2, (rect[0][1] + rect[2][1]) / 2
    pts = [(cx + (x - cx) * 0.95, cy + (y - cy) * 0.95) for x, y in rect]
    return rect if all(regions.point_in_polygon(p, reg.polygon) for p in pts) else None


def _grow(page: Page, reg: regions.Region, masks_for) -> regions.Region | None:
    """Open-plan outlines stop at kitchen counters and bulkhead lines; push them to the walls behind (up to
    700 mm), and keep the result only if it adds a modest margin, not a new room."""
    walls = masks_for()[2]
    if walls is None:
        return None
    grown = regions.grow_to_walls(reg, walls.base, walls.ppu, max(2, round(700 / page.mm_per_unit * walls.ppu)))
    if grown is None or grown.area_units > reg.area_units * 1.25:
        return None
    return grown


def _sibling_scale(page: Page) -> float | None:
    prio = {"calibrated": 0, "labels": 1, "text": 2}
    sibs = [p for p in page.drawing.pages if p.id != page.id and p.mm_per_unit and p.scale_source in prio and
            abs(p.width - page.width) < 1 and abs(p.height - page.height) < 1]
    if not sibs:
        return None
    return min(sibs, key=lambda p: prio[p.scale_source]).mm_per_unit


def _min_area(mm: float | None) -> float | None:
    return 0.6e6 / (mm * mm) if mm else None  # rooms smaller than 0.6 m2 are fill artefacts


STD_SCALES = (20, 25, 50, 75, 100, 125, 150, 200, 250, 300, 400, 500)


def label_rect(lb: dict, mm: float) -> list[list[float]]:
    """Rectangle of the label's size centred on the label. The first dimension runs along the text."""
    a, b = lb["dims_mm"][0] / mm, lb["dims_mm"][1] / mm
    dx, dy = (lb.get("dir") or [1, 0])
    vertical = abs(dy) > abs(dx)
    w, h = (b, a) if vertical else (a, b)
    return regions.rect_polygon(lb["pos"][0], lb["pos"][1], w, h)


def snap_scale(mm_per_pt: float) -> tuple[float, int | None]:
    """Snap an inferred mm-per-point to a standard 1:N when within 3%."""
    n = mm_per_pt / PT_TO_MM
    for s in STD_SCALES:
        if abs(n - s) / s < 0.04:
            return PT_TO_MM * s, s
    return mm_per_pt, None


def infer_scale_from_labels(found: list[tuple[dict, regions.Region]]) -> tuple[float | None, int]:
    """mm per page unit from rooms whose label carries a size and whose region was found."""
    ratios = []
    for lb, reg in found:
        dims = lb.get("dims_mm")
        if not dims or reg is None:
            continue
        x0, y0, x1, y1 = reg.bbox_units
        sides = sorted([x1 - x0, y1 - y0])
        d = sorted(dims)
        if sides[0] <= 0:
            continue
        r1, r2 = d[0] / sides[0], d[1] / sides[1]
        if abs(r1 - r2) / max(r1, r2) > 0.06:  # not rectangular enough / wrong region
            continue
        ratios.append((r1 + r2) / 2)
    if not ratios:
        return None, 0
    med = statistics.median(ratios)
    agree = [r for r in ratios if abs(r - med) / med < 0.05]
    if len(agree) < 2:
        return None, 0
    return statistics.median(agree), len(agree)


def _confidence(lb: dict, reg: regions.Region | None, mm: float | None) -> float:
    if reg is None:
        return 0.35
    dims = lb.get("dims_mm")
    if dims and mm:
        exp = dims[0] * dims[1] / (mm * mm)
        err = abs(reg.area_units - exp) / exp
        return 0.95 if err < 0.10 else 0.75 if err < 0.25 else 0.45
    return 0.65 if reg.dilation <= 11 else 0.5


def vision_labels(data_dir: Path, page: Page, key: str) -> tuple[list[dict], dict]:
    res = vision.read_labels(str(page_image(data_dir, page)), key)
    ppu = (page.analysis or {}).get("px_per_unit", 1.0)
    labels = []
    boxes = []
    for r in res["rooms"]:
        x, y = r["x"] / ppu, r["y"] / ppu
        labels.append({"name": r["name"].strip(), "dims_mm": parse_dims(r.get("size_text") or ""),
                       "area_m2": None, "pos": [x, y], "bbox": [x - 4, y - 4, x + 4, y + 4]})
        # approximate text box to erase from the wall mask (labels block flood fill)
        w = max(len(r["name"]), len(r.get("size_text") or ""), 3) * 22 / ppu
        h = (60 if r.get("size_text") else 32) / ppu
        boxes.append([x - w / 2, y - h / 2, x + w / 2, y + h / 2])
    return labels, {"scale_text": res.get("scale_text", ""), "level": res.get("level", ""), "boxes": boxes,
                    "is_floor_plan": res.get("is_floor_plan", True)}


USER_FIELDS = ("counter_length_m", "height_m", "doors", "deduction_m2", "notes", "manual_area_m2",
               "manual_perimeter_m")


def detect_rooms(db: Session, data_dir: Path, page: Page, settings: dict, vision_key: str | None = None,
                 use_vision: bool = False) -> dict:
    rules = settings["rules"]
    a = dict(page.analysis or {})
    labels = list(a.get("labels", []))
    info: dict = {"labels": len(labels), "vision": False}

    if (use_vision or not page.has_text) and vision_key:
        vl, meta = vision_labels(data_dir, page, vision_key)
        info["vision"] = True
        a["vision_boxes"] = meta["boxes"]
        if not page.has_text or use_vision:
            labels = vl
        if meta["level"] and not page.level:
            page.level = meta["level"]
        m = SCALE_RE.search(meta["scale_text"] or "")
        if m and a.get("units") == "pt":
            a["scale_text"] = int(m.group(1))
        page.analysis = a
        info["labels"] = len(labels)
    elif not page.has_text and not vision_key:
        info["needs_vision_key"] = True

    mask = get_mask(data_dir, page)
    masks = (mask, get_mask(data_dir, page, drop_colour=True) if page.has_text else None,
             get_mask(data_dir, page, walls_only=True) if page.mm_per_unit else None,
             get_mask(data_dir, page, walls_only=True, cavities=False) if page.mm_per_unit else None)

    def masks_for():
        # once the scale is known the walls-only mask can be built
        if masks[2] is None and page.mm_per_unit:
            return (masks[0], masks[1], get_mask(data_dir, page, walls_only=True),
                    get_mask(data_dir, page, walls_only=True, cavities=False))
        return masks

    def others(lb):
        # labels of other rooms that must not fall inside this room's outline; open-plan rooms (kitchen,
        # dining, living...) may share one undivided space with each other
        return [o["pos"] for o in labels if o.get("pos") and o is not lb and o["pos"] != lb.get("pos")
                and not (OPEN_PLAN.search(lb["name"]) and OPEN_PLAN.search(o["name"]))]

    # keep manual / reviewed rooms; replace previous automatic ones
    db.flush()
    current = db.query(Room).filter(Room.page_id == page.id).all()
    keep = [r for r in current if r.source == "manual" or r.reviewed]
    # edits typed into automatic rooms survive re-detection: carried over to the new room of the same name
    carry: dict[str, dict] = {}
    for r in current:
        if r not in keep:
            e = {k: getattr(r, k) for k in USER_FIELDS if getattr(r, k) not in (None, "", 0)}
            if r.finishes_source == "manual" and r.finishes:
                e["finishes"], e["finishes_source"] = dict(r.finishes), "manual"
            if r.split and not r.split.get("estimated"):
                e["split"] = dict(r.split)
            if e:
                carry[r.name.split(" / ")[0]] = e   # open-plan names are rebuilt from the first label
            db.delete(r)
    db.flush()
    db.expire(page, ["rooms"])

    mm = page.mm_per_unit
    pending = []
    for lb in labels:
        if any(r.polygon and regions.point_in_polygon(tuple(lb["pos"]), r.polygon) for r in keep):
            continue
        exp = None
        if lb.get("dims_mm") and mm:
            exp = lb["dims_mm"][0] * lb["dims_mm"][1] / (mm * mm)
        # rooms with printed sizes drive scale inference: until the scale is known, measure them on the full
        # mask only, so a colour-free outline can't skew the scale
        use = masks if (exp or not lb.get("dims_mm")) else (mask,)
        reg = _region(use, lb, exp, _min_area(mm), others(lb))
        pending.append([lb, reg])

    # scale inference when not calibrated
    inferred, n = infer_scale_from_labels([(lb, reg) for lb, reg in pending])
    if inferred and a.get("units") == "pt":
        inferred, _snapped = snap_scale(inferred)
    # agree with the rest of the set when close: one drawing set is normally plotted at one scale
    set_mm = _sibling_scale(page)
    if inferred and set_mm and abs(inferred / set_mm - 1) < 0.06:
        inferred = set_mm
    text_scale = a.get("scale_text")
    text_mm = PT_TO_MM * text_scale if (text_scale and a.get("units") == "pt") else None
    info["scale_from_labels"] = inferred
    info["scale_from_text"] = text_mm
    if page.scale_source in ("none", "text", "labels", "set"):
        new_mm, src, note = None, "none", ""
        if inferred and text_mm and abs(inferred - text_mm) / text_mm < 0.06:
            new_mm, src, note = text_mm, "text", f"1:{text_scale} (confirmed by {n} room labels)"
        elif inferred:
            ratio_txt = f"1:{round(inferred / PT_TO_MM)}" if a.get("units") == "pt" else f"{inferred:.3f} mm/px"
            new_mm, src, note = inferred, "labels", f"{ratio_txt} from {n} room label sizes"
            if text_mm:
                note += f"; sheet says 1:{text_scale} which disagrees"
        elif text_mm:
            new_mm, src, note = text_mm, "text", f"1:{text_scale} from sheet text"
        if new_mm and (page.mm_per_unit is None or abs(new_mm - page.mm_per_unit) / page.mm_per_unit > 0.005):
            page.mm_per_unit, page.scale_source, page.scale_note = new_mm, src, note
            page.scale_confirmed = False
        mm = page.mm_per_unit
        # second pass now that expected areas are known
        if mm:
            for item in pending:
                lb = item[0]
                if lb.get("dims_mm"):
                    exp = lb["dims_mm"][0] * lb["dims_mm"][1] / (mm * mm)
                    item[1] = _region(masks_for(), lb, exp, _min_area(mm), others(lb))

    # no scale on this sheet: borrow it from a measured sibling of the same set and paper size
    if not page.mm_per_unit:
        prio = {"calibrated": 0, "labels": 1, "text": 2, "set": 3}
        sibs = [p for p in page.drawing.pages if p.id != page.id and p.mm_per_unit and
                abs(p.width - page.width) < 1 and abs(p.height - page.height) < 1 and p.sheet_type == page.sheet_type]
        if sibs:
            src_pg = min(sibs, key=lambda p: prio.get(p.scale_source, 9))
            page.mm_per_unit, page.scale_source, page.scale_confirmed = src_pg.mm_per_unit, "set", False
            page.scale_note = f"same as sheet {src_pg.index + 1} ({src_pg.scale_note})"
            mm = page.mm_per_unit
            for item in pending:
                lb = item[0]
                if lb.get("dims_mm"):
                    exp = lb["dims_mm"][0] * lb["dims_mm"][1] / (mm * mm)
                    item[1] = _region(masks_for(), lb, exp, _min_area(mm), others(lb))
        info["scale_from_set"] = page.mm_per_unit

    created = 0
    claimed: list[tuple[list[list[float]], Room]] = [(r.polygon, r) for r in keep if r.polygon]
    for lb, reg in pending:
        cat, _ = classify(lb["name"], rules)
        poly, area_u, per_u, src = [], 0.0, 0.0, "polygon"
        owner = next((r for p, r in claimed if regions.point_in_polygon(tuple(lb["pos"]), p)), None)
        if owner is not None and not lb.get("dims_mm"):
            # second name inside an already measured open-plan space ('KITCHEN & DINING' + 'LIVING HALL')
            if lb["name"] not in owner.name and owner.source != "manual" and not owner.reviewed:
                owner.name = f"{owner.name} / {lb['name']}"
            continue
        if reg is not None and owner is not None:
            reg = None
        rect = _dims_rect(data_dir, page, lb, reg, masks_for, others(lb)) if owner is None else None
        mismatch = False
        if reg is not None and lb.get("dims_mm") and mm:
            exp_u = lb["dims_mm"][0] * lb["dims_mm"][1] / (mm * mm)
            mismatch = abs(reg.area_units / exp_u - 1) > 0.10
        if rect is not None:
            poly = rect
            area_u, per_u = regions.polygon_area(poly), regions.polygon_perimeter(poly)
        elif reg is not None and not mismatch:
            if OPEN_PLAN.search(lb["name"]) and mm and not lb.get("dims_mm"):
                reg = _grow(page, reg, masks_for) or reg
            poly, area_u, per_u = reg.polygon, reg.area_units, reg.perimeter_units
        elif lb.get("dims_mm") and mm:
            # the designer's size on the label is authoritative when the outline can't be confirmed
            poly = label_rect(lb, mm)
            area_u, per_u = regions.polygon_area(poly), regions.polygon_perimeter(poly)
            src = "label"
        elif lb.get("dims_mm"):
            src = "label"
        room = Room(page_id=page.id, name=lb["name"], category=cat, polygon=poly, label_pos=lb["pos"],
                    label_dims_mm=lb.get("dims_mm"), label_dir=lb.get("dir"), poly_area_units=area_u, poly_perimeter_units=per_u,
                    area_source=src, manual_area_m2=lb.get("area_m2") if (reg is None and not lb.get("dims_mm")) else None,
                    source="vision" if info["vision"] else "auto",
                    confidence=0.9 if rect is not None else _confidence(lb, reg, mm))
        for k, v in carry.pop(lb["name"], {}).items():
            setattr(room, k, v)
        db.add(room)
        if poly and src == "polygon":
            claimed.append((poly, room))
        created += 1
    db.flush()
    db.expire(page, ["rooms"])
    info["finish_tags"] = apply_finish_tags(page)
    info["created"] = created
    info["kept"] = len(keep)
    return info


def apply_finish_tags(page: Page) -> int:
    """Attach the finish codes written next to each room name (F-2 / W-1 / C-1 / SK-1). Codes the user set
    by hand are kept. Returns the number of rooms that received codes."""
    tags = (page.analysis or {}).get("finish_tags", [])
    if not tags:
        return 0
    n = 0
    for r in page.rooms:
        if not r.label_pos:
            continue
        propose_split(page, r, tags)
        if r.finishes_source == "manual":
            continue
        f = assign_room_tags(tags, r.label_pos, r.polygon, regions.point_in_polygon)
        if f:
            r.finishes, r.finishes_source = f, "tag"
            n += 1
    return n


def label_finishes(page: Page, room: Room) -> tuple[list[str], list[dict], list[dict]] | None:
    """For a room holding two labels ('A / B'): the two names, their labels and the finish codes written
    next to each. None when the room is not such a pair or a label can't be found inside it."""
    parts = room.name.split(" / ")
    if len(parts) != 2 or not room.polygon:
        return None
    a = page.analysis or {}
    labels, tags = a.get("labels", []), a.get("finish_tags", [])
    found = []
    for part in parts:
        lb = next((lb for lb in labels if lb["name"] == part and lb.get("pos") and
                   regions.point_in_polygon(tuple(lb["pos"]), room.polygon)), None)
        if lb is None:
            return None
        found.append(lb)
    fins = [assign_room_tags(tags, lb["pos"], room.polygon, regions.point_in_polygon) or {} for lb in found]
    return parts, found, fins


def wall_transition(page: Page, room: Room) -> list[dict] | None:
    """The two labels of one continuous floor carry the same floor code but different wall (or skirting)
    codes: RC5 §2 measures the floor once and leaves the wall finish change to the reviewer to mark.
    Returns [{name, finishes}, ...] for the two labels, or None."""
    res = label_finishes(page, room)
    if res is None:
        return None
    parts, _, fins = res
    if not all(fins) or fins[0] == fins[1] or not fins[0].get("floor") or fins[0].get("floor") != fins[1].get("floor"):
        return None
    return [{"name": parts[i], "finishes": fins[i]} for i in range(2)]


def propose_split(page: Page, room: Room, tags: list[dict]) -> None:
    """Open-plan room holding two labels (RC5 §2): a continuous floor stays one whole footprint, even when
    the wall finishes differ (a wall finish change does not define a floor boundary; it is flagged for
    review instead). Only when the floor codes differ is an estimated straight divider proposed halfway
    between the labels. A divider the user set or confirmed is never replaced."""
    if room.split and not room.split.get("estimated"):
        return
    res = label_finishes(page, room)
    if res is None:
        room.split = None
        return
    parts, found, fins = res
    if not all(fins) or fins[0] == fins[1] or fins[0].get("floor") == fins[1].get("floor"):
        room.split = None   # one continuous floor (or finishes unknown): measure the whole footprint once
        return
    rules = merged_settings(page.drawing.project.settings)["rules"]
    markers = [list(found[0]["pos"]), list(found[1]["pos"])]
    line = shares.proposed_line(room.polygon, markers[0], markers[1])
    try:
        shares.split(room.polygon, line, markers)
    except shares.SplitError:
        room.split = None
        return
    room.split = {"line": line, "markers": markers, "estimated": True,
                  "source": "estimate: straight cut halfway between the two room labels",
                  "shares": [{"name": parts[i], "category": classify(parts[i], rules)[0], "finishes": fins[i]}
                             for i in range(2)]}


def fill_at(data_dir: Path, page: Page, x: float, y: float) -> regions.Region | None:
    return regions.detect_region(get_mask(data_dir, page), (x, y), None, _min_area(page.mm_per_unit))


# ----------------------------------------------------------------------------- kitchen counters
def page_pdf(page: Page) -> Path | None:
    d = page.drawing
    if d is None or d.kind != "pdf" or not page.has_text:
        return None
    p = Path(d.stored_path)
    return p if p.exists() else None


def needs_counter(room: Room, schedule: dict | None) -> bool:
    """Kitchens, and any room whose wall finish is 'tiles above the counter'."""
    if room.category == "kitchen":
        return True
    code = (room.finishes or {}).get("wall")
    e = (schedule or {}).get(code) if code else None
    return bool(e) and e.get("treatment") == "mixed"


def _zones(page: Page, room: Room, rules: dict) -> list:
    """Label points inside an open-plan room, tagged kitchen / not (furniture filter)."""
    out = []
    for lb in (page.analysis or {}).get("labels", []):
        pos = lb.get("pos")
        if pos and room.polygon and regions.point_in_polygon(tuple(pos), room.polygon) and lb["name"] in room.name:
            out.append((pos[0], pos[1], classify(lb["name"], rules)[0] == "kitchen"))
    return out


def measure_counter(data_dir: Path, page: Page, room: Room, settings: dict) -> None:
    """Measure the worktop run behind the counter from the drawing's vector lines (vector PDFs only).
    Sets room.counter_auto_m / counter_runs; None when it can't be measured."""
    room.counter_auto_m, room.counter_runs = None, []
    pdf = page_pdf(page)
    if pdf is None or not room.polygon or not page.mm_per_unit or (page.analysis or {}).get("units") != "pt":
        return
    a = page.analysis or {}
    segs = counters.page_segments(pdf, page.index, data_dir / "pages" / page.id)
    ms = get_mask(data_dir, page)
    res = counters.measure(room.polygon, segs, ms.base, ms.ppu, page.mm_per_unit, a.get("words"),
                           _zones(page, room, settings["rules"]))
    if res is None:
        return
    room.counter_runs = res["runs"]
    room.counter_auto_m = res["length_m"] if res["runs"] else None


def measure_counters(data_dir: Path, page: Page, settings: dict, schedule: dict | None) -> int:
    n = 0
    for room in page.rooms:
        if needs_counter(room, schedule):
            try:
                measure_counter(data_dir, page, room, settings)
            except Exception:   # a measuring problem must never block detection
                room.counter_auto_m, room.counter_runs = None, []
            n += room.counter_auto_m is not None
    return n
