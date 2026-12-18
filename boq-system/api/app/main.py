"""BOQ API (FastAPI)."""
from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from . import detect, evidence, exports, ingest, regions, shares, vision
from .db import (DATA_DIR, AppSetting, Drawing, Evidence, Page, Project, Reconciliation, Room, Route, SessionLocal,
                 _id, init_db)
from .quantities import build_boq, compute_room
from .rules import DEFAULT_SETTINGS, classify, merged_settings

app = FastAPI(title="Highlight BOQ API", version="0.1.0")
init_db()

PDF_EXT = {".pdf"}
IMG_EXT = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"}


def get_db():
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _get(db: Session, model, id_: str):
    obj = db.get(model, id_)
    if not obj:
        raise HTTPException(404, f"{model.__name__} not found")
    return obj


def _vision_key(db: Session) -> str | None:
    s = db.get(AppSetting, "anthropic_api_key")
    return vision.api_key(s.value if s else None)


# ----------------------------------------------------------------------------- serializers
def room_json(r: Room, page: Page, settings: dict) -> dict:
    q = compute_room(r, page, settings, page.drawing.project.finishes or {})
    return {
        "id": r.id, "page_id": r.page_id, "name": r.name, "category": r.category,
        "category_locked": r.category_locked, "polygon": r.polygon, "label_pos": r.label_pos,
        "label_dims_mm": r.label_dims_mm, "area_source": r.area_source, "manual_area_m2": r.manual_area_m2,
        "manual_perimeter_m": r.manual_perimeter_m, "height_m": r.height_m, "doors": r.doors,
        "deduction_m2": r.deduction_m2, "finishes": r.finishes or {}, "finishes_source": r.finishes_source or "",
        "counter_length_m": r.counter_length_m, "counter_auto_m": r.counter_auto_m,
        "counter_runs": r.counter_runs or [],
        "split": r.split, "split_line": _split_line(r),
        "source": r.source, "confidence": r.confidence, "reviewed": r.reviewed,
        "notes": r.notes,
        "qty": {"area_m2": q.area_m2, "perimeter_m": q.perimeter_m, "source": q.area_source,
                "wall_tile_m2": q.wall_tile_m2, "wall_paint_m2": q.wall_paint_m2, "skirting_m": q.skirting_m,
                "ceiling_m2": q.ceiling_m2, "waterproof_m2": q.waterproof_m2, "doors": q.doors,
                "counter_band": q.counter_band, "counter_assumed": q.counter_assumed,
                "counter_source": q.counter_source, "counter_m": q.counter_length_m,
                "shares": q.shares, "split_error": q.split_error, "wall_transition": q.wall_transition,
                "height_m": q.height_m},
    }


def _split_line(r: Room) -> list | None:
    """Divider endpoints in page units for the plan overlay."""
    sp = r.split or {}
    if not sp.get("line") or not r.polygon:
        return None
    try:
        return [list(p) for p in shares.line_points(r.polygon, sp["line"])]
    except shares.SplitError:
        return None


def page_json(p: Page, with_rooms: bool = False, settings: dict | None = None) -> dict:
    a = p.analysis or {}
    d: dict[str, Any] = {
        "id": p.id, "drawing_id": p.drawing_id, "index": p.index, "width": p.width, "height": p.height,
        "has_text": p.has_text, "title": p.title, "level": p.level, "sheet_type": p.sheet_type,
        "include": p.include, "mm_per_unit": p.mm_per_unit, "scale_source": p.scale_source,
        "scale_confirmed": p.scale_confirmed, "scale_note": p.scale_note, "units": a.get("units", "pt"),
        "scale_text": a.get("scale_text"), "label_count": len(a.get("labels", [])), "room_count": len(p.rooms),
        "img_w": a.get("img_w"), "img_h": a.get("img_h"),
    }
    if with_rooms:
        d["rooms"] = [room_json(r, p, settings or merged_settings({})) for r in p.rooms]
        d["labels"] = a.get("labels", [])
    return d


def project_json(p: Project, full: bool = False) -> dict:
    d = {"id": p.id, "name": p.name, "client": p.client, "location": p.location, "currency": p.currency,
         "created_at": p.created_at.isoformat(), "updated_at": p.updated_at.isoformat() if p.updated_at else None,
         "drawing_count": len(p.drawings),
         "room_count": sum(len(pg.rooms) for d_ in p.drawings for pg in d_.pages)}
    if full:
        d["settings"] = merged_settings(p.settings)
        d["finishes"] = p.finishes or {}
        d["items"] = p.items or {}
        d["drawings"] = [{"id": dr.id, "filename": dr.filename, "kind": dr.kind, "page_count": dr.page_count,
                          "pages": [page_json(pg) for pg in dr.pages]} for dr in p.drawings]
    return d


# ----------------------------------------------------------------------------- projects
class ProjectIn(BaseModel):
    name: str
    client: str = ""
    location: str = ""
    currency: str = "AED"


class ProjectPatch(BaseModel):
    finishes: dict | None = None
    name: str | None = None
    client: str | None = None
    location: str | None = None
    currency: str | None = None
    settings: dict | None = None


