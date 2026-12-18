"""Evidence review (RC5): document checks, steel and route calculations, independent reconciliation.

None of this certifies anything. The app checks file format, page number and arithmetic; it does not check
the engineering content, a signature, professional credentials or independence.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import math

import pymupdf

MAX_PDF_BYTES = 20 * 1024 * 1024
STEEL_DENSITY = 7850.0           # kg/m3, a calculation assumption, not a material certificate
TOLERANCE = 0.02                 # independent reconciliation: other quantities within 2 %
COUNT_UNITS = {"nr", "no", "no.", "each", "ea", "pcs", "set"}
SERVICES = ("electrical", "plumbing", "mechanical")


class EvidenceError(ValueError):
    pass


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ----------------------------------------------------------------------------- documents
def check_pdf(data: bytes, page: int) -> int:
    """A readable, unencrypted PDF of at most 20 MB whose 1-based page exists. Returns the page count."""
    if not data:
        raise EvidenceError("the file is empty")
    if len(data) > MAX_PDF_BYTES:
        raise EvidenceError("the PDF is larger than 20 MB")
    if not data[:1024].lstrip().startswith(b"%PDF"):
        raise EvidenceError("the file is not a PDF")
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as e:  # noqa: BLE001 - any parser failure means unreadable
        raise EvidenceError(f"the PDF cannot be read ({e})") from e
    try:
        if doc.needs_pass or doc.is_encrypted:
            raise EvidenceError("the PDF is encrypted; attach an unencrypted copy")
        n = doc.page_count
    finally:
        doc.close()
    if n < 1:
        raise EvidenceError("the PDF has no pages")
    if not 1 <= page <= n:
        raise EvidenceError(f"page {page} does not exist; the PDF has {n} page(s)")
    return n


# ----------------------------------------------------------------------------- steel (RC5 §3)
def parse_steel(text: str) -> list[tuple[int, float, float]]:
    """One line per bar group: bar count per cage, diameter mm, total height m across identical cages."""
    out = []
    for i, line in enumerate(l for l in (text or "").splitlines() if l.strip()):
        parts = [p.strip() for p in line.split(",")]
        if len(parts) != 3:
            raise EvidenceError(f"line {i + 1}: enter count, diameter mm, total height m")
        try:
            count, dia, h = int(parts[0]), float(parts[1]), float(parts[2])
        except ValueError as e:
            raise EvidenceError(f"line {i + 1}: numbers only") from e
        if count <= 0 or dia <= 0 or h <= 0 or not all(map(math.isfinite, (dia, h))):
            raise EvidenceError(f"line {i + 1}: count, diameter and height must be positive")
        out.append((count, dia, h))
    if not out:
        raise EvidenceError("enter at least one bar group")
    return out


def steel_kg(count: int, diameter_mm: float, height_m: float) -> float:
    """Theoretical straight mass: count x pi x (d / 2000)^2 x 7850 x height. Excludes laps, starters, bends,
    links and continuity; reconcile with a bar schedule before pricing final steel."""
    return count * math.pi * (diameter_mm / 2000.0) ** 2 * STEEL_DENSITY * height_m


def steel_result(text: str) -> dict:
    groups = parse_steel(text)
    rows = [{"count": c, "diameter_mm": d, "height_m": h, "kg": round(steel_kg(c, d, h), 3)} for c, d, h in groups]
    return {"groups": rows, "kg": round(sum(r["kg"] for r in rows), 3)}


# ----------------------------------------------------------------------------- routes (RC5 §4)
def parse_legs(text_or_list) -> list[list[float]]:
    """One straight leg per line: horizontal metres, signed vertical change metres. A horizontal run then a
    drop is two lines (3,0 then 0,-4 = 7 m), never one diagonal (3,-4 = 5 m)."""
    if isinstance(text_or_list, list):
        lines = [",".join(str(v) for v in leg) for leg in text_or_list]
    else:
        lines = [l for l in (text_or_list or "").splitlines() if l.strip()]
    legs = []
    for i, line in enumerate(lines):
        parts = [p.strip() for p in line.split(",")]
        if len(parts) != 2:
            raise EvidenceError(f"leg {i + 1}: enter horizontal m, vertical change m")
        try:
            h, v = float(parts[0]), float(parts[1])
        except ValueError as e:
            raise EvidenceError(f"leg {i + 1}: numbers only") from e
        if not (math.isfinite(h) and math.isfinite(v)) or h < 0:
            raise EvidenceError(f"leg {i + 1}: horizontal length can't be negative")
        if h == 0 and v == 0:
            raise EvidenceError(f"leg {i + 1}: zero-length leg")
        legs.append([h, v])
    if not legs:
        raise EvidenceError("enter at least one leg")
    return legs


def route_net(legs: list[list[float]]) -> float:
    """Net length = sum of sqrt(horizontal^2 + vertical^2) over the straight legs."""
    return sum(math.hypot(h, v) for h, v in legs)


def legs_fingerprint(legs: list[list[float]]) -> str:
    return sha256(json.dumps([[round(h, 6), round(v, 6)] for h, v in legs]).encode())


# ----------------------------------------------------------------------------- reconciliation (RC5 §5)
def item_unit(it: dict) -> str:
    return (it.get("unit") or "").strip().lower()


def snapshot(items: list[dict]) -> list[dict]:
    """The BOQ lines the reconciliation is about: key, discipline, unit, phase and quantity before waste."""
    return [{"discipline": "Architectural", "code": it["key"], "description": it["description"],
             "unit": item_unit(it), "phase": "New", "qty": round(float(it["qty"]), 3)} for it in items]


def fingerprint(snap: list[dict]) -> str:
    rows = sorted((r["discipline"], r["code"], r["unit"], r["phase"], r["qty"]) for r in snap)
    return sha256(json.dumps(rows).encode())


TEMPLATE_FIELDS = ["discipline", "code", "description", "unit", "phase", "independent_qty", "drawing_page_ref"]


def blank_template(snap: list[dict]) -> str:
    """Blind mapping: codes, descriptions and units only, never the app's quantities."""
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(TEMPLATE_FIELDS)
    for r in snap:
        w.writerow([r["discipline"], r["code"], r["description"], r["unit"], r["phase"], "", ""])
    return buf.getvalue()


