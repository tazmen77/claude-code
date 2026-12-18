"""Drawing ingestion: render pages, extract text with coordinates, find scale hints and room labels."""
from __future__ import annotations

import re
import shutil
from collections import Counter
from pathlib import Path

import pymupdf
from PIL import Image

from .finishes import find_tags, parse_schedule
from .rules import all_room_keywords

MAX_RENDER_PX = 6000      # long side of the analysis/viewer raster
TARGET_ZOOM = 3.0         # ~216 dpi for vector pages
COMMON_SCALES = {10, 20, 25, 50, 75, 100, 125, 150, 200, 250, 300, 400, 500, 1000}
PT_TO_MM = 25.4 / 72.0

DIMS_RE = re.compile(r"(\d{1,5}(?:[.,]\d{1,3})?)\s*(?:MM?)?\s*[xX×*]\s*(\d{1,5}(?:[.,]\d{1,3})?)(?:\s*MM?\b)?")
TAG_RE = re.compile(r"\s+\b[A-Z]{1,3}-?\d{1,2}[A-Z]?\b")  # finish / door / window tags: R-1, EW-1, D2
AREA_RE = re.compile(r"(\d{1,4}(?:[.,]\d{1,2})?)\s*(?:M2|M²|SQ\.?M|SQM|م2|م²)", re.I)
SCALE_RE = re.compile(r"(?<![\d.])1\s*:\s*(\d{1,4})(?![\d.])")
LEVEL_RE = re.compile(r"\b(BASEMENT|GROUND|FIRST|SECOND|THIRD|FOURTH|MEZZANINE|TYPICAL|UPPER ROOF|ROOF DECK|ROOF|"
                      r"PENTHOUSE|UPPER|LOWER|\d+(?:ST|ND|RD|TH))\s*(?:FLOOR|LEVEL|PLAN)\b(?:\s+PLAN)?")
TITLE_NOISE = re.compile(r"\b(DETAIL|DETAILS|SECTION|ELEVATION|SCHEDULE|NOTES?|TYPICAL|LEGEND|DRAWING|PROJECT|LEVEL|SLAB|"
                         r"FFL|TOS|REVIEW|APPROVAL|STAMP|TOTAL|PLAN|LAYOUT|PROPERTY|"
                         r"CLIENT|CONSULTANT|CONTRACTOR|REVISION|SHEET|TITLE|SCALE|DATE|CHECKED|APPROVED)\b")


def page_dir(data_dir: Path, page_id: str) -> Path:
    d = data_dir / "pages" / page_id
    d.mkdir(parents=True, exist_ok=True)
    return d


def _to_float(s: str) -> float:
    return float(s.replace(",", "."))


def parse_dims(text: str) -> list[float] | None:
    """'1800x2000' -> [1800, 2000] mm; '3.60X4.20' -> [3600, 4200] mm."""
    m = DIMS_RE.search(text)
    if not m:
        return None
    a, b = _to_float(m.group(1)), _to_float(m.group(2))
    if a <= 0 or b <= 0:
        return None
    if a < 50 and b < 50:  # metres
        a, b = a * 1000, b * 1000
    elif a < 300 or b < 300:  # centimetres are rare on GCC drawings; treat values < 300 as cm
        a, b = (a * 10 if a < 300 else a), (b * 10 if b < 300 else b)
    if not (300 <= a <= 60000 and 300 <= b <= 60000):
        return None
    return [round(a), round(b)]


def _lines_from_dict(page: pymupdf.Page) -> list[dict]:
    """Text lines in display space with reading direction and font size (handles rotated labels)."""
    mat = page.rotation_matrix
    rot = page.rotation != 0
    out = []
    for blk in page.get_text("dict")["blocks"]:
        for ln in blk.get("lines", []):
            text = "".join(sp["text"] for sp in ln["spans"]).strip()
            if not text:
                continue
            r = pymupdf.Rect(ln["bbox"])
            dx, dy = ln["dir"]
            if rot:
                r = r * mat
                p0, p1 = pymupdf.Point(0, 0) * mat, pymupdf.Point(dx, dy) * mat
                dx, dy = p1.x - p0.x, p1.y - p0.y
            size = max(sp["size"] for sp in ln["spans"])
            sp0 = max(ln["spans"], key=lambda sp: len(sp["text"].strip()))
            out.append({"text": " ".join(text.split()), "bbox": [r.x0, r.y0, r.x1, r.y1],
                        "dir": (round(dx, 2), round(dy, 2)), "size": size,
                        "style": (round(size, 1), sp0.get("font", ""), sp0.get("color", 0))})
    return out


