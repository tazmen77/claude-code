"""Synthetic vector floor plan (1:100 on A3) used by the tests."""
from pathlib import Path

import pymupdf

PT_PER_MM_AT_100 = 72 / 25.4 / 100  # page points per real mm at 1:100


def mm(v: float) -> float:
    return v * PT_PER_MM_AT_100


def make_plan(path: Path, with_scale_text: bool = True, door_gap: bool = True, finishes: bool = False,
              counters: bool = False) -> dict:
    """A 3-room plan: BEDROOM 4000x3600, BATH 1800x2000, KITCHEN 3000x3600 + corridor.

    Walls are 200 mm thick double lines with poché fill, the bath has a floor-tile hatch, and doors
    are gaps with a leaf + swing arc (the realistic case for flood fill).
    """
    doc = pymupdf.open()
    page = doc.new_page(width=1190, height=842)  # A3 landscape
    ox, oy = 150, 150
    T = mm(200)

    def wall(x0, y0, x1, y1):
        r = pymupdf.Rect(ox + mm(x0), oy + mm(y0), ox + mm(x1), oy + mm(y1))
        page.draw_rect(r, color=(0, 0, 0), fill=(0.6, 0.6, 0.6), width=0.5)

    # outer box 9200 x 6000 (internal), walls 200
    W, H = 9400, 6400
    wall(0, 0, W, 200)
    wall(0, H - 200, W, H)
    wall(0, 0, 200, H)
    wall(W - 200, 0, W, H)
    # bedroom: x 200..4200, y 200..3800  -> 4000 x 3600
    wall(4200, 200, 4400, 3800)
    wall(200, 3800, 1200, 4000)          # door gap 1200..2100 into corridor
    wall(2100, 3800, 4400, 4000)
    # bath: x 4400..6200, y 200..2200 -> 1800 x 2000
    wall(6200, 200, 6400, 3800)
    wall(4400, 2200, 4600, 2400)          # door gap 4600..5400 to small lobby
    wall(5400, 2200, 6200, 2400)
    # kitchen: x 6400..9200, y 200..3800 -> 2800 x 3600
    wall(6400, 3800, 7000, 4000)          # gap 7000..7900
    wall(7900, 3800, W, 4000)
    # lobby below bath x 4400..6200, y 2400..3800 opens to corridor
    wall(4400, 3800, 4800, 4000)
    wall(5700, 3800, 6400, 4000)

    def door(x0, y0, width_mm, horizontal=True):
        # leaf + 90 degree swing arc closing the opening (typical CAD door symbol)
        hx, hy = ox + mm(x0), oy + mm(y0)
        L = mm(width_mm)
        if horizontal:
            page.draw_line((hx, hy), (hx, hy - L), color=(0, 0, 0), width=0.6)
            sh = page.new_shape()
            sh.draw_sector((hx, hy), (hx + L, hy), -90, fullSector=False)
            sh.finish(color=(0, 0, 0), width=0.4)
            sh.commit()

    if not door_gap:
        door(1200, 3800, 900)
        door(4600, 2200, 800)
        door(7000, 3800, 900)

    # hatch inside bath (tile grid 300 mm) – thin lines
    for k in range(1, 6):
        x = 4400 + k * 300
        page.draw_line((ox + mm(x), oy + mm(200)), (ox + mm(x), oy + mm(2200)), color=(0.55, 0.55, 0.55), width=0.15)
    for k in range(1, 7):
        y = 200 + k * 300
        page.draw_line((ox + mm(4400), oy + mm(y)), (ox + mm(6200), oy + mm(y)), color=(0.55, 0.55, 0.55), width=0.15)

    if counters:
        # L-shaped kitchen worktop, 600 deep, along the top wall and the right wall (thin grey front line
        # with an end return), a sink on it. Wall behind it: 2800 (top) + 2400 (right) = 5.2 m
        def ln(x0, y0, x1, y1):
            page.draw_line((ox + mm(x0), oy + mm(y0)), (ox + mm(x1), oy + mm(y1)), color=(0.4, 0.4, 0.4), width=0.3)
        ln(6400, 800, 8600, 800)
        ln(8600, 800, 8600, 2600)
        ln(8600, 2600, 9200, 2600)
        page.draw_rect(pymupdf.Rect(ox + mm(7000), oy + mm(300), ox + mm(7800), oy + mm(700)),
                       color=(0.4, 0.4, 0.4), width=0.3)
        # a wardrobe 600 deep in the bedroom: not a kitchen, never measured
        ln(200, 2400, 2400, 2400)

    def label(x, y, *lines):
        for i, t in enumerate(lines):
            page.insert_text((ox + mm(x), oy + mm(y) + i * 9), t, fontsize=7)

    label(1500, 1900, "BEDROOM", "4000x3600")
    label(4900, 1100, "BATH", "1800x2000")
    label(7200, 1900, "KITCHEN 2800x3600")
    label(3000, 5000, "CORRIDOR")
    page.insert_text((900, 790), "GROUND FLOOR PLAN", fontsize=12)
    if with_scale_text:
        page.insert_text((900, 805), "SCALE 1:100 @ A3", fontsize=8)
    if finishes:
        # tag boxes under the room names (two rows: floor+wall / ceiling+skirting)
        def tag(x, y, row1, row2):
            page.insert_text((ox + mm(x), oy + mm(y)), row1, fontsize=5)
            page.insert_text((ox + mm(x), oy + mm(y) + 6), row2, fontsize=5)
        tag(1500, 2600, "F-2 W-1", "C-1 SK-1")      # bedroom
        tag(4700, 1800, "F-3 W-2", "C-2 --")        # bath
        tag(7200, 2500, "F-2 W-3", "C-1 SK-2")      # kitchen
        # a window tag in the corridor: must not be read as a wall finish
        page.insert_text((ox + mm(3000), oy + mm(5600)), "W-3", fontsize=6)
        sched = doc.new_page(width=1190, height=842)
        y = 80
        sched.insert_text((80, 50), "SCHEDULE OF FINISHES", fontsize=10)
        for head, rows in (("INTERNAL FLOOR FINISH", [("F - 2", "APPROVED PORCELAIN FLOOR TILES 600X600MM"),
                                                       ("F - 3", "APPROVED NON SLIP CERAMIC TILES")]),
                           ("INTERNAL WALL FINISH", [("W - 1", "15mm CEMENT RENDER AND TWO COATS EMULSION PAINT"),
                                                      ("W - 2", "APPROVED GLAZED CERAMIC WALL TILES ON RENDER BASE"),
                                                      ("W - 3", "PAINT FINISH. ABOVE COUNTER TO BE IN GLAZED CERAMIC TILES")]),
                           ("CEILING FINISHES", [("C - 1", "12mm GYPSUM BOARD WITH PAINT FINISH"),
                                                  ("C - 2", "12mm MOISTURE RESISTANT GYPSUM BOARD")]),
                           ("SKIRTING FINISHES", [("SK - 1", "100mm HT TIMBER SKIRTING"),
                                                   ("SK - 2", "100mm HT CUT TILES SAME AS FLOOR")])):
            sched.insert_text((80, y), head, fontsize=7)
            y += 10
            for c, d in rows:
                sched.insert_text((84, y), c, fontsize=6.6)
                sched.insert_text((110, y), d, fontsize=6.6)
                y += 9
            y += 4
    doc.save(path)
    return {"bedroom": (4.0 * 3.6), "bath": 1.8 * 2.0, "kitchen": 2.8 * 3.6}