@app.get("/api/health")
def health(db: Session = Depends(get_db)):
    return {"ok": True, "vision_configured": bool(_vision_key(db))}


@app.get("/api/projects")
def list_projects(db: Session = Depends(get_db)):
    ps = db.query(Project).order_by(Project.updated_at.desc()).all()
    return [project_json(p) for p in ps]


@app.post("/api/projects")
def create_project(body: ProjectIn, db: Session = Depends(get_db)):
    p = Project(name=body.name.strip() or "Untitled", client=body.client, location=body.location,
                currency=body.currency or "AED", settings={}, items={})
    db.add(p)
    db.flush()
    return project_json(p, full=True)


@app.get("/api/projects/{pid}")
def get_project(pid: str, db: Session = Depends(get_db)):
    return project_json(_get(db, Project, pid), full=True)


@app.patch("/api/projects/{pid}")
def patch_project(pid: str, body: ProjectPatch, db: Session = Depends(get_db)):
    p = _get(db, Project, pid)
    for k in ("name", "client", "location", "currency"):
        v = getattr(body, k)
        if v is not None:
            setattr(p, k, v)
    if body.finishes is not None:
        from .finishes import wall_treatment
        clean = {}
        for code, e in body.finishes.items():
            code = code.strip().upper()
            if not code or not isinstance(e, dict):
                continue
            item = {"kind": e.get("kind", "other"), "description": str(e.get("description", "")).strip(),
                    "source": e.get("source", "manual")}
            if item["kind"] == "wall":
                item["treatment"] = e.get("treatment") or wall_treatment(item["description"])
            clean[code] = item
        p.finishes = clean
    if body.settings is not None:
        cur = dict(p.settings or {})
        for k, v in body.settings.items():
            if k in DEFAULT_SETTINGS:
                cur[k] = v
        p.settings = cur
        if "rules" in body.settings:  # re-classify rooms that the user hasn't pinned
            s = merged_settings(cur)
            for d in p.drawings:
                for pg in d.pages:
                    for r in pg.rooms:
                        if not r.category_locked:
                            r.category, _ = classify(r.name, s["rules"])
    if body.finishes is not None or (body.settings is not None and "rules" in body.settings):
        # rooms that now need a counter (became kitchens / wall code is now 'tiles above counter')
        s = merged_settings(p.settings)
        for d in p.drawings:
            for pg in d.pages:
                if any(r.counter_auto_m is None and detect.needs_counter(r, p.finishes) for r in pg.rooms):
                    detect.measure_counters(DATA_DIR, pg, s, p.finishes or {})
    return project_json(p, full=True)


@app.delete("/api/projects/{pid}")
def delete_project(pid: str, db: Session = Depends(get_db)):
    p = _get(db, Project, pid)
    for d in p.drawings:
        for pg in d.pages:
            ingest.remove_page_files(DATA_DIR, pg.id)
        Path(d.stored_path).unlink(missing_ok=True)
    shutil.rmtree(DATA_DIR / "evidence" / p.id, ignore_errors=True)
    db.delete(p)
    return {"ok": True}


# ----------------------------------------------------------------------------- drawings
@app.post("/api/projects/{pid}/drawings")
def upload_drawings(pid: str, files: list[UploadFile] = File(...), db: Session = Depends(get_db)):
    p = _get(db, Project, pid)
    s = merged_settings(p.settings)
    out = []
    up_dir = DATA_DIR / "uploads" / pid
    up_dir.mkdir(parents=True, exist_ok=True)
    errors = []
    for f in files:
        name = Path(f.filename or "drawing").name
        ext = Path(name).suffix.lower()
        if ext not in PDF_EXT | IMG_EXT:
            raise HTTPException(400, f"Unsupported file type: {name}")
        # read the file before touching the database, so one unreadable file in a batch doesn't take the
        # others down with it and leaves nothing behind
        did = _id()
        dest = up_dir / f"{did}{ext}"
        with dest.open("wb") as fh:
            shutil.copyfileobj(f.file, fh)
        page_ids: list[str] = []
        try:
            if ext in PDF_EXT:
                import pymupdf
                with pymupdf.open(dest) as doc:
                    n = doc.page_count
                page_ids = [_id() for _ in range(n)]
                results = ingest.ingest_pdf(dest, DATA_DIR, page_ids, s["rules"])
            else:
                page_ids = [_id()]
                results = [ingest.ingest_image(dest, DATA_DIR, page_ids[0])]
        except Exception as e:  # corrupt / encrypted file
            for pid_ in page_ids:
                ingest.remove_page_files(DATA_DIR, pid_)
            dest.unlink(missing_ok=True)
            errors.append(f"Could not read {name}: {e}")
            continue
        d = Drawing(id=did, project_id=p.id, filename=name, kind="pdf" if ext in PDF_EXT else "image",
                    stored_path=str(dest))
        db.add(d)
        pages = [Page(id=i, drawing_id=did, index=k, width=0, height=0) for k, i in enumerate(page_ids)]
        for pg in pages:
            db.add(pg)
        db.flush()
        for pg, res in zip(pages, results):
            pg.width, pg.height = res["width"], res["height"]
            pg.has_text, pg.sheet_type = res["has_text"], res["sheet_type"]
            pg.level, pg.title, pg.analysis = res["level"], res["title"], res["analysis"]
            # only architectural floor plans with room labels (or unreadable scans) start in the BOQ;
            # thermal / net-area copies, MEP layouts, structure, elevations and details start excluded
            pg.include = (res["sheet_type"] == "plan" and bool(res["analysis"]["labels"])) or \
                res["sheet_type"] == "unknown"
            st = res["analysis"].get("scale_text")
            if st and res["analysis"]["units"] == "pt":
                pg.mm_per_unit, pg.scale_source = ingest.PT_TO_MM * st, "text"
                pg.scale_note = f"1:{st} from sheet text"
        _dedupe_plan_pages(pages)
        _merge_schedule(p, pages)
        d.page_count = len(pages)
        db.flush()
        out.append({"id": d.id, "filename": d.filename, "pages": [page_json(pg) for pg in pages]})
    if errors and not out:
        raise HTTPException(422, "; ".join(errors))
    for e in errors:  # partial success: the readable files are kept, the others reported
        out.append({"id": None, "filename": e, "error": e, "pages": []})
    return out