def _frame(L: dict) -> tuple[float, float, float]:
    """Line centre in its own reading frame: u along the text, v towards the next line; half length along u."""
    dx, dy = L["dir"]
    x0, y0, x1, y1 = L["bbox"]
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    u = cx * dx + cy * dy
    v = -cx * dy + cy * dx
    half = abs((x1 - x0) * dx) / 2 + abs((y1 - y0) * dy) / 2
    return u, v, half


def _build_labels(cand: list[dict], accept, exclude: set) -> tuple[list[dict], set]:
    """Chain stacked lines per reading direction into labels; accept(name, chain) decides what's a room."""
    by_dir: dict = {}
    for c in cand:
        if c["id"] not in exclude:
            by_dir.setdefault(c["dir"], []).append(c)
    labels, used_ids = [], set()
    for group in by_dir.values():
        group.sort(key=lambda c: c["v"])
        used = [False] * len(group)
        for i, c in enumerate(group):
            if used[i]:
                continue
            chain = [c]
            used[i] = True
            last = c
            while not (last["dims"] or last["area"]):
                nxt = None
                for j in range(len(group)):
                    if used[j]:
                        continue
                    d = group[j]
                    dv = d["v"] - last["v"]
                    if not (0 < dv <= 1.6 * max(last["size"], d["size"])):
                        continue
                    centred = abs(d["u"] - last["u"]) <= max(last["half"], d["half"]) * 0.6 + last["size"]
                    aligned = abs((d["u"] - d["half"]) - (last["u"] - last["half"])) <= last["size"]
                    if centred or aligned:
                        if nxt is None or dv < nxt[1]:
                            nxt = (j, dv)
                if nxt is None:
                    break
                d = group[nxt[0]]
                # a new room name right under a complete one is a different label unless tightly spaced
                if d["kw"] and any(x["kw"] for x in chain) and nxt[1] > 1.35 * last["size"]:
                    break
                used[nxt[0]] = True
                chain.append(d)
                last = d
            name_parts, dims, area = [], None, None
            for x in chain:
                t = AREA_RE.sub("", DIMS_RE.sub("", x["up"]))
                t = re.sub(r"[()\[\]]", " ", t).strip(" -:,")
                if t:
                    name_parts.append(t)
                dims = dims or x["dims"]
                if x["area"] and area is None:
                    area = _to_float(x["area"].group(1))
            name = re.sub(r"\s{2,}", " ", " ".join(name_parts)).strip()
            name = TAG_RE.sub("", " " + name).strip() or name
            if not name or not accept(name, chain):
                # release the follower lines: a size line may belong to a chain started above
                for x in chain[1:]:
                    used[group.index(x)] = False
                continue
            used_ids.update(x["id"] for x in chain)
            x0 = min(x["bbox"][0] for x in chain)
            y0 = min(x["bbox"][1] for x in chain)
            x1 = max(x["bbox"][2] for x in chain)
            y1 = max(x["bbox"][3] for x in chain)
            labels.append({"name": name, "dims_mm": dims, "area_m2": area, "bbox": [x0, y0, x1, y1],
                           "pos": [(x0 + x1) / 2, (y0 + y1) / 2], "dir": list(c["dir"]),
                           "style": chain[0].get("style")})
    return labels, used_ids