def make_rotated_furnished_plan(path: Path) -> dict:
    """GCC-style sheet: labels written vertically (rotated 90°) with the size on the next line, a two-line
    name ('MASTER' / 'BEDROOM'), and a dining table drawn under the DINING label (the fill must step out
    of the table to the room). Rooms are fully enclosed, no scale text: the scale comes from the labels."""
    doc = pymupdf.open()
    page = doc.new_page(width=1190, height=842)
    ox, oy = 150, 150

    def wall(x0, y0, x1, y1):
        page.draw_rect(pymupdf.Rect(ox + mm(x0), oy + mm(y0), ox + mm(x1), oy + mm(y1)),
                       color=(0, 0, 0), fill=(0.6, 0.6, 0.6), width=0.5)

    W, H = 12400, 5200
    wall(0, 0, W, 200)
    wall(0, H - 200, W, H)
    wall(0, 0, 200, H)
    wall(W - 200, 0, W, H)
    wall(5200, 0, 5400, H)    # DINING 5000 x 4800 | MASTER BEDROOM
    wall(9400, 0, 9600, H)    # MASTER BEDROOM 4000 x 4800 | BATH 2600 x 4800
    # dining table + chairs (furniture outlines) under the label
    tx0, ty0 = 1600, 1700
    page.draw_rect(pymupdf.Rect(ox + mm(tx0), oy + mm(ty0), ox + mm(tx0 + 2200), oy + mm(ty0 + 1400)),
                   color=(0, 0, 0), width=0.4)
    for k in range(3):
        cx = tx0 + 300 + k * 700
        page.draw_rect(pymupdf.Rect(ox + mm(cx), oy + mm(ty0 - 450), ox + mm(cx + 400), oy + mm(ty0 - 50)),
                       color=(0, 0, 0), width=0.3)

    def vlabel(x, y, *lines):
        # rotate=90: text reads bottom-to-top, successive lines stack to the right
        for i, t in enumerate(lines):
            page.insert_text((ox + mm(x) + i * 9, oy + mm(y)), t, fontsize=7, rotate=90)

    vlabel(2600, 2900, "DINING", "5000x4800")
    vlabel(7200, 3300, "MASTER", "BEDROOM", "4000x4800")
    vlabel(10800, 3000, "BATH", "2600x4800")
    page.insert_text((900, 790), "GROUND FLOOR PLAN", fontsize=12)
    doc.save(path)
    return {"DINING": 5.0 * 4.8, "MASTER BEDROOM": 4.0 * 4.8, "BATH": 2.6 * 4.8}