def _merge_schedule(project: Project, pages: list[Page]) -> None:
    """Add schedule-of-finishes codes found on the new sheets. Codes the user already has (possibly edited)
    are left alone."""
    cur = {k: dict(v) for k, v in (project.finishes or {}).items()}
    for pg in pages:
        for e in (pg.analysis or {}).get("finish_schedule", []):
            if e["code"] not in cur:
                cur[e["code"]] = {**{k: v for k, v in e.items() if k != "code"},
                                  "source": f"{pg.drawing.filename} p.{pg.index + 1}"}
    project.finishes = cur


def _dedupe_plan_pages(pages: list[Page]) -> None:
    """A set often repeats a floor plan (furniture / finishes / area copies). Keep the first copy of each
    level in the BOQ so areas aren't counted twice; the user can switch any sheet back on."""
    kept: list[tuple[str, set]] = []
    for pg in pages:
        if not pg.include or pg.sheet_type != "plan":
            continue
        names = {lb["name"] for lb in (pg.analysis or {}).get("labels", [])}
        for level, other in kept:
            jac = len(names & other) / max(len(names | other), 1)
            if (level == pg.level or not level or not pg.level) and jac >= 0.7:
                pg.include = False
                pg.scale_note = (pg.scale_note + "; " if pg.scale_note else "") + "same rooms as an earlier sheet"
                break
        else:
            kept.append((pg.level, names))


@app.delete("/api/drawings/{did}")
def delete_drawing(did: str, db: Session = Depends(get_db)):
    d = _get(db, Drawing, did)
    for pg in d.pages:
        ingest.remove_page_files(DATA_DIR, pg.id)
    Path(d.stored_path).unlink(missing_ok=True)
    db.delete(d)
    return {"ok": True}


# ----------------------------------------------------------------------------- pages
@app.get("/api/pages/{page_id}")
def get_page(page_id: str, db: Session = Depends(get_db)):
    pg = _get(db, Page, page_id)
    return page_json(pg, with_rooms=True, settings=merged_settings(pg.drawing.project.settings))


@app.get("/api/pages/{page_id}/image")
def page_image(page_id: str, size: str = Query("full", pattern="^(full|thumb)$")):
    if not re.fullmatch(r"[0-9a-f]{12}", page_id):
        raise HTTPException(404)
    f = DATA_DIR / "pages" / page_id / f"{size}.png"
    if not f.exists():
        raise HTTPException(404)
    return FileResponse(f, media_type="image/png", headers={"Cache-Control": "private, max-age=86400"})


class PagePatch(BaseModel):
    include: bool | None = None
    level: str | None = None
    title: str | None = None
    scale_ratio: int | None = None         # 1:N  (PDF only)
    mm_per_unit: float | None = None
    scale_confirmed: bool | None = None


@app.patch("/api/pages/{page_id}")
def patch_page(page_id: str, body: PagePatch, db: Session = Depends(get_db)):
    pg = _get(db, Page, page_id)
    for k in ("include", "level", "title", "scale_confirmed"):
        v = getattr(body, k)
        if v is not None:
            setattr(pg, k, v)
    if body.scale_ratio:
        if (pg.analysis or {}).get("units") != "pt":
            raise HTTPException(400, "Ratio scale needs a vector PDF page; calibrate images with two points")
        pg.mm_per_unit, pg.scale_source = ingest.PT_TO_MM * body.scale_ratio, "calibrated"
        pg.scale_note, pg.scale_confirmed = f"1:{body.scale_ratio} set by user", True
    if body.mm_per_unit:
        pg.mm_per_unit, pg.scale_source, pg.scale_confirmed = body.mm_per_unit, "calibrated", True
    s = merged_settings(pg.drawing.project.settings)
    if body.scale_ratio or body.mm_per_unit:
        _rebuild_label_rects(pg)
        detect.measure_counters(DATA_DIR, pg, s, pg.drawing.project.finishes or {})
    return page_json(pg, with_rooms=True, settings=s)


