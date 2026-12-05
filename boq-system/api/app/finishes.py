"""Schedule of finishes (code -> description) and per-room finish tags (F-2 / W-1 / C-1 / SK-1)."""
from __future__ import annotations

import math
import re

# code prefix -> kind. External / roof codes are kept for the schedule but not used for internal finishes.
PREFIX_KIND = {"F": "floor", "W": "wall", "C": "ceiling", "SK": "skirting", "EFF": "ext_floor", "EW": "ext_wall",
               "R": "roof", "FF": "floor", "WF": "wall", "CF": "ceiling", "S": "skirting"}
HEADING_KIND = [
    (re.compile(r"EXTERNAL\s+FLOOR", re.I), "ext_floor"), (re.compile(r"EXTERNAL\s+WALL", re.I), "ext_wall"),
    (re.compile(r"\bFLOOR", re.I), "floor"), (re.compile(r"\bWALL", re.I), "wall"),
    (re.compile(r"CEILING", re.I), "ceiling"), (re.compile(r"SKIRTING", re.I), "skirting"),
    (re.compile(r"ROOF", re.I), "roof"),
]
CODE_AT_START = re.compile(r"^\s*(EFF|EW|SK|FF|WF|CF|F|W|C|R|S)\s*-\s*(\d{1,2})\b\s*(.*)$")
CODE_ANY = re.compile(r"(?<![A-Z0-9])(EFF|EW|SK|F|W|C|R)\s?-\s?(\d{1,2})(?![0-9])")
INTERNAL_KINDS = ("floor", "wall", "ceiling", "skirting")


def norm_code(prefix: str, num: str) -> str:
    return f"{prefix.upper()}-{int(num)}"


def wall_treatment(description: str) -> str:
    """tile | paint | mixed (tiles above counter + paint elsewhere) | other.
    'Tiles on a render base' is tiling; render only counts as a paint finish when no tile is mentioned."""
    d = description.upper()
    tile = bool(re.search(r"\bTILE|CERAMIC|PORCELAIN|MOSAIC|MARBLE|STONE|CLADDING|GRANITE", d))
    paint = bool(re.search(r"PAINT|EMULSION|WALLPAPER", d))
    if tile and paint:
        return "mixed"
    if tile:
        return "tile"
    return "paint" if paint or re.search(r"RENDER|PLASTER", d) else "other"


def _kind_for(prefix: str, heading_kind: str | None) -> str:
    kind = PREFIX_KIND.get(prefix.upper(), "other")
    if heading_kind and heading_kind.startswith("ext") and kind in ("floor", "wall"):
        return heading_kind
    return kind


def parse_schedule(lines: list[dict]) -> list[dict]:
    """Find schedule entries ('F - 1  APPROVED GRANITE TILE ...'). The description is the text right of the
    code on the same row plus the following rows of that column, until the next code or heading.
    Returns [{code, kind, description, treatment?}] (empty unless at least 3 codes are found)."""
    hz = [L for L in lines if abs(L.get("dir", (1, 0))[0]) > 0.9]
    hz.sort(key=lambda L: (L["bbox"][1], L["bbox"][0]))
    rows: list[list[dict]] = []
    for L in hz:
        if rows and abs(rows[-1][0]["bbox"][1] - L["bbox"][1]) < 2.5:
            rows[-1].append(L)
        else:
            rows.append([L])
    entries, cur, heading_kind = [], None, None
    saw_finish_heading = False
    for row in rows:
        row.sort(key=lambda L: L["bbox"][0])
        i = 0
        while i < len(row):
            L = row[i]
            t = L["text"].strip()
            m = CODE_AT_START.match(t)
            if m:
                rest = [m.group(3)] if m.group(3) else []
                # the description usually sits right of the code on the same row
                j = i + 1
                while j < len(row) and row[j]["bbox"][0] - L["bbox"][2] < 60 and not CODE_AT_START.match(row[j]["text"]):
                    rest.append(row[j]["text"].strip())
                    j += 1
                desc_x = row[i + 1]["bbox"][0] if j > i + 1 else None
                cur = {"code": norm_code(m.group(1), m.group(2)), "kind": _kind_for(m.group(1), heading_kind),
                       "description": " ".join(rest), "x": L["bbox"][0], "bottom": L["bbox"][3],
                       "size": L.get("size", 7), "desc_x": desc_x}
                entries.append(cur)
                i = j
                continue
            up = t.upper()
            x0 = L["bbox"][0]
            is_heading = (re.search(r"FINISH|SKIRTING", up) and len(up) < 40 and not re.search(r"\d", up) and
                          (cur is None or cur["desc_x"] is None or x0 < cur["desc_x"] - 5))
            if is_heading:
                saw_finish_heading = True
                for rx, k in HEADING_KIND:
                    if rx.search(up):
                        heading_kind = k
                        break
                cur = None
            elif cur is not None:
                gap = L["bbox"][1] - cur["bottom"]
                col = cur["desc_x"] if cur["desc_x"] is not None else cur["x"]
                if abs(x0 - col) < 8 and -1 <= gap <= 1.8 * cur["size"]:
                    cur["description"] = (cur["description"] + " " + t).strip()
                    cur["bottom"] = L["bbox"][3]
                    if cur["desc_x"] is None:
                        cur["desc_x"] = x0
                elif gap > 1.8 * cur["size"]:
                    cur = None
            i += 1
    out, seen = [], set()
    for e in entries:
        desc = re.sub(r"\s+", " ", e["description"]).strip(" .")
        # tag boxes on plans ('F-2 W-1') look like entries; a schedule line has real words after the code
        if not desc or e["code"] in seen or len(re.findall(r"[A-Za-z]{3,}", CODE_ANY.sub(" ", desc))) < 2:
            continue
        # door / window schedules use the same 'W-1' style codes
        if re.search(r"\b(WINDOW|DOOR|GLASS|GLAZING|SHUTTER|LOUVRE)\b", desc, re.I) and e["kind"] == "wall":
            continue
        seen.add(e["code"])
        item = {"code": e["code"], "kind": e["kind"], "description": desc}
        if e["kind"] == "wall":
            item["treatment"] = wall_treatment(desc)
        out.append(item)
    kinds = {e["kind"] for e in out if e["kind"] in INTERNAL_KINDS}
    if len(out) < 3 or (len(kinds) < 2 and not saw_finish_heading):
        return []
    return out


