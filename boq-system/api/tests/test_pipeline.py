import io
import os
import tempfile
from pathlib import Path

import pytest

TMP = tempfile.mkdtemp()
os.environ["BOQ_DATA_DIR"] = TMP
os.environ["DATABASE_URL"] = f"sqlite:///{TMP}/t.db"
os.environ.pop("ANTHROPIC_API_KEY", None)

from fastapi.testclient import TestClient  # noqa: E402

from app.ingest import parse_dims  # noqa: E402
from app.main import app  # noqa: E402
from app.rules import DEFAULT_RULES, classify  # noqa: E402
from tests.fixtures import make_plan  # noqa: E402

client = TestClient(app)


def test_parse_dims():
    assert parse_dims("BATH 1800x2000") == [1800, 2000]
    assert parse_dims("3.60 X 4.20") == [3600, 4200]
    assert parse_dims("180×200") == [1800, 2000]
    assert parse_dims("BEDROOM") is None


@pytest.mark.parametrize("name,cat", [
    ("BATH", "wet"), ("MASTER BATHROOM", "wet"), ("W.C", "wet"), ("MAID BATH", "wet"), ("LAUNDRY", "wet"),
    ("KITCHEN", "kitchen"), ("BEDROOM 2", "dry"), ("MAJLIS", "dry"), ("BALCONY", "external"),
    ("حمام", "wet"), ("مطبخ", "kitchen"), ("غرفة نوم", "dry"), ("STORE", "dry"),
    ("OUTDOOR T&B", "wet"), ("MAID'S T&B", "wet"), ("T&B-02", "wet"), ("OUTDOOR KITCHEN", "kitchen"),
    ("LIFT LOBBY", "dry"), ("LIFT", "external"), ("BBQ AREA & OUTDOOR SITTING", "external"), ("GYM T&B", "wet"),
])
def test_classify(name, cat):
    assert classify(name, DEFAULT_RULES)[0] == cat


def _project_with_plan(**kw) -> tuple:
    p = client.post("/api/projects", json={"name": "Villa Test", "client": "ACME"}).json()
    path = Path(TMP) / "plan.pdf"
    expect = make_plan(path, **kw)
    with path.open("rb") as fh:
        r = client.post(f"/api/projects/{p['id']}/drawings", files=[("files", ("plan.pdf", fh, "application/pdf"))])
    assert r.status_code == 200, r.text
    page = r.json()[0]["pages"][0]
    return p, page, expect


@pytest.mark.parametrize("door_gap", [True, False])
def test_detect_rooms_and_scale(door_gap):
    p, page, expect = _project_with_plan(door_gap=door_gap)
    assert page["has_text"] and page["label_count"] == 4
    assert page["scale_source"] == "text"
    r = client.post(f"/api/pages/{page['id']}/detect", json={})
    assert r.status_code == 200, r.text
    data = r.json()
    rooms = {rm["name"]: rm for rm in data["page"]["rooms"]}
    assert set(rooms) == {"BEDROOM", "BATH", "KITCHEN", "CORRIDOR"}
    assert data["page"]["scale_source"] == "text"  # confirmed by labels
    assert abs(data["info"]["scale_from_labels"] / data["info"]["scale_from_text"] - 1) < 0.03
    for name, area in expect.items():
        got = rooms[name.upper()]["qty"]["area_m2"]
        assert got == pytest.approx(area, rel=0.04), (name, got, area)
    assert rooms["BATH"]["category"] == "wet"
    assert rooms["KITCHEN"]["category"] == "kitchen"


def test_scale_inferred_from_labels_without_text():
    p, page, expect = _project_with_plan(with_scale_text=False)
    assert page["mm_per_unit"] is None
    data = client.post(f"/api/pages/{page['id']}/detect", json={}).json()
    assert data["page"]["scale_source"] == "labels"
    assert data["page"]["mm_per_unit"] == pytest.approx(25.4 / 72 * 100, rel=0.03)