def _rebuild_label_rects(pg: Page) -> None:
    """Rooms built from label sizes keep their real size: rebuild their rectangles at the page's new scale."""
    for r in pg.rooms:
        if r.area_source == "label" and r.label_dims_mm and r.label_pos and pg.mm_per_unit:
            r.polygon = detect.label_rect({"dims_mm": r.label_dims_mm, "pos": r.label_pos,
                                           "dir": r.label_dir}, pg.mm_per_unit)
            r.poly_area_units, r.poly_perimeter_units = regions.polygon_area(r.polygon), regions.polygon_perimeter(r.polygon)


class CalibrateIn(BaseModel):
    p1: list[float]
    p2: list[float]
    distance_mm: float


@app.post("/api/pages/{page_id}/calibrate")
def calibrate(page_id: str, body: CalibrateIn, db: Session = Depends(get_db)):
    pg = _get(db, Page, page_id)
    d = ((body.p1[0] - body.p2[0]) ** 2 + (body.p1[1] - body.p2[1]) ** 2) ** 0.5
    if d < 1e-6 or body.distance_mm <= 0:
        raise HTTPException(400, "Pick two distinct points and a positive distance")
    pg.mm_per_unit = body.distance_mm / d
    pg.scale_source, pg.scale_confirmed = "calibrated", True
    pg.scale_note = f"{body.distance_mm:g} mm over {d:.1f} units"
    if (pg.analysis or {}).get("units") == "pt":
        pg.scale_note += f" ≈ 1:{pg.mm_per_unit / ingest.PT_TO_MM:.0f}"
    _rebuild_label_rects(pg)
    s = merged_settings(pg.drawing.project.settings)
    detect.measure_counters(DATA_DIR, pg, s, pg.drawing.project.finishes or {})
    return page_json(pg, with_rooms=True, settings=s)


class DetectIn(BaseModel):
    use_vision: bool = False


@app.post("/api/pages/{page_id}/detect")
def detect_page(page_id: str, body: DetectIn, db: Session = Depends(get_db)):
    pg = _get(db, Page, page_id)
    s = merged_settings(pg.drawing.project.settings)
    key = _vision_key(db)
    if body.use_vision and not key:
        raise HTTPException(400, "Vision is not configured: add an Anthropic API key in Settings")
    try:
        info = detect.detect_rooms(db, DATA_DIR, pg, s, key, body.use_vision)
    except Exception as e:
        if e.__class__.__module__.startswith("anthropic"):
            raise HTTPException(502, f"Vision request failed: {e}") from e
        raise
    info["counters"] = detect.measure_counters(DATA_DIR, pg, s, pg.drawing.project.finishes or {})
    db.flush()
    db.refresh(pg)
    return {"info": info, "page": page_json(pg, with_rooms=True, settings=s)}


@app.post("/api/projects/{pid}/detect-all")
def detect_all(pid: str, body: DetectIn, db: Session = Depends(get_db)):
    """Detect rooms on every sheet that is in the BOQ. Runs twice so sheets without their own scale can
    borrow it from a sibling measured in the first pass. Reviewed and manual rooms are kept."""
    p = _get(db, Project, pid)
    s = merged_settings(p.settings)
    key = _vision_key(db)
    pages = [pg for d in p.drawings for pg in d.pages if pg.include]
    results = {}
    for _ in range(2):
        for pg in pages:
            if _ == 1 and pg.mm_per_unit and pg.id in results:
                continue
            try:
                results[pg.id] = detect.detect_rooms(db, DATA_DIR, pg, s, key, body.use_vision and bool(key))
                results[pg.id]["counters"] = detect.measure_counters(DATA_DIR, pg, s, p.finishes or {})
            except Exception as e:  # one bad sheet must not stop the set
                results[pg.id] = {"error": str(e)}
            db.flush()
    rooms = sum(len(pg.rooms) for pg in pages)
    return {"pages": len(pages), "rooms": rooms, "results": results, "project": project_json(p, full=True)}


class FillIn(BaseModel):
    x: float
    y: float


@app.post("/api/pages/{page_id}/fill")
def fill(page_id: str, body: FillIn, db: Session = Depends(get_db)):
    """Click-to-measure: returns the enclosed region around a point (not saved)."""
    pg = _get(db, Page, page_id)
    reg = detect.fill_at(DATA_DIR, pg, body.x, body.y)
    if reg is None:
        raise HTTPException(422, "No enclosed area found at that point — draw the outline instead")
    return {"polygon": reg.polygon, "area_units": reg.area_units, "perimeter_units": reg.perimeter_units}


# ----------------------------------------------------------------------------- rooms
class RoomIn(BaseModel):
    name: str = ""
    category: str | None = None
    polygon: list[list[float]] = []
    area_units: float | None = None
    perimeter_units: float | None = None
    manual_area_m2: float | None = None