def find_room_labels(lines: list[dict], rules: dict) -> list[dict]:
    """Room labels from text lines.

    Pass 1: stacked lines ('MASTER' / 'BEDROOM' / '4000x3600') are chained in the label's own reading
    direction (rotated labels are common on GCC plans) and kept when the name contains a room keyword.
    Pass 2: the text style (font, size, colour) of those labels is learned, and other short all-caps
    names in the same style are taken as rooms too ('GAMING AREA', 'COFFEE CORNER'), so the keyword list
    doesn't have to know every room name.
    """
    keywords = all_room_keywords(rules)
    kw_re = re.compile(r"(?<![A-Z0-9\u0600-\u06FF])(" + "|".join(re.escape(k) for k in keywords) +
                       r")(?![A-Z\u0600-\u06FF])")
    cand = []
    for i, L in enumerate(lines):
        up = L["text"].upper()
        if len(up) > 40 or len(up.split()) > 6 or TITLE_NOISE.search(up):
            continue
        if len(re.findall(r"[A-Z\u0600-\u06FF]", up)) < 2 and not DIMS_RE.search(up):
            continue
        u, v, half = _frame(L)
        cand.append({**L, "id": i, "up": up, "u": u, "v": v, "half": half, "dims": parse_dims(up),
                     "area": AREA_RE.search(up), "kw": bool(kw_re.search(DIMS_RE.sub("", up)))})
    labels, used = _build_labels(cand, lambda name, chain: bool(kw_re.search(name)), set())
    styles = {}
    for lb in labels:
        if lb.get("style"):
            styles[lb["style"]] = styles.get(lb["style"], 0) + 1
    styles = {st for st, n in styles.items() if n >= 3}
    if styles:
        def styled(name: str, chain: list) -> bool:
            if chain[0].get("style") not in styles or len(name.split()) > 4:
                return False
            letters = re.sub(r"[^A-Z\u0600-\u06FF]", "", name)
            return len(letters) >= 3 and name == name.upper()
        more, _ = _build_labels(cand, styled, used)
        labels += more
    uniq, seen = [], set()
    for lb in labels:
        lb.pop("style", None)
        key = (lb["name"], round(lb["pos"][0]), round(lb["pos"][1]))
        if key not in seen:
            seen.add(key)
            uniq.append(lb)
    return uniq


def detect_scale_text(all_text: str) -> int | None:
    vals = [int(v) for v in SCALE_RE.findall(all_text) if int(v) in COMMON_SCALES]
    if not vals:
        return None
    return Counter(vals).most_common(1)[0][0]


NON_PLAN_RE = re.compile(r"BOUNDARY WALL|SITE PLAN|LOCATION PLAN|KEY PLAN|LANDSCAPE|SETTING ?OUT|GATE")
TITLE_RE = re.compile(r"\b(PLAN|LAYOUT|ELEVATIONS?|SECTIONS?|DETAILS?|SCHEDULE|LEGEND)\b")
MEP_RE = re.compile(r"ELECTRICAL|LIGHTING|POWER|DRAINAGE|WATER SUPPLY|WATER LINE|MAN ?HOLE|PLUMBING|SANITARY|HVAC|A/?C |TELEPHONE|"
                    r"LOW CURRENT|FIRE|CCTV|CONDUIT|LOOPING")
STRUCT_RE = re.compile(r"STRUCTURAL|FOUNDATION|FOOTING|FRAMING|SLAB LAYOUT|COLUMN|BEAM|REINFORCEMENT|PILE")
DERIVED_RE = re.compile(r"THERMAL|NET AREA|FURNITURE|CEILING|ROOF DRAINAGE|EPOXY|SETTING ?OUT|DEMOLITION")


def classify_sheet(lines: list[dict], n_labels: int) -> tuple[str, str, str]:
    """(sheet_type, level, title) from the sheet's title lines: the largest text matching PLAN/LAYOUT/... .

    Types: plan (architectural floor plan: measured for finishes), derived (thermal / net-area /
    furniture / ceiling copies of a plan), mep, structural, other (elevations, sections, details), legend.
    """
    titles = [L for L in lines if TITLE_RE.search(L["text"].upper()) and len(L["text"]) <= 60]
    if titles:
        big = max(L["size"] for L in titles)
        titles = [L for L in titles if L["size"] >= 0.7 * big]
    ttext = " | ".join(L["text"].upper() for L in sorted(titles, key=lambda L: -L["size"]))
    level = ""
    m = LEVEL_RE.search(ttext) or LEVEL_RE.search(" ".join(L["text"].upper() for L in lines))
    if m:
        level = m.group(0).replace(" PLAN", "").title()
    title = titles[0]["text"].strip().title() if titles else ""
    if titles:
        title = max(titles, key=lambda L: L["size"])["text"].strip().title()
    if MEP_RE.search(ttext):
        kind = "mep"
    elif STRUCT_RE.search(ttext):
        kind = "structural"
    elif NON_PLAN_RE.search(ttext.split("|")[0]):
        kind = "other"
    elif re.search(r"\bPLAN\b", ttext) and DERIVED_RE.search(ttext):
        kind = "derived"
    elif re.search(r"\b(FLOOR|BASEMENT|GROUND|FIRST|SECOND|ROOF|DECK|MEZZANINE|LEVEL)\b.*\bPLAN|\bPLAN\b", ttext) \
            and not re.search(r"\bSITE PLAN|LOCATION PLAN|KEY PLAN", ttext.split("|")[0]):
        kind = "plan"
    elif re.search(r"LEGEND|SYMBOLS", ttext):
        kind = "legend"
    elif titles:
        kind = "other"
    else:
        kind = "plan" if n_labels >= 4 else "other"
    return kind, level, title


