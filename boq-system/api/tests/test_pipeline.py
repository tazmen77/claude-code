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


def _project_with_plan(**kw):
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