def test_boq_and_exports():
    p, page, _ = _project_with_plan()
    client.post(f"/api/pages/{page['id']}/detect", json={})
    boq = client.get(f"/api/projects/{p['id']}/boq").json()
    codes = {i["code"] for i in boq["items"]}
    assert {"F.1.1", "F.1.2", "F.2.1", "F.4.1", "F.5.1", "F.5.2"} <= codes
    assert not boq["ready"]  # ceiling height missing + scale unconfirmed
    assert any(i["code"] == "ceiling_height_missing" for i in boq["issues"])
    assert "F.3.3" not in codes  # walls need a height
    client.patch(f"/api/projects/{p['id']}", json={"settings": {"ceiling_height_m": 3.0}})
    client.patch(f"/api/pages/{page['id']}", json={"scale_confirmed": True})
    pg = client.get(f"/api/pages/{page['id']}").json()
    for rm in pg["rooms"]:
        client.patch(f"/api/rooms/{rm['id']}", json={"reviewed": True})
    client.patch(f"/api/projects/{p['id']}/items", json={"items": {"F.1.1": {"rate": 120, "wastage": 5}}})
    boq = client.get(f"/api/projects/{p['id']}/boq?lang=ar").json()
    assert boq["ready"], boq["issues"]
    it = next(i for i in boq["items"] if i["code"] == "F.1.1")
    assert it["amount"] == pytest.approx(it["qty"] * 1.05 * 120, rel=1e-3)
    bath = next(r for r in boq["rooms"] if r["name"] == "BATH")
    # 1.8x2.0 bath, perimeter 7.6 m, full height 3.0 m tiles minus one 0.9x2.1 door
    assert bath["wall_tile_m2"] == pytest.approx(7.6 * 3.0 - 0.9 * 2.1, rel=0.05)
    for lang in ("en", "ar"):
        x = client.get(f"/api/projects/{p['id']}/export.xlsx?lang={lang}")
        assert x.status_code == 200 and x.content[:2] == b"PK"
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(x.content))
        assert len(wb.sheetnames) == 4
        pdf = client.get(f"/api/projects/{p['id']}/export.pdf?lang={lang}")
        assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"


def test_fill_and_manual_room():
    p, page, _ = _project_with_plan()
    # click inside the bedroom (x 200..4200, y 200..3800 mm at 1:100 offset 150pt)
    k = 72 / 25.4 / 100
    r = client.post(f"/api/pages/{page['id']}/fill", json={"x": 150 + 1000 * k, "y": 150 + 1000 * k})
    assert r.status_code == 200
    room = client.post(f"/api/pages/{page['id']}/rooms", json={"name": "Store", **{
        "polygon": r.json()["polygon"], "area_units": r.json()["area_units"],
        "perimeter_units": r.json()["perimeter_units"]}}).json()
    assert room["category"] == "dry" and room["qty"]["area_m2"] == pytest.approx(14.4, rel=0.05)


def test_calibrate():
    p, page, _ = _project_with_plan()
    k = 72 / 25.4 / 100
    r = client.post(f"/api/pages/{page['id']}/calibrate",
                    json={"p1": [0, 0], "p2": [1000 * k, 0], "distance_mm": 1000}).json()
    assert r["scale_source"] == "calibrated" and r["mm_per_unit"] == pytest.approx(25.4 / 72 * 100)


def test_image_upload():
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (800, 600), "white")
    d = ImageDraw.Draw(im)
    d.rectangle([100, 100, 500, 400], outline="black", width=6)
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    p = client.post("/api/projects", json={"name": "Scan"}).json()
    r = client.post(f"/api/projects/{p['id']}/drawings", files=[("files", ("scan.png", buf.getvalue(), "image/png"))])
    page = r.json()[0]["pages"][0]
    assert page["units"] == "px" and not page["has_text"]
    det = client.post(f"/api/pages/{page['id']}/detect", json={}).json()
    assert det["info"].get("needs_vision_key")
    f = client.post(f"/api/pages/{page['id']}/fill", json={"x": 300, "y": 250}).json()
    assert f["area_units"] == pytest.approx(394 * 294, rel=0.05)


