"""Drawing ingestion: render pages, extract text with coordinates, find scale hints and room labels."""
from __future__ import annotations

import re
import shutil
from collections import Counter
from pathlib import Path

import pymupdf
from PIL import Image

from .rules import all_room_keywords

MAX_RENDER_PX = 6000      # long side of the analysis/viewer raster
TARGET_ZOOM = 3.0         # ~216 dpi for vector pages
COMMON_SCALES = {10, 20, 25, 50, 75, 100, 125, 150, 200, 250, 300, 400, 500, 1000}
PT_TO_MM = 25.4 / 72.0

DIMS_RE = re.compile(r"(\d{1,5}(?:[.,]\d{1,3})?)\s*[xX×*]\s*(\d{1,5}(?:[.,]\d{1,3})?)")
AREA_RE = re.compile(r"(\d{1,4}(?:[.,]\d{1,2})?)\s*(?:M2|M²|SQ\.?M|SQM|م2|م²)", re.I)
SCALE_RE = re.compile(r"(?<![\d.])1\s*:\s*(\d{1,4})(?![\d.])")
LEVEL_RE = re.compile(r"\b(BASEMENT|GROUND|FIRST|SECOND|THIRD|FOURTH|MEZZANINE|TYPICAL|ROOF|UPPER|LOWER|"
                      r"\d+(?:ST|ND|RD|TH))\s+(?:FLOOR|LEVEL)\b(?:\s+PLAN)?")
TITLE_NOISE = re.compile(r"\b(DETAIL|DETAILS|SECTION|ELEVATION|SCHEDULE|NOTES?|TYPICAL|LEGEND|DRAWING|PROJECT|"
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


def _lines_from_words(words: list) -> list[dict]:
    lines: dict[tuple, dict] = {}
    for x0, y0, x1, y1, w, b, ln, _wn in words:
        key = (b, ln)
        L = lines.setdefault(key, {"words": [], "bbox": [x0, y0, x1, y1]})
        L["words"].append((x0, w))
        bb = L["bbox"]
        bb[0], bb[1], bb[2], bb[3] = min(bb[0], x0), min(bb[1], y0), max(bb[2], x1), max(bb[3], y1)
    out = []
    for L in lines.values():
        text = " ".join(w for _, w in sorted(L["words"]))
        out.append({"text": text, "bbox": L["bbox"]})
    return out


def find_room_labels(lines: list[dict], rules: dict) -> list[dict]:
    """Find room name labels, optionally with size (e.g. 'BATH 1800x2000') or area text nearby."""
    keywords = all_room_keywords(rules)
    kw_re = re.compile(r"(?<![A-Z0-9؀-ۿ])(" + "|".join(re.escape(k) for k in keywords) +
                       r")(?![A-Z؀-ۿ])")
    labels = []
    used_dim_lines: set[int] = set()
    for i, L in enumerate(lines):
        up = L["text"].upper().strip()
        if len(up) > 40 or len(up.split()) > 6 or TITLE_NOISE.search(up):
            continue
        if not kw_re.search(up):
            continue
        name_part = DIMS_RE.sub("", up)
        name_part = AREA_RE.sub("", name_part)
        name = re.sub(r"\s{2,}", " ", name_part).strip(" -:,()")
        if not name or len(name) < 2:
            continue
        dims = parse_dims(up)
        area = None
        am = AREA_RE.search(up)
        if am:
            area = _to_float(am.group(1))
        x0, y0, x1, y1 = L["bbox"]
        h = max(y1 - y0, 1.0)
        cx = (x0 + x1) / 2
        bbox = [x0, y0, x1, y1]
        if dims is None or area is None:
            # look at the lines just below (or above) for a size / area
            for j, M in enumerate(lines):
                if j == i or j in used_dim_lines:
                    continue
                mx0, my0, mx1, my1 = M["bbox"]
                mcx = (mx0 + mx1) / 2
                if abs(mcx - cx) > max(x1 - x0, mx1 - mx0) * 0.8 + h:
                    continue
                gap_below = my0 - y1
                gap_above = y0 - my1
                if not (-0.3 * h <= gap_below <= 1.8 * h or -0.3 * h <= gap_above <= 1.2 * h):
                    continue
                mt = M["text"].upper()
                if kw_re.search(DIMS_RE.sub("", mt)) and not parse_dims(mt):
                    continue  # that's another room's name
                d2 = parse_dims(mt) if dims is None else None
                a2 = AREA_RE.search(mt) if area is None else None
                if d2 or a2:
                    if d2:
                        dims = d2
                    if a2:
                        area = _to_float(a2.group(1))
                    used_dim_lines.add(j)
                    bbox = [min(x0, mx0), min(y0, my0), max(x1, mx1), max(y1, my1)]
        labels.append({
            "name": name,
            "dims_mm": dims,
            "area_m2": area,
            "bbox": bbox,
            "pos": [(bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2],
        })
    # de-duplicate identical labels at the same spot
    uniq, seen = [], set()
    for lb in labels:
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


def classify_sheet(text: str) -> tuple[str, str, str]:
    up = text.upper()
    level = ""
    m = LEVEL_RE.search(up)
    if m:
        level = m.group(0).replace(" PLAN", "").title()
    if re.search(r"STRUCTURAL|FOUNDATION|SLAB LAYOUT|COLUMN LAYOUT|REINFORCEMENT|BEAM LAYOUT|FOOTING", up):
        kind = "structural"
    elif re.search(r"\bLEGEND\b|SYMBOLS", up) and not re.search(r"FLOOR PLAN|LAYOUT", up):
        kind = "legend"
    elif re.search(r"FLOOR PLAN|LAYOUT PLAN|FURNITURE PLAN|FINISH(ES|ING)? PLAN|\bPLAN\b", up):
        kind = "plan"
    else:
        kind = "other"
    title = ""
    tm = re.search(r"([A-Z][A-Z0-9 &\-]{3,60}(?:PLAN|LAYOUT|ELEVATIONS?|SECTIONS?|DETAILS?))", up)
    if tm:
        title = tm.group(1).strip().title()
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
        lines = _lines_from_words(words)
        all_text = "\n".join(L["text"] for L in lines)
        has_text = len(words) >= 8
        kind, level, title = classify_sheet(all_text)
        scale_n = detect_scale_text(all_text) if has_text else None
        labels = find_room_labels(lines, rules) if has_text else []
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