def _words_display_space(page: pymupdf.Page) -> list:
    words = page.get_text("words")
    if page.rotation == 0:
        return words
    mat = page.rotation_matrix
    out = []
    for w in words:
        r = pymupdf.Rect(w[:4]) * mat
        out.append((r.x0, r.y0, r.x1, r.y1, *w[4:]))
    return out


def ingest_pdf(path: Path, data_dir: Path, page_ids: list[str], rules: dict) -> list[dict]:
    """Render and analyse every page. page_ids are pre-allocated ids, one per page."""
    doc = pymupdf.open(path)
    results = []
    for idx, page in enumerate(doc):
        pid = page_ids[idx]
        rect = page.rect  # display space (rotation applied)
        zoom = min(TARGET_ZOOM, MAX_RENDER_PX / max(rect.width, rect.height))
        pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
        d = page_dir(data_dir, pid)
        pix.save(d / "full.png")
        thumb_zoom = 320 / max(rect.width, rect.height)
        page.get_pixmap(matrix=pymupdf.Matrix(thumb_zoom, thumb_zoom), alpha=False).save(d / "thumb.png")

        words = _words_display_space(page)
        lines = _lines_from_dict(page)
        all_text = "\n".join(L["text"] for L in lines)
        has_text = len(words) >= 8
        labels = find_room_labels(lines, rules) if has_text else []
        kind, level, title = classify_sheet(lines, len(labels))
        scale_n = detect_scale_text(all_text) if has_text else None
        results.append({
            "index": idx,
            "width": rect.width,
            "height": rect.height,
            "has_text": has_text,
            "sheet_type": kind if has_text else "unknown",
            "level": level,
            "title": title,
            "analysis": {
                "px_per_unit": pix.width / rect.width,
                "img_w": pix.width,
                "img_h": pix.height,
                "scale_text": scale_n,
                "labels": labels,
                "finish_schedule": parse_schedule(lines) if has_text else [],
                "finish_tags": find_tags(lines) if has_text else [],
                "words": [[round(w[0], 2), round(w[1], 2), round(w[2], 2), round(w[3], 2)] for w in words],
                "units": "pt",
            },
        })
    doc.close()
    return results


def ingest_image(path: Path, data_dir: Path, page_id: str) -> dict:
    im = Image.open(path)
    im = im.convert("RGB")
    w, h = im.size
    scale = min(1.0, MAX_RENDER_PX / max(w, h))
    full = im.resize((round(w * scale), round(h * scale))) if scale < 1 else im
    d = page_dir(data_dir, page_id)
    full.save(d / "full.png")
    t = full.copy()
    t.thumbnail((320, 320))
    t.save(d / "thumb.png")
    # page units for images are original pixels
    return {
        "index": 0, "width": float(w), "height": float(h), "has_text": False, "sheet_type": "unknown",
        "level": "", "title": "",
        "analysis": {"px_per_unit": full.width / w, "img_w": full.width, "img_h": full.height,
                     "scale_text": None, "labels": [], "words": [], "units": "px"},
    }


def remove_page_files(data_dir: Path, page_id: str) -> None:
    shutil.rmtree(data_dir / "pages" / page_id, ignore_errors=True)