class RoomPatch(BaseModel):
    finishes: dict | None = None
    counter_length_m: float | None = None
    clear_counter: bool | None = None
    measure_counter: bool | None = None
    split: dict | None = None
    clear_split: bool | None = None
    name: str | None = None
    category: str | None = None
    polygon: list[list[float]] | None = None
    manual_area_m2: float | None = None
    manual_perimeter_m: float | None = None
    clear_manual: bool | None = None
    height_m: float | None = None
    clear_height: bool | None = None
    doors: int | None = None
    deduction_m2: float | None = None
    reviewed: bool | None = None
    notes: str | None = None
    area_source: str | None = None


CATS = {"wet", "kitchen", "dry", "external", "excluded"}


def _clean_split(r: Room, sp: dict, s: dict) -> dict:
    """Validate a divider set by the user: straight line in % of the enclosing rectangle that separates the
    two room markers. A user divider is no longer an estimate; it carries the transition source."""
    cur = r.split or {}
    line = sp.get("line", cur.get("line"))
    markers = sp.get("markers") or cur.get("markers")
    parts = r.name.split(" / ")
    if not markers and r.polygon:
        # the two room labels when both are on the sheet, else the quarter points of the outline
        labels = (r.page.analysis or {}).get("labels", []) if r.page else []
        found = [next((lb["pos"] for lb in labels if lb["name"] == p and lb.get("pos")), None) for p in parts]
        if len(found) == 2 and all(found):
            markers = [list(found[0]), list(found[1])]
        else:
            x0, y0, x1, y1 = shares.bbox(r.polygon)
            markers = [[x0 + (x1 - x0) * 0.25, (y0 + y1) / 2], [x0 + (x1 - x0) * 0.75, (y0 + y1) / 2]]
    old_sh = cur.get("shares") or [{}, {}]
    new_sh = sp.get("shares") or old_sh
    if len(new_sh) != 2:
        raise HTTPException(400, "a divided floor has exactly two shares")
    out_sh = []
    for i, sh in enumerate(new_sh):
        base = old_sh[i] if i < len(old_sh) else {}
        name = str(sh.get("name") or base.get("name") or (parts[i] if len(parts) == 2 else f"{r.name} ({i + 1})"))
        cat = sh.get("category") or base.get("category") or classify(name, s["rules"])[0]
        if cat not in CATS:
            raise HTTPException(400, "bad category")
        fin = sh.get("finishes", base.get("finishes")) or {}
        fin = {k: str(v).strip().upper() for k, v in fin.items() if k in ("floor", "wall", "ceiling", "skirting") and v}
        out_sh.append({"name": name.strip(), "category": cat, "finishes": fin})
    try:
        line = [float(v) for v in (line or [])]
        shares.split(r.polygon or [], line, markers)
    except (shares.SplitError, TypeError, ValueError) as e:
        raise HTTPException(422, f"Divider not usable: {e}") from e
    return {"line": line, "markers": markers, "shares": out_sh, "estimated": False,
            "source": str(sp.get("source") or cur.get("source") or "set by hand").strip()}


@app.post("/api/pages/{page_id}/rooms")
def add_room(page_id: str, body: RoomIn, db: Session = Depends(get_db)):
    pg = _get(db, Page, page_id)
    s = merged_settings(pg.drawing.project.settings)
    cat, locked = (body.category, True) if body.category in CATS else (classify(body.name, s["rules"])[0], False)
    poly = body.polygon
    area_u = body.area_units if body.area_units is not None else regions.polygon_area(poly)
    per_u = body.perimeter_units if body.perimeter_units is not None else regions.polygon_perimeter(poly)
    r = Room(page_id=pg.id, name=body.name.strip(), category=cat, category_locked=locked, polygon=poly,
             poly_area_units=area_u, poly_perimeter_units=per_u, manual_area_m2=body.manual_area_m2,
             source="manual", confidence=1.0, reviewed=True, area_source="polygon")
    db.add(r)
    db.flush()
    return room_json(r, pg, s)


@app.patch("/api/rooms/{room_id}")
def patch_room(room_id: str, body: RoomPatch, db: Session = Depends(get_db)):
    r = _get(db, Room, room_id)
    pg = r.page
    s = merged_settings(pg.drawing.project.settings)
    if body.name is not None:
        r.name = body.name.strip()
        if not r.category_locked:
            r.category, _ = classify(r.name, s["rules"])
    if body.category is not None:
        if body.category not in CATS:
            raise HTTPException(400, "bad category")
        r.category, r.category_locked = body.category, True
    if body.polygon is not None:
        r.polygon = body.polygon
        r.poly_area_units = regions.polygon_area(body.polygon)
        r.poly_perimeter_units = regions.polygon_perimeter(body.polygon)
        r.area_source = "polygon"
    for k in ("manual_area_m2", "manual_perimeter_m", "height_m", "doors", "deduction_m2", "reviewed", "notes"):
        v = getattr(body, k)
        if v is not None:
            setattr(r, k, v)
    if body.finishes is not None:
        f = {k: (str(v).strip().upper() or None) if v else None for k, v in body.finishes.items()
             if k in ("floor", "wall", "ceiling", "skirting")}
        r.finishes = {**(r.finishes or {}), **f}
        r.finishes = {k: v for k, v in r.finishes.items() if v}
        r.finishes_source = "manual"
    if body.area_source in ("polygon", "label"):
        r.area_source = body.area_source
    if body.clear_manual:
        r.manual_area_m2 = r.manual_perimeter_m = None
    if body.counter_length_m is not None:
        if body.counter_length_m < 0:
            raise HTTPException(400, "counter length must be positive")
        r.counter_length_m = body.counter_length_m
    if body.clear_counter:
        r.counter_length_m = None
    if body.split is not None:
        r.split = _clean_split(r, body.split, s)
    if body.clear_split:
        r.split = None
    schedule = pg.drawing.project.finishes or {}
    outline_changed = body.polygon is not None or body.category is not None or body.finishes is not None
    if body.measure_counter or (outline_changed and detect.needs_counter(r, schedule)):
        try:
            detect.measure_counter(DATA_DIR, pg, r, s)
        except Exception:  # a measuring problem must never lose the user's edit
            r.counter_auto_m, r.counter_runs = None, []
    if body.clear_height:
        r.height_m = None
    return room_json(r, pg, s)