def test_rotated_labels_furniture_and_label_scale():
    from tests.fixtures import make_rotated_furnished_plan
    p = client.post("/api/projects", json={"name": "Rotated"}).json()
    path = Path(TMP) / "rot.pdf"
    expect = make_rotated_furnished_plan(path)
    with path.open("rb") as fh:
        page = client.post(f"/api/projects/{p['id']}/drawings",
                           files=[("files", ("rot.pdf", fh, "application/pdf"))]).json()[0]["pages"][0]
    assert page["sheet_type"] == "plan" and page["include"] and page["mm_per_unit"] is None
    res = client.post(f"/api/projects/{p['id']}/detect-all", json={}).json()
    pg = client.get(f"/api/pages/{page['id']}").json()
    rooms = {r["name"]: r for r in pg["rooms"]}
    assert set(rooms) == set(expect), rooms.keys()
    assert rooms["MASTER BEDROOM"]["label_dims_mm"] == [4000, 4800]
    assert pg["scale_source"] == "labels"
    assert pg["mm_per_unit"] == pytest.approx(25.4 / 72 * 100, rel=0.01)  # snapped to 1:100
    for name, area in expect.items():
        assert rooms[name]["qty"]["area_m2"] == pytest.approx(area, rel=0.05), name
    # the table under the DINING label must not be measured as the room
    assert rooms["DINING"]["qty"]["source"] == "polygon"
    assert res["rooms"] == 3


def test_sheet_classification_and_dedupe():
    from app.ingest import classify_sheet
    L = lambda t, s=12: {"text": t, "size": s}  # noqa: E731
    assert classify_sheet([L("GROUND FLOOR PLAN")], 5)[0] == "plan"
    assert classify_sheet([L("GROUND FLOOR THERMAL PLAN")], 5)[0] == "derived"
    assert classify_sheet([L("FIRST FLOOR ELECTRICAL LAYOUT")], 5)[0] == "mep"
    assert classify_sheet([L("FOUNDATION PLAN")], 0)[0] == "structural"
    assert classify_sheet([L("FRONT ELEVATION")], 0)[0] == "other"
    assert classify_sheet([L("FRONT BOUNDARY WALL PLAN")], 2)[0] == "other"
    assert classify_sheet([L("ROOF DECK PLAN")], 3)[1] == "Roof Deck"