def find_tags(lines: list[dict]) -> list[dict]:
    """Finish codes written on plans (in tag boxes next to room names) with an estimated position."""
    tags = []
    for L in lines:
        t = L["text"]
        if len(t) > 40:
            continue
        ms = list(CODE_ANY.finditer(t))
        if not ms:
            continue
        x0, y0, x1, y1 = L["bbox"]
        dx, dy = L.get("dir", (1, 0))
        n = max(len(t), 1)
        for m in ms:
            f = (m.start() + m.end()) / 2 / n  # position along the line
            if abs(dx) >= abs(dy):
                px = x0 + (x1 - x0) * (f if dx > 0 else 1 - f)
                py = (y0 + y1) / 2
            else:
                px = (x0 + x1) / 2
                py = y0 + (y1 - y0) * (f if dy > 0 else 1 - f)
            tags.append({"code": norm_code(m.group(1), m.group(2)), "pos": [round(px, 1), round(py, 1)]})
    return tags


def kind_of(code: str) -> str | None:
    return PREFIX_KIND.get(code.split("-")[0])


def assign_room_tags(tags: list[dict], label_pos: list[float], polygon: list[list[float]] | None,
                     inside, radius: float = 40.0) -> dict:
    """Pick one code per kind for a room. Anchor on the floor/ceiling code nearest the room name (tag boxes
    sit next to the name), then take the other kinds nearest to that anchor. A room with only a 'W-3'
    nearby (window tag on some sets) gets nothing."""
    def dist(a, b):
        return math.hypot(a[0] - b[0], a[1] - b[1])

    # tag boxes belong to the room name, so distance to the label decides; the outline (which may be
    # imperfect) only breaks ties between two candidate boxes
    near = [t for t in tags if dist(t["pos"], label_pos) <= radius]
    anchors = [t for t in near if kind_of(t["code"]) in ("floor", "ceiling", "ext_floor")]
    if not anchors:
        return {}

    def anchor_rank(t):
        ins = bool(polygon) and len(polygon) >= 3 and inside(tuple(t["pos"]), polygon)
        return (0 if ins else 1, dist(t["pos"], label_pos))
    anchor = min(anchors, key=lambda t: (anchor_rank(t)[1] + (0 if anchor_rank(t)[0] == 0 else 6)))
    group = [t for t in near if dist(t["pos"], anchor["pos"]) <= radius * 0.6]
    out = {}
    for kind in ("floor", "wall", "ceiling", "skirting"):
        opts = [t for t in group if kind_of(t["code"]) == kind or
                (kind == "floor" and kind_of(t["code"]) == "ext_floor") or
                (kind == "wall" and kind_of(t["code"]) == "ext_wall")]
        if opts:
            out[kind] = min(opts, key=lambda t: dist(t["pos"], anchor["pos"]))["code"]
    return out if ("floor" in out or "ceiling" in out) and len(out) >= 2 else {}