@app.delete("/api/rooms/{room_id}")
def delete_room(room_id: str, db: Session = Depends(get_db)):
    db.delete(_get(db, Room, room_id))
    return {"ok": True}


# ----------------------------------------------------------------------------- BOQ + exports
class ItemsPatch(BaseModel):
    items: dict[str, dict]


@app.get("/api/projects/{pid}/boq")
def get_boq(pid: str, lang: str = "en", db: Session = Depends(get_db)):
    return build_boq(_get(db, Project, pid), lang if lang in ("en", "ar") else "en")


@app.patch("/api/projects/{pid}/items")
def patch_items(pid: str, body: ItemsPatch, db: Session = Depends(get_db)):
    p = _get(db, Project, pid)
    cur = {k: dict(v) for k, v in (p.items or {}).items()}
    for code, ov in body.items.items():
        e = cur.setdefault(code, {})
        for k in ("rate", "wastage", "description_en", "description_ar"):
            if k in ov:
                v = ov[k]
                if v in ("", None):
                    e.pop(k, None)
                else:
                    e[k] = float(v) if k in ("rate", "wastage") else str(v)
    p.items = cur
    return {"items": p.items}


def _fname(p: Project, lang: str, ext: str) -> str:
    base = re.sub(r"[^A-Za-z0-9_-]+", "_", p.name).strip("_") or "project"
    return f"BOQ_{base}_{lang}.{ext}"


@app.get("/api/projects/{pid}/export.xlsx")
def export_xlsx(pid: str, lang: str = "en", db: Session = Depends(get_db)):
    p = _get(db, Project, pid)
    _strict_gate(p)
    data = exports.build_xlsx(p, build_boq(p, lang if lang in ("en", "ar") else "en"), _evidence_rows(p))
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{_fname(p, lang, "xlsx")}"'})