def test_finish_schedule_tags_and_coded_boq():
    p, page, _ = _project_with_plan(finishes=True)
    proj = client.get(f"/api/projects/{p['id']}").json()
    sched = proj["finishes"]
    assert {"F-2", "F-3", "W-1", "W-2", "W-3", "C-1", "C-2", "SK-1", "SK-2"} <= set(sched)
    assert sched["W-1"]["treatment"] == "paint" and sched["W-2"]["treatment"] == "tile"
    assert sched["W-3"]["treatment"] == "mixed" and sched["F-3"]["kind"] == "floor"
    client.post(f"/api/pages/{page['id']}/detect", json={})
    rooms = {r["name"]: r for r in client.get(f"/api/pages/{page['id']}").json()["rooms"]}
    assert rooms["BEDROOM"]["finishes"] == {"floor": "F-2", "wall": "W-1", "ceiling": "C-1", "skirting": "SK-1"}
    assert rooms["BATH"]["finishes"] == {"floor": "F-3", "wall": "W-2", "ceiling": "C-2"}
    assert rooms["KITCHEN"]["finishes"]["wall"] == "W-3"
    assert rooms["CORRIDOR"]["finishes"] == {}  # lone window tag 'W-3' ignored
    client.patch(f"/api/projects/{p['id']}", json={"settings": {"ceiling_height_m": 3.0}})
    boq = client.get(f"/api/projects/{p['id']}/boq").json()
    items = {i["key"]: i for i in boq["items"]}
    assert items["FL:F-2"]["qty"] == pytest.approx(rooms["BEDROOM"]["qty"]["area_m2"] + rooms["KITCHEN"]["qty"]["area_m2"], rel=1e-3)
    assert "PORCELAIN" in items["FL:F-2"]["description"] and items["FL:F-2"]["finish_code"] == "F-2"
    assert {"WT:W-2", "WP:W-1", "WT:W-3", "WP:W-3", "CL:C-1", "CL:C-2", "SK:SK-1", "SK:SK-2"} <= set(items)
    assert items["SK:SK-1"]["unit"] == "m"
    # kitchen W-3: 0.6 m tiled band over the perimeter, the rest of the wall painted
    k = rooms["KITCHEN"]["qty"]
    assert items["WT:W-3"]["qty"] == pytest.approx(k["perimeter_m"] * 0.6, rel=1e-3)
    assert any(i["code"] == "counter_missing" and "KITCHEN" in i["text"] for i in boq["issues"])
    # with a counter length the band follows the worktop only; the rest of the wall is painted
    wp_before = items["WP:W-3"]["qty"]
    kid = rooms["KITCHEN"]["id"]
    kq = client.patch(f"/api/rooms/{kid}", json={"counter_length_m": 4.2}).json()
    assert kq["counter_length_m"] == 4.2 and kq["qty"]["counter_band"] and not kq["qty"]["counter_assumed"]
    b2 = client.get(f"/api/projects/{p['id']}/boq").json()
    i2 = {i["key"]: i for i in b2["items"]}
    assert i2["WT:W-3"]["qty"] == pytest.approx(4.2 * 0.6, rel=1e-3)
    assert i2["WT:W-3"]["qty"] + i2["WP:W-3"]["qty"] == pytest.approx(
        items["WT:W-3"]["qty"] + wp_before, rel=1e-3)  # same wall area, split differently
    assert not any(i["code"] == "counter_missing" for i in b2["issues"])
    client.patch(f"/api/rooms/{kid}", json={"clear_counter": True})
    # bath has no SK code -> no skirting; corridor keeps generic items
    assert "F.4.1" in items and all(r["name"] != "BATH" for i in boq["items"] if i["unit"] == "m" for r in i["rooms"])
    assert any(i["code"] == "room_no_finish" for i in boq["issues"])
    # rates are keyed by item key and survive renumbering
    client.patch(f"/api/projects/{p['id']}/items", json={"items": {"FL:F-2": {"rate": 80}}})
    boq = client.get(f"/api/projects/{p['id']}/boq?lang=ar").json()
    it = next(i for i in boq["items"] if i["key"] == "FL:F-2")
    assert it["rate"] == 80 and it["code"].startswith("F.1.")
    # manual override wins over tags on re-detect
    client.patch(f"/api/rooms/{rooms['BEDROOM']['id']}", json={"finishes": {"floor": "F-3"}, "reviewed": True})
    client.post(f"/api/pages/{page['id']}/detect", json={})
    bed = next(r for r in client.get(f"/api/pages/{page['id']}").json()["rooms"] if r["name"] == "BEDROOM")
    assert bed["finishes"]["floor"] == "F-3" and bed["finishes_source"] == "manual"
    for lang in ("en", "ar"):
        assert client.get(f"/api/projects/{p['id']}/export.xlsx?lang={lang}").status_code == 200
        assert client.get(f"/api/projects/{p['id']}/export.pdf?lang={lang}").content[:4] == b"%PDF"


def test_counter_measured_from_drawing():
    p, page, _ = _project_with_plan(finishes=True, counters=True)
    client.patch(f"/api/projects/{p['id']}", json={"settings": {"ceiling_height_m": 3.0}})
    r = client.post(f"/api/pages/{page['id']}/detect", json={}).json()
    assert r["info"]["counters"] == 1
    rooms = {x["name"]: x for x in r["page"]["rooms"]}
    k = rooms["KITCHEN"]
    assert k["counter_auto_m"] == pytest.approx(5.2, abs=0.15)
    assert len(k["counter_runs"]) == 2 and all(len(run["from"]) == 2 for run in k["counter_runs"])
    assert k["counter_length_m"] is None and k["qty"]["counter_source"] == "drawing"
    assert not k["qty"]["counter_assumed"]
    assert rooms["BEDROOM"]["counter_auto_m"] is None
    boq = client.get(f"/api/projects/{p['id']}/boq").json()
    items = {i["key"]: i for i in boq["items"]}
    assert items["WT:W-3"]["qty"] == pytest.approx(k["counter_auto_m"] * 0.6, rel=1e-3)
    assert not any(i["code"] == "counter_missing" for i in boq["issues"])
    assert any("measured from the counter lines" in a for a in boq["assumptions"])
    # a typed length wins; clearing it goes back to the measured one
    kq = client.patch(f"/api/rooms/{k['id']}", json={"counter_length_m": 3.0}).json()
    assert kq["qty"]["counter_source"] == "manual" and kq["qty"]["counter_m"] == 3.0
    kq = client.patch(f"/api/rooms/{k['id']}", json={"clear_counter": True}).json()
    assert kq["qty"]["counter_source"] == "drawing" and kq["qty"]["counter_m"] == pytest.approx(k["counter_auto_m"])
    # editing the outline re-measures; an explicit re-measure works too
    kq = client.patch(f"/api/rooms/{k['id']}", json={"measure_counter": True}).json()
    assert kq["counter_auto_m"] == pytest.approx(k["counter_auto_m"])


