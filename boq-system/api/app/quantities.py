"""Room measurements -> finish quantities -> POMI-style BOQ items, plus readiness checks."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

from . import shares
from .db import Page, Project, Room
from .i18n import T
from .rules import merged_settings

ITEM_UNIT = {"F.4.1": "m"}  # everything else m2


@dataclass
class RoomQty:
    id: str
    page_id: str
    name: str
    category: str
    level: str
    area_m2: float | None
    perimeter_m: float | None
    height_m: float | None
    doors: int
    area_source: str
    floor_item: str | None = None
    wall_tile_m2: float | None = None
    wall_paint_m2: float | None = None
    skirting_m: float | None = None
    ceiling_m2: float | None = None
    waterproof_m2: float | None = None
    finishes: dict = field(default_factory=dict)       # {floor, wall, ceiling, skirting} codes
    counter_length_m: float | None = None
    counter_band: bool = False                         # wall finish is 'tiles above counter'
    counter_assumed: bool = False                      # ... and no counter length given (perimeter used)
    counter_source: str = ""                           # manual | drawing | assumed
    shares: list = field(default_factory=list)         # priced shares of a divided shared floor
    split_error: str = ""                              # divider set but not usable (why)
    split_estimated: bool = False                      # divider proposed by the app, not confirmed
    wall_transition: list = field(default_factory=list)  # one floor, two wall finishes: change not yet marked
    contributions: dict = field(default_factory=dict)  # item key -> qty


def _r(v: float | None, n: int = 2) -> float | None:
    return None if v is None else round(v, n)


def room_area_perimeter(room: Room, page: Page) -> tuple[float | None, float | None, str]:
    """Effective (area m2, perimeter m, source). Manual > polygon (needs scale) > label size."""
    if room.manual_area_m2 is not None:
        per = room.manual_perimeter_m
        if per is None and room.polygon and page.mm_per_unit:
            per = room.poly_perimeter_units * page.mm_per_unit / 1000
        if per is None and room.label_dims_mm:
            per = 2 * (room.label_dims_mm[0] + room.label_dims_mm[1]) / 1000
        return room.manual_area_m2, per, "manual"
    if room.polygon and page.mm_per_unit and room.poly_area_units > 0 and room.area_source != "label":
        k = page.mm_per_unit / 1000.0
        area = room.poly_area_units * k * k - (room.deduction_m2 or 0)
        return max(area, 0.0), room.poly_perimeter_units * k, "polygon"
    if room.label_dims_mm:
        a, b = room.label_dims_mm
        return max(a * b / 1e6 - (room.deduction_m2 or 0), 0.0), 2 * (a + b) / 1000, "label"
    return None, None, "none"


def compute_room(room: Room, page: Page, s: dict, schedule: dict | None = None) -> RoomQty:
    """Quantities for one room. With finish codes (from the plan's tag boxes or set by hand) each finish
    goes to its own code item; without them the generic wet/dry rules apply."""
    schedule = schedule or {}
    fin = room.finishes or {}
    area, per, src = room_area_perimeter(room, page)
    H = room.height_m if room.height_m is not None else s.get("ceiling_height_m")
    doors = room.doors if room.doors is not None else int(s.get("default_doors_per_room") or 0)
    rq = RoomQty(room.id, room.page_id, room.name, room.category, page.level or page.title, _r(area), _r(per),
                 H, doors, src)
    rq.finishes = dict(fin)
    rq.counter_length_m = room.counter_length_m if room.counter_length_m is not None else room.counter_auto_m
    rq.counter_source = "manual" if room.counter_length_m is not None else "drawing" if room.counter_auto_m is not None else ""
    if area is None or room.category == "excluded":
        return rq
    sp = room.split or {}
    if sp.get("line") and sp.get("shares") and len(sp["shares"]) == 2:
        try:
            geo = shares.split(room.polygon or [], sp["line"], sp.get("markers") or [])
        except shares.SplitError as e:
            rq.split_error = str(e)
        else:
            _fill_shares(rq, room, sp, geo, area, per, H, doors, s, schedule)
            rq.split_estimated = bool(sp.get("estimated"))
            return rq
    if not room.reviewed:
        from .detect import wall_transition   # detect imports the drawing stack; load it only when needed
        rq.wall_transition = wall_transition(page, room) or []
    _fill(rq, area, per, rq.finishes, room.category, doors, H, s, schedule)
    return rq


def _fill_shares(rq: RoomQty, room: Room, sp: dict, geo: dict, area: float, per: float | None, H, doors,
                 s: dict, schedule: dict) -> None:
    """Two priced shares of one footprint: floor/ceiling areas split by the divider (the second share is the
    residual), wall length per share without the divider. Totals equal the whole footprint exactly."""
    a0, a1 = shares.share_areas(area, geo["area_ratio"])
    wr = geo["wall_ratio"]
    wsum = (wr[0] + wr[1]) or 1.0
    counter_share = None
    out = []
    for i, sh in enumerate(sp["shares"]):
        fin = {k: v for k, v in (sh.get("finishes") or {}).items() if v}
        cat = sh.get("category") or room.category
        wcode = fin.get("wall")
        if counter_share is None and ((schedule.get(wcode) or {}).get("treatment") == "mixed" or cat == "kitchen"):
            counter_share = i
        parts = room.name.split(" / ")
        name = sh.get("name") or (parts[i] if len(parts) == 2 else f"{room.name} ({i + 1})")
        sq = RoomQty(rq.id, rq.page_id, name, cat, rq.level, (a0, a1)[i], _r(per * wr[i]) if per is not None else None, H,
                     doors, rq.area_source)
        sq.finishes = fin
        if i == counter_share:
            sq.counter_length_m, sq.counter_source = rq.counter_length_m, rq.counter_source
        else:
            sq.counter_length_m, sq.counter_source = None, ""
        _fill(sq, (a0, a1)[i], per * wr[i] if per is not None else None, fin, cat, doors * wr[i] / wsum, H, s,
              schedule)
        out.append(sq)
    for sq in out:
        for k, q in sq.contributions.items():
            rq.contributions[k] = rq.contributions.get(k, 0.0) + q
        for k in ("wall_tile_m2", "wall_paint_m2", "skirting_m", "ceiling_m2", "waterproof_m2"):
            v = getattr(sq, k)
            if v is not None:
                setattr(rq, k, _r((getattr(rq, k) or 0.0) + v))
        rq.counter_band = rq.counter_band or sq.counter_band
        if sq.counter_assumed:
            rq.counter_assumed, rq.counter_source = True, "assumed"
    rq.floor_item = out[0].floor_item
    rq.shares = [{"name": sq.name, "category": sq.category, "finishes": sq.finishes, "area_m2": sq.area_m2,
                  "wall_length_m": sq.perimeter_m, "wall_tile_m2": sq.wall_tile_m2,
                  "wall_paint_m2": sq.wall_paint_m2, "skirting_m": _r(sq.skirting_m),
                  "ceiling_m2": sq.ceiling_m2, "counter": sq.counter_band} for sq in out]


def _fill(rq: RoomQty, area: float, per: float | None, fin: dict, cat: str, doors: float, H, s: dict,
          schedule: dict) -> None:
    dw, dh = float(s.get("door_width_m") or 0), float(s.get("door_height_m") or 0)
    min_void = float(s.get("min_void_deduction_m2") or 0)
    if cat == "external" and not s.get("include_external"):
        return

    door_open_len = doors * dw

    def wall_area(height: float | None) -> float | None:
        if height is None or per is None:
            return None
        ded = doors * dw * min(dh, height)
        if dw * min(dh, height) <= min_void:
            ded = 0.0
        return max(per * height - ded, 0.0)

    c = rq.contributions
    if cat == "external":
        key = f"FL:{fin['floor']}" if fin.get("floor") else "F.1.4"
        c[key] = area
        rq.floor_item = key
        return

    wet_floor = cat == "wet" or (cat == "kitchen" and s.get("kitchen_floor_as_wet"))
    if wet_floor and per is not None:
        up = float(s.get("waterproof_upturn_m") or 0)
        rq.waterproof_m2 = area + max(per - door_open_len, 0) * up
        c["F.2.1"] = rq.waterproof_m2
    if fin.get("floor"):
        key = f"FL:{fin['floor']}"
    else:
        key = "F.1.1" if wet_floor else "F.1.3" if cat == "kitchen" else "F.1.2"
    c[key] = area
    rq.floor_item = key

    if fin:
        _coded_walls_ceiling(rq, fin, schedule, cat, area, per, H, door_open_len, wall_area, s)
        for k in ("wall_tile_m2", "wall_paint_m2", "skirting_m", "ceiling_m2", "waterproof_m2"):
            setattr(rq, k, _r(getattr(rq, k)))
        return

    tile_h = None
    tile_code = None
    if cat == "wet":
        tile_h = s.get("wet_wall_tile_height_m") or H
        tile_code = "F.3.1"
    elif cat == "kitchen" and s.get("kitchen_wall_finish") == "tile":
        tile_h = s.get("kitchen_wall_tile_height_m") or H
        tile_code = "F.3.2"
    if tile_code:
        if tile_h is not None and H is not None:
            tile_h = min(tile_h, H)
        rq.wall_tile_m2 = wall_area(tile_h)
        if rq.wall_tile_m2 is not None:
            c[tile_code] = rq.wall_tile_m2
        if H is not None and tile_h is not None and H - tile_h > 0.01 and per is not None:
            # paint above tiles (door heads above tile line are ignored: small)
            rq.wall_paint_m2 = per * (H - tile_h)
            c["F.3.3"] = rq.wall_paint_m2
    elif cat == "kitchen" and s.get("kitchen_wall_finish") == "other":
        pass
    else:
        rq.wall_paint_m2 = wall_area(H)
        if rq.wall_paint_m2 is not None:
            c["F.3.3"] = rq.wall_paint_m2

    # skirting where walls are not tiled down to the floor
    if not tile_code and per is not None:
        rq.skirting_m = max(per - door_open_len, 0.0)
        c["F.4.1"] = rq.skirting_m

    rq.ceiling_m2 = area
    c["F.5.1" if cat in ("wet", "kitchen") else "F.5.2"] = area
    for k in ("wall_tile_m2", "wall_paint_m2", "skirting_m", "ceiling_m2", "waterproof_m2"):
        setattr(rq, k, _r(getattr(rq, k)))


def _coded_walls_ceiling(rq: RoomQty, fin: dict, schedule: dict, cat: str, area: float, per: float | None,
                         H: float | None, door_open_len: float, wall_area, s: dict) -> None:
    c = rq.contributions
    wcode = fin.get("wall")
    if wcode:
        treat = (schedule.get(wcode) or {}).get("treatment") or ("tile" if cat == "wet" else "paint")
        if treat == "tile":
            tile_h = s.get("wet_wall_tile_height_m") if cat == "wet" else \
                s.get("kitchen_wall_tile_height_m") if cat == "kitchen" else None
            tile_h = tile_h or H
            if tile_h is not None and H is not None:
                tile_h = min(tile_h, H)
            rq.wall_tile_m2 = wall_area(tile_h)
            if rq.wall_tile_m2 is not None:
                c[f"WT:{wcode}"] = rq.wall_tile_m2
            if H is not None and tile_h is not None and H - tile_h > 0.01 and per is not None:
                rq.wall_paint_m2 = per * (H - tile_h)
                c["F.3.3"] = rq.wall_paint_m2
        elif treat == "mixed":
            band = float(s.get("counter_tile_band_m") or 0)
            rq.counter_band = True
            if per is not None and H is not None:
                band = min(band, H)
                run = rq.counter_length_m
                if run is None:
                    # no worktop length yet: band around the whole room (upper bound), flagged for review
                    rq.counter_assumed = True
                    rq.counter_source = "assumed"
                    run = per
                else:   # a measured or typed run never covers more wall than the room has
                    run = min(max(run, 0.0), max(per - door_open_len, 0.0))
                rq.wall_tile_m2 = run * band
                full = wall_area(H) or 0.0
                rq.wall_paint_m2 = max(full - rq.wall_tile_m2, 0.0)
                c[f"WT:{wcode}"] = rq.wall_tile_m2
                if rq.wall_paint_m2:
                    c[f"WP:{wcode}"] = rq.wall_paint_m2
        else:
            rq.wall_paint_m2 = wall_area(H)
            if rq.wall_paint_m2 is not None:
                c[f"WP:{wcode}"] = rq.wall_paint_m2
    if fin.get("skirting") and per is not None:
        rq.skirting_m = max(per - door_open_len, 0.0)
        c[f"SK:{fin['skirting']}"] = rq.skirting_m
    rq.ceiling_m2 = area
    if fin.get("ceiling"):
        c[f"CL:{fin['ceiling']}"] = area
    else:
        c["F.5.1" if cat in ("wet", "kitchen") else "F.5.2"] = area


KEY_SECTION = {"FL": "F.1", "WT": "F.3", "WP": "F.3", "SK": "F.4", "CL": "F.5"}


def _section(key: str) -> str:
    return KEY_SECTION.get(key.split(":")[0], key[:3])


def _sort_key(key: str):
    # within a section: coded items first (by code), then the generic items
    if ":" in key:
        kind, code = key.split(":", 1)
        pre, _, num = code.partition("-")
        return (_section(key), 0, pre, int(num) if num.isdigit() else 0, {"WT": 0, "WP": 1}.get(kind, 0))
    return (_section(key), 1, key, 0, 0)


def _coded_description(key: str, schedule: dict, tr: dict, s: dict) -> str:
    kind, code = key.split(":", 1)
    e = schedule.get(code) or {}
    desc = e.get("description") or tr["code_missing"]
    if kind == "WT" and e.get("treatment") == "mixed":
        prefix = tr["code_kind"]["WT_band"].format(h=f"{float(s.get('counter_tile_band_m') or 0):.2f}")
    elif kind == "WP" and e.get("treatment") == "mixed":
        prefix = tr["code_kind"]["WP_rest"]
    else:
        prefix = tr["code_kind"][kind]
    if tr is T["ar"]:
        # no brackets in Arabic: they reorder badly where Arabic meets the English specification text
        return f"{prefix} {code} — {desc}"
    return f"{prefix} ({code}): {desc}"


def _sheet_name(page: Page) -> str:
    t = page.title or page.level or "Sheet"
    return f"{t} (p.{page.index + 1})"


def build_boq(project: Project, lang: str = "en") -> dict:
    s = merged_settings(project.settings)
    schedule = project.finishes or {}
    tr = T.get(lang, T["en"])
    pages = [p for d in project.drawings for p in d.pages]
    rooms_out: list[RoomQty] = []
    issues: list[dict] = []
    totals: dict[str, float] = {}
    room_pages = set()
    unnamed = no_area = unreviewed = 0
    for p in pages:
        if not p.include:
            continue
        for r in p.rooms:
            rq = compute_room(r, p, s, schedule)
            rooms_out.append(rq)
            if r.category != "excluded":
                room_pages.add(p.id)
                if not r.name.strip():
                    unnamed += 1
                if rq.area_m2 is None:
                    no_area += 1
                if not r.reviewed:
                    unreviewed += 1
            for code, q in rq.contributions.items():
                totals[code] = totals.get(code, 0.0) + q

    for p in pages:
        if p.id not in room_pages:
            continue
        if not p.mm_per_unit:
            if any(r.polygon and r.manual_area_m2 is None and not r.label_dims_mm for r in p.rooms):
                issues.append({"code": "scale_missing", "severity": "error", "page_id": p.id,
                               "text": tr["issues"]["scale_missing"].format(sheet=_sheet_name(p))})
        elif not p.scale_confirmed:
            issues.append({"code": "scale_unconfirmed", "severity": "warning", "page_id": p.id,
                           "text": tr["issues"]["scale_unconfirmed"].format(how=tr["scale_src"].get(p.scale_source, p.scale_source),
                                                                           sheet=_sheet_name(p))})
    any_wall_room = any(rq.category in ("wet", "kitchen", "dry") and rq.area_m2 is not None for rq in rooms_out)
    if any_wall_room and s.get("ceiling_height_m") in (None, "") and \
            any(rq.height_m is None for rq in rooms_out if rq.category in ("wet", "kitchen", "dry")):
        issues.append({"code": "ceiling_height_missing", "severity": "error",
                       "text": tr["issues"]["ceiling_height_missing"]})
    if not rooms_out:
        issues.append({"code": "no_rooms", "severity": "error", "text": tr["issues"]["no_rooms"]})
    if unnamed:
        issues.append({"code": "room_unnamed", "severity": "error", "text": tr["issues"]["room_unnamed"].format(n=unnamed)})
    if no_area:
        issues.append({"code": "room_no_area", "severity": "error", "text": tr["issues"]["room_no_area"].format(n=no_area)})
    used_codes = {code for rq in rooms_out for k in rq.contributions if ":" in k for code in [k.split(":", 1)[1]]}
    missing = sorted(c for c in used_codes if c not in schedule)
    if missing:
        issues.append({"code": "finish_code_unknown", "severity": "warning",
                       "text": tr["issues"]["finish_code_unknown"].format(codes=", ".join(missing))})
    no_counter = [rq for rq in rooms_out if rq.counter_assumed]
    if no_counter:
        issues.append({"code": "counter_missing", "severity": "warning",
                       "text": tr["issues"]["counter_missing"].format(
                           n=len(no_counter), names=", ".join(rq.name for rq in no_counter[:6]))})
    est = [rq for rq in rooms_out if rq.split_estimated]
    if est:
        issues.append({"code": "split_estimated", "severity": "warning",
                       "text": tr["issues"]["split_estimated"].format(
                           n=len(est), names=", ".join(rq.name for rq in est[:6]))})
    trans = [rq for rq in rooms_out if rq.wall_transition]
    if trans:
        def _desc(rq):
            a, b = rq.wall_transition
            used = (rq.finishes or {}).get("wall") or "-"
            return tr["issues"]["wall_transition_room"].format(
                room=rq.name, a=a["name"], wa=a["finishes"].get("wall") or "-",
                b=b["name"], wb=b["finishes"].get("wall") or "-", used=used)
        issues.append({"code": "wall_transition", "severity": "warning",
                       "text": tr["issues"]["wall_transition"].format(
                           n=len(trans), rooms="; ".join(_desc(rq) for rq in trans[:6]))})
    bad = [rq for rq in rooms_out if rq.split_error]
    if bad:
        issues.append({"code": "split_invalid", "severity": "error",
                       "text": tr["issues"]["split_invalid"].format(
                           names=", ".join(f"{rq.name} ({rq.split_error})" for rq in bad[:6]))})
    if schedule:
        uncoded = [rq for rq in rooms_out
                   if rq.category in ("wet", "kitchen", "dry") and rq.area_m2 is not None and not rq.finishes]
        if uncoded:
            issues.append({"code": "room_no_finish", "severity": "warning",
                           "text": tr["issues"]["room_no_finish"].format(n=len(uncoded))})
    if unreviewed:
        issues.append({"code": "rooms_unreviewed", "severity": "warning",
                       "text": tr["issues"]["rooms_unreviewed"].format(n=unreviewed)})

    finish = tr["finish"].get(s.get("dry_floor_finish") or "other", tr["finish"]["other"])
    fmt = {"finish": finish, "upturn": f"{float(s.get('waterproof_upturn_m') or 0):.2f}",
           "h": int(s.get("skirting_height_mm") or 100)}
    items = []
    grand = 0.0
    has_amount = False
    counters: dict[str, int] = {}
    for key in sorted(totals, key=_sort_key):
        sec = _section(key)
        counters[sec] = counters.get(sec, 0) + 1
        code = f"{sec}.{counters[sec]}"
        ov = (project.items or {}).get(key, {})
        qty = round(totals[key], 2)
        waste = ov.get("wastage")
        rate = ov.get("rate")
        qty_t = round(qty * (1 + (waste or 0) / 100.0), 2)
        amount = round(qty_t * rate, 2) if rate is not None else None
        if amount is not None:
            grand += amount
            has_amount = True
        if ":" in key:
            desc = ov.get(f"description_{lang}") or _coded_description(key, schedule, tr, s)
            unit = "m" if key.startswith("SK:") else "m2"
        else:
            desc = ov.get(f"description_{lang}") or tr["items"][key].format(**fmt)
            unit = ITEM_UNIT.get(key, "m2")
        items.append({
            "key": key, "finish_code": key.split(":", 1)[1] if ":" in key else None,
            "code": code, "section": sec, "section_name": tr["sections"][sec],
            "description": desc, "unit": unit, "unit_label": tr["units"][unit],
            "qty": qty, "wastage": waste, "qty_total": qty_t, "rate": rate, "amount": amount,
            "rooms": [{"id": rq.id, "name": rq.name, "qty": round(rq.contributions[key], 2)}
                      for rq in rooms_out if key in rq.contributions],
        })

    a = tr["assume"]
    tile_h = s.get("wet_wall_tile_height_m")
    assumptions = [
        a["net"],
        a["void"].format(v=s.get("min_void_deduction_m2")),
        a["door"].format(n=s.get("default_doors_per_room"), w=s.get("door_width_m"), h=s.get("door_height_m")),
        a["wet_tile"].format(h=f"{tile_h} m" if tile_h else a["full"]),
        a["upturn"].format(u=s.get("waterproof_upturn_m")),
    ]
    if any(e.get("treatment") == "mixed" for e in schedule.values()):
        assumptions.append(a["band"].format(h=s.get("counter_tile_band_m")))
        drawn = [rq for rq in rooms_out if rq.counter_band and rq.counter_source == "drawing"]
        if drawn:
            assumptions.append(a["band_drawing"].format(n=len(drawn), names=", ".join(rq.name for rq in drawn[:6])))
    return {
        "lang": lang,
        "currency": project.currency,
        "settings": s,
        "items": items,
        "rooms": [asdict(r) for r in rooms_out],
        "issues": issues,
        "assumptions": assumptions,
        "ready": not any(i["severity"] == "error" for i in issues),
        "total": round(grand, 2) if has_amount else None,
    }