@app.get("/api/projects/{pid}/export.pdf")
def export_pdf(pid: str, lang: str = "en", db: Session = Depends(get_db)):
    p = _get(db, Project, pid)
    _strict_gate(p)
    data = exports.build_pdf(p, build_boq(p, lang if lang in ("en", "ar") else "en"))
    return Response(data, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{_fname(p, lang, "pdf")}"'})


# ----------------------------------------------------------------------------- evidence review (RC5)
def _snapshot(p: Project) -> list[dict]:
    return evidence.snapshot(build_boq(p, "en")["items"])


def _current(rows: list[Evidence]) -> set[str]:
    """Current = the latest submission for the same subject (not acceptance)."""
    latest: dict[str, Evidence] = {}
    for e in rows:
        latest[e.subject] = e
    return {e.id for e in latest.values()}


def signoff_status(p: Project) -> dict:
    fp = evidence.fingerprint(_snapshot(p))
    rec = p.reconciliations[-1] if p.reconciliations else None
    out = {"status": "none", "fingerprint": fp, "reconciliation": None, "signoff": None}
    if rec is None:
        return out
    out["reconciliation"] = _rec_json(rec)
    if not rec.complete:
        out["status"] = "mismatch"
        return out
    if rec.fingerprint != fp:
        out["status"] = "stale"     # the BOQ changed after the comparison: reconcile again
        return out
    qs = [e for e in p.evidence if e.kind == "qs_signoff"]
    last = qs[-1] if qs else None
    if last and last.inputs.get("reconciliation_id") == rec.id and last.inputs.get("fingerprint") == fp \
            and last.inputs.get("csv_sha256") == rec.csv_sha256 and last.reviewer == rec.reviewer:
        out["status"], out["signoff"] = "signed", _ev_json(last, {last.id})
    else:
        out["status"] = "reconciled"
    return out


def _strict_gate(p: Project) -> None:
    if merged_settings(p.settings).get("strict_validation") and signoff_status(p)["status"] != "signed":
        raise HTTPException(409, "Strict validation is on: reconcile the BOQ with an independent measurement "
                                 "and attach the QS sign-off before exporting")


def _ev_json(e: Evidence, current: set[str], routes: dict | None = None) -> dict:
    d = {"id": e.id, "subject": e.subject, "kind": e.kind, "filename": e.filename, "sha256": e.sha256,
         "size": e.size, "page": e.page, "reference": e.reference, "reviewer": e.reviewer,
         "declaration": e.declaration, "inputs": e.inputs or {}, "result": e.result or {},
         "created_at": e.created_at.isoformat(), "current": e.id in current}
    if e.kind == "route" and routes is not None:
        rt = routes.get((e.inputs or {}).get("line_id"))
        # changing the saved plan invalidates the comparison
        d["comparison_valid"] = bool(rt) and evidence.legs_fingerprint(rt.legs) == (e.inputs or {}).get("provisional_fp")
    return d


def _rec_json(r: Reconciliation) -> dict:
    return {"id": r.id, "reviewer": r.reviewer, "document_id": r.document_id, "scope": r.scope,
            "csv_sha256": r.csv_sha256, "fingerprint": r.fingerprint, "complete": r.complete, "rows": r.rows,
            "created_at": r.created_at.isoformat()}


def _route_json(r: Route) -> dict:
    return {"id": r.id, "line_id": r.line_id, "service": r.service, "size": r.size, "location": r.location,
            "legs": r.legs, "net_m": round(evidence.route_net(r.legs), 3) if r.legs else 0.0,
            "updated_at": (r.updated_at or r.created_at).isoformat()}


def _evidence_rows(p: Project) -> list[dict]:
    cur = _current(p.evidence)
    routes = {r.line_id: r for r in p.routes}
    return [_ev_json(e, cur, routes) for e in p.evidence]


@app.get("/api/projects/{pid}/evidence")
def list_evidence(pid: str, db: Session = Depends(get_db)):
    p = _get(db, Project, pid)
    return {"submissions": _evidence_rows(p), "routes": [_route_json(r) for r in p.routes],
            "signoff": signoff_status(p), "reconciliations": [_rec_json(r) for r in p.reconciliations]}


@app.post("/api/projects/{pid}/evidence")
def add_evidence(pid: str, file: UploadFile = File(...), subject: str = Form(""), kind: str = Form("document"),
                 page: int = Form(...), reference: str = Form(...), reviewer: str = Form(...),
                 declaration: bool = Form(False), inputs: str = Form(""), db: Session = Depends(get_db)):
    p = _get(db, Project, pid)
    s = merged_settings(p.settings)
    kind = kind.strip()
    if kind not in ("document", "steel", "route", "qs_signoff"):
        raise HTTPException(400, "unknown evidence kind")
    reference, reviewer, subject = reference.strip(), reviewer.strip(), subject.strip()
    if not reference:
        raise HTTPException(422, "Reference is required: document, revision and exact location")
    if not reviewer:
        raise HTTPException(422, "Reviewer is required")
    if not declaration:
        raise HTTPException(422, "Tick the declaration: the PDF is a trusted copy of the controlling document")
    data = file.file.read(evidence.MAX_PDF_BYTES + 1)
    try:
        evidence.check_pdf(data, page)
    except evidence.EvidenceError as e:
        raise HTTPException(422, str(e)) from e
    stored_inputs: dict = {}
    result: dict = {}
    try:
        if kind == "steel":
            if not subject:
                raise HTTPException(422, "Name the member, e.g. C2 upper roof")
            subject = f"steel:{subject}"
            stored_inputs = {"groups": inputs}
            result = evidence.steel_result(inputs)
        elif kind == "route":
            rt = next((r for r in p.routes if r.line_id == subject), None)
            if rt is None:
                raise HTTPException(422, "Save the provisional route for this line ID first")
            legs = evidence.parse_legs(inputs)
            sub, prov = evidence.route_net(legs), evidence.route_net(rt.legs)
            stored_inputs = {"line_id": rt.line_id, "legs": legs, "provisional_fp": evidence.legs_fingerprint(rt.legs)}
            result = {"submitted_net_m": round(sub, 3), "provisional_net_m": round(prov, 3),
                      "delta_m": round(sub - prov, 3)}
            subject = f"route:{rt.line_id}"
        elif kind == "qs_signoff":
            st = signoff_status(p)
            rec = p.reconciliations[-1] if p.reconciliations else None
            if st["status"] not in ("reconciled", "signed") or rec is None:
                raise HTTPException(409, "QS sign-off needs a complete match with the current BOQ first "
                                         f"(reconciliation status: {st['status']})")
            if reviewer != rec.reviewer:
                raise HTTPException(422, f"Use the same reviewer name as the reconciliation: {rec.reviewer}")
            subject = "qs"
            stored_inputs = {"reconciliation_id": rec.id, "fingerprint": st["fingerprint"],
                             "csv_sha256": rec.csv_sha256}
        else:
            subject = subject or "general"
    except evidence.EvidenceError as e:
        raise HTTPException(422, str(e)) from e
    if kind == "route" and not s.get("include_mechanical"):
        rt = next(r for r in p.routes if f"route:{r.line_id}" == subject)
        if rt.service == "mechanical":
            raise HTTPException(422, "Mechanical is off for this project (Rules)")
    ev = Evidence(project_id=p.id, subject=subject, kind=kind, filename=Path(file.filename or "evidence.pdf").name,
                  stored_path="", sha256=evidence.sha256(data), size=len(data), page=page, reference=reference,
                  reviewer=reviewer, declaration=True, inputs=stored_inputs, result=result)
    db.add(ev)
    db.flush()
    d = DATA_DIR / "evidence" / p.id
    d.mkdir(parents=True, exist_ok=True)
    dest = d / f"{ev.id}.pdf"
    dest.write_bytes(data)
    ev.stored_path = str(dest)
    db.flush()
    db.refresh(p)
    return _ev_json(ev, _current(p.evidence), {r.line_id: r for r in p.routes})


@app.get("/api/evidence/{eid}/file")
def evidence_file(eid: str, db: Session = Depends(get_db)):
    e = _get(db, Evidence, eid)
    f = Path(e.stored_path)
    if not f.exists() or evidence.sha256(f.read_bytes()) != e.sha256:
        raise HTTPException(410, "The stored file is missing or does not match its recorded SHA-256")
    return FileResponse(f, media_type="application/pdf", filename=e.filename)


@app.get("/api/projects/{pid}/independent-template.csv")
def independent_template(pid: str, db: Session = Depends(get_db)):
    p = _get(db, Project, pid)
    data = evidence.blank_template(_snapshot(p))
    return Response(data, media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{_fname(p, "en", "csv").replace(".csv", "-independent-blank.csv")}"'})


@app.post("/api/projects/{pid}/reconcile")
def reconcile(pid: str, file: UploadFile = File(...), reviewer: str = Form(...), document_id: str = Form(...),
              scope: str = Form(...), db: Session = Depends(get_db)):
    p = _get(db, Project, pid)
    reviewer, document_id, scope = reviewer.strip(), document_id.strip(), scope.strip()
    if not (reviewer and document_id and scope):
        raise HTTPException(422, "Reviewer, document ID and scope are required")
    raw = file.file.read(5 * 1024 * 1024 + 1)
    if len(raw) > 5 * 1024 * 1024:
        raise HTTPException(422, "The CSV is larger than 5 MB")
    try:
        text = raw.decode("utf-8-sig")
        ind = evidence.parse_independent(text)
    except UnicodeDecodeError as e:
        raise HTTPException(422, "The CSV must be UTF-8 text") from e
    except evidence.EvidenceError as e:
        raise HTTPException(422, str(e)) from e
    snap = _snapshot(p)
    rows, complete = evidence.compare(snap, ind)
    rec = Reconciliation(project_id=p.id, reviewer=reviewer, document_id=document_id, scope=scope,
                         csv_sha256=evidence.sha256(raw), fingerprint=evidence.fingerprint(snap),
                         complete=complete, rows=rows)
    db.add(rec)
    db.flush()
    db.refresh(p)
    return {"reconciliation": _rec_json(rec), "signoff": signoff_status(p)}


class RouteIn(BaseModel):
    line_id: str
    service: str = "electrical"
    size: str = ""
    location: str = ""
    legs: str | list = ""


@app.post("/api/projects/{pid}/routes")
def save_route(pid: str, body: RouteIn, db: Session = Depends(get_db)):
    """Save (or replace) the provisional route of one circuit / line ID."""
    p = _get(db, Project, pid)
    s = merged_settings(p.settings)
    line_id = body.line_id.strip()
    if not line_id:
        raise HTTPException(422, "Line or circuit ID is required")
    if body.service not in evidence.SERVICES:
        raise HTTPException(422, "Service must be electrical, plumbing or mechanical")
    if body.service == "mechanical" and not s.get("include_mechanical"):
        raise HTTPException(422, "Mechanical is off for this project (Rules)")
    try:
        legs = evidence.parse_legs(body.legs)
    except evidence.EvidenceError as e:
        raise HTTPException(422, str(e)) from e
    rt = next((r for r in p.routes if r.line_id == line_id), None)
    if rt is None:
        rt = Route(project_id=p.id, line_id=line_id)
        db.add(rt)
    rt.service, rt.size, rt.location, rt.legs = body.service, body.size.strip(), body.location.strip(), legs
    db.flush()
    return _route_json(rt)


@app.delete("/api/routes/{rid}")
def delete_route(rid: str, db: Session = Depends(get_db)):
    db.delete(_get(db, Route, rid))
    return {"ok": True}


# ----------------------------------------------------------------------------- app settings
class KeyIn(BaseModel):
    api_key: str | None = None


@app.get("/api/settings/vision")
def vision_status(db: Session = Depends(get_db)):
    import os
    s = db.get(AppSetting, "anthropic_api_key")
    return {"configured": bool(_vision_key(db)), "from_env": bool(os.environ.get("ANTHROPIC_API_KEY")),
            "stored": bool(s), "model": vision.MODEL}


@app.put("/api/settings/vision")
def set_vision_key(body: KeyIn, db: Session = Depends(get_db)):
    """Write-only: the key is never returned by any endpoint."""
    s = db.get(AppSetting, "anthropic_api_key")
    if not body.api_key:
        if s:
            db.delete(s)
    elif s:
        s.value = body.api_key.strip()
    else:
        db.add(AppSetting(key="anthropic_api_key", value=body.api_key.strip()))
    return {"ok": True}