def test_window_schedule_is_not_a_finish_schedule():
    from app.finishes import parse_schedule
    L = lambda t, x, y: {"text": t, "bbox": [x, y, x + 6 * len(t), y + 6], "dir": (1.0, 0.0), "size": 6.6}  # noqa
    rows = [L(f"W - {i}", 80, 100 + i * 10) for i in range(1, 6)] + \
           [L("TINTED/CLEAR WINDOW ALUMINIUM FRAME", 110, 100 + i * 10) for i in range(1, 6)]
    assert parse_schedule(rows) == []
    rows = [L("F - 1", 80, 100), L("APPROVED PORCELAIN FLOOR TILES", 110, 100),
            L("W - 1", 80, 110), L("CEMENT RENDER AND EMULSION PAINT", 110, 110),
            L("C - 1", 80, 120), L("GYPSUM BOARD CEILING WITH PAINT", 110, 120)]
    assert [e["code"] for e in parse_schedule(rows)] == ["F-1", "W-1", "C-1"]


def test_upload_batch_keeps_readable_files():
    p = client.post("/api/projects", json={"name": "Batch"}).json()
    good = Path(TMP) / "good.pdf"
    make_plan(good)
    with good.open("rb") as fh:
        r = client.post(f"/api/projects/{p['id']}/drawings",
                        files=[("files", ("good.pdf", fh, "application/pdf")),
                               ("files", ("bad.pdf", io.BytesIO(b"not a pdf"), "application/pdf"))])
    assert r.status_code == 200
    body = r.json()
    assert body[0]["filename"] == "good.pdf" and body[1]["error"].startswith("Could not read bad.pdf")
    proj = client.get(f"/api/projects/{p['id']}").json()
    assert [d["filename"] for d in proj["drawings"]] == ["good.pdf"]
    r = client.post(f"/api/projects/{p['id']}/drawings",
                    files=[("files", ("bad.pdf", io.BytesIO(b"not a pdf"), "application/pdf"))])
    assert r.status_code == 422


def test_redetect_keeps_typed_edits_and_ratio_rebuilds_label_rooms():
    p, page, _ = _project_with_plan(finishes=True)
    client.post(f"/api/pages/{page['id']}/detect", json={})
    k = next(r for r in client.get(f"/api/pages/{page['id']}").json()["rooms"] if r["name"] == "KITCHEN")
    client.patch(f"/api/rooms/{k['id']}", json={"counter_length_m": 4.4, "height_m": 2.8})
    client.post(f"/api/pages/{page['id']}/detect", json={})
    k2 = next(r for r in client.get(f"/api/pages/{page['id']}").json()["rooms"] if r["name"] == "KITCHEN")
    assert k2["counter_length_m"] == 4.4 and k2["height_m"] == 2.8
    # label-sized room keeps its real size when the scale ratio is typed in
    client.patch(f"/api/rooms/{k2['id']}", json={"area_source": "label"})
    before = next(r for r in client.get(f"/api/pages/{page['id']}").json()["rooms"] if r["id"] == k2["id"])
    pg = client.patch(f"/api/pages/{page['id']}", json={"scale_ratio": 50}).json()
    after = next(r for r in pg["rooms"] if r["id"] == k2["id"])
    if before["polygon"] and before["label_dims_mm"]:
        w0 = max(q[0] for q in before["polygon"]) - min(q[0] for q in before["polygon"])
        w1 = max(q[0] for q in after["polygon"]) - min(q[0] for q in after["polygon"])
        assert w1 == pytest.approx(2 * w0, rel=0.02)