def _key(discipline: str, code: str, unit: str, phase: str) -> tuple:
    return (discipline.strip().lower(), code.strip(), unit.strip().lower(), (phase or "New").strip().lower() or "new")


def parse_independent(text: str) -> list[dict]:
    try:
        rows = list(csv.DictReader(io.StringIO(text.lstrip("\ufeff"))))
    except csv.Error as e:
        raise EvidenceError(f"the CSV cannot be read ({e})") from e
    need = {"discipline", "code", "unit", "independent_qty", "drawing_page_ref"}
    if not rows or not need <= set(rows[0].keys()):
        raise EvidenceError("CSV needs the columns: " + ", ".join(TEMPLATE_FIELDS))
    out, seen = [], set()
    for i, r in enumerate(rows, start=2):
        if not any((v or "").strip() for v in r.values()):
            continue
        k = _key(r.get("discipline") or "", r.get("code") or "", r.get("unit") or "", r.get("phase") or "")
        if not k[1]:
            raise EvidenceError(f"row {i}: code is required")
        if k in seen:
            raise EvidenceError(f"row {i}: {k[1]} appears twice for the same discipline, unit and phase")
        seen.add(k)
        q = (r.get("independent_qty") or "").strip()
        ref = (r.get("drawing_page_ref") or "").strip()
        if q == "":
            raise EvidenceError(f"row {i}: {k[1]} has no independent quantity")
        try:
            qty = float(q)
        except ValueError as e:
            raise EvidenceError(f"row {i}: {k[1]} quantity is not a number") from e
        if not math.isfinite(qty) or qty < 0:
            raise EvidenceError(f"row {i}: {k[1]} quantity must be zero or positive")
        if not ref:
            raise EvidenceError(f"row {i}: {k[1]} needs a drawing / page reference")
        out.append({"key": k, "code": k[1], "unit": k[2], "qty": qty, "ref": ref})
    if not out:
        raise EvidenceError("the CSV has no quantities")
    return out


def compare(snap: list[dict], independent: list[dict]) -> tuple[list[dict], bool]:
    """Counts must agree exactly, other quantities within 2 % of the independent value, zero exactly.
    Lines missing from either side are discrepancies. This is a reconciliation threshold, not an accuracy
    score for the project."""
    app = {_key(r["discipline"], r["code"], r["unit"], r["phase"]): r for r in snap}
    ind = {r["key"]: r for r in independent}
    rows = []
    for k in sorted(set(app) | set(ind), key=lambda k: (k[1], k[2])):
        a, b = app.get(k), ind.get(k)
        row = {"code": k[1], "unit": k[2], "phase": k[3], "app_qty": a["qty"] if a else None,
               "independent_qty": b["qty"] if b else None, "ref": b["ref"] if b else ""}
        if a is None:
            row.update(status="extra", note="in the independent CSV but not in the BOQ")
        elif b is None:
            row.update(status="missing", note="in the BOQ but not measured independently")
        else:
            av, iv = a["qty"], b["qty"]
            row["delta"] = round(av - iv, 3)
            if k[2] in COUNT_UNITS:
                ok = av == iv
            elif iv == 0:
                ok = av == 0
            else:
                ok = abs(av - iv) <= TOLERANCE * abs(iv) + 1e-9
            row["status"] = "match" if ok else "mismatch"
            row["delta_pct"] = round((av - iv) / iv * 100, 2) if iv else None
        rows.append(row)
    return rows, all(r["status"] == "match" for r in rows)