def _kitchen(page_id: str) -> dict:
    return next(r for r in client.get(f"/api/pages/{page_id}").json()["rooms"] if r["name"] == "KITCHEN")


def test_counter_measure_error_keeps_room_edit(monkeypatch):
    from app import counters
    p, page, _ = _project_with_plan(finishes=True, counters=True)
    client.post(f"/api/pages/{page['id']}/detect", json={})
    k = _kitchen(page["id"])
    poly = [[q[0] + 1, q[1]] for q in k["polygon"]]

    def boom(*a, **kw):
        raise RuntimeError("cannot read drawing")

    monkeypatch.setattr(counters, "measure", boom)
    r = client.patch(f"/api/rooms/{k['id']}", json={"polygon": poly})
    assert r.status_code == 200
    assert r.json()["polygon"] == poly and r.json()["counter_auto_m"] is None
    assert _kitchen(page["id"])["polygon"] == poly   # the edit was saved


def test_rules_and_schedule_changes_measure_counters():
    no_kitchen = {**DEFAULT_RULES, "kitchen": [w for w in DEFAULT_RULES["kitchen"] if "KITCHEN" not in w]}
    # rules: the room only becomes a kitchen after the rules change
    p, page, _ = _project_with_plan(counters=True)
    client.patch(f"/api/projects/{p['id']}", json={"settings": {"rules": no_kitchen}})
    client.post(f"/api/pages/{page['id']}/detect", json={})
    k = _kitchen(page["id"])
    assert k["category"] != "kitchen" and k["counter_auto_m"] is None
    client.patch(f"/api/projects/{p['id']}", json={"settings": {"rules": DEFAULT_RULES}})
    k = _kitchen(page["id"])
    assert k["category"] == "kitchen" and k["counter_auto_m"] == pytest.approx(5.2, abs=0.15)
    # schedule: the wall code only becomes 'tiles above counter' after the schedule change
    p, page, _ = _project_with_plan(finishes=True, counters=True)
    client.patch(f"/api/projects/{p['id']}", json={"settings": {"rules": no_kitchen}})
    sched = client.get(f"/api/projects/{p['id']}").json()["finishes"]
    sched["W-3"]["treatment"] = "paint"
    client.patch(f"/api/projects/{p['id']}", json={"finishes": sched})
    client.post(f"/api/pages/{page['id']}/detect", json={})
    assert _kitchen(page["id"])["counter_auto_m"] is None
    sched["W-3"]["treatment"] = "mixed"
    client.patch(f"/api/projects/{p['id']}", json={"finishes": sched})
    assert _kitchen(page["id"])["counter_auto_m"] == pytest.approx(5.2, abs=0.15)


def test_counter_run_capped_at_wall_length():
    p, page, _ = _project_with_plan(finishes=True)
    client.patch(f"/api/projects/{p['id']}", json={"settings": {"ceiling_height_m": 3.0}})
    client.post(f"/api/pages/{page['id']}/detect", json={})
    k = _kitchen(page["id"])
    kq = client.patch(f"/api/rooms/{k['id']}", json={"counter_length_m": 100}).json()["qty"]
    s = client.get(f"/api/projects/{p['id']}").json()["settings"]
    wall_len = kq["perimeter_m"] - kq["doors"] * s["door_width_m"]
    assert kq["wall_tile_m2"] == pytest.approx(wall_len * s["counter_tile_band_m"], abs=0.01)
    assert kq["wall_tile_m2"] + kq["wall_paint_m2"] <= kq["perimeter_m"] * 3.0 + 0.01


def test_label_area_never_negative():
    p, page, _ = _project_with_plan()
    client.post(f"/api/pages/{page['id']}/detect", json={})
    k = _kitchen(page["id"])
    kq = client.patch(f"/api/rooms/{k['id']}", json={"area_source": "label", "deduction_m2": 100}).json()["qty"]
    assert kq["source"] == "label" and kq["area_m2"] == 0
