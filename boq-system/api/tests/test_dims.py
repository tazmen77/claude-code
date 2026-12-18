"""Room rectangles confirmed by printed dimension figures (app/dims.py)."""
import numpy as np

from app import dims

PPU = 1.0      # one pixel per page unit
MM = 10.0      # 10 mm per page unit: a 2000 mm room is 200 px


def _room(opening: bool = True, inner_line: bool = False) -> np.ndarray:
    """A 2000 x 1800 mm room (interior x 100..299, y 100..279) with 100 mm walls, a 1000 mm opening in the
    bottom wall, a coloured-dimension-free interior, and optionally a thin line across it."""
    m = np.zeros((500, 600), dtype=bool)
    m[90:100, 90:310] = True          # top wall
    m[280:290, 90:310] = True         # bottom wall
    m[90:290, 90:100] = True          # left wall
    m[90:290, 300:310] = True         # right wall
    if opening:
        m[280:290, 160:260] = False   # 1000 mm opening, stubs of 600 and 400 either side
    if inner_line:
        m[185:195, 100:300] = True    # a 100 mm partition across the room
    return m


FIGS = [(2000, 200.0, 70.0, True), (1800, 75.0, 190.0, False), (600, 130.0, 300.0, True)]


def test_rect_sized_by_printed_figures_through_an_opening():
    rects = dims.candidate_rects(_room(), PPU, MM, (200.0, 150.0), FIGS)
    assert rects, "the room should be confirmed by its printed width and depth"
    r = rects[0]
    w, d = (r[2][0] - r[0][0]) * MM, (r[2][1] - r[0][1]) * MM
    assert abs(w - 2000) < 1e-6 and abs(d - 1800) < 1e-6
    m = _room()
    assert dims.free_fraction(m, PPU, r) > 0.99
    assert dims.wall_cover(m, PPU, MM, r) >= 0.4


def test_no_rect_without_matching_figures():
    assert dims.candidate_rects(_room(), PPU, MM, (200.0, 150.0), [(2000, 200.0, 70.0, True)]) == []
    # a figure in the wrong reading direction does not count
    wrong = [(2000, 200.0, 70.0, True), (1800, 75.0, 190.0, True)]
    assert dims.candidate_rects(_room(), PPU, MM, (200.0, 150.0), wrong) == []
    # nor one printed beyond the room's extent
    far = [(2000, 200.0, 70.0, True), (1800, 75.0, 450.0, False)]
    assert dims.candidate_rects(_room(), PPU, MM, (200.0, 150.0), far) == []


def test_open_side_has_low_wall_cover():
    m = _room()
    m[90:290, 300:310] = False        # no right wall at all: the rectangle's right side runs over open floor
    r = [[100.0, 100.0], [300.0, 100.0], [300.0, 280.0], [100.0, 280.0]]
    assert dims.wall_cover(m, PPU, MM, r) < 0.4


def test_partition_inside_rect_lowers_free_fraction():
    r = [[100.0, 100.0], [300.0, 100.0], [300.0, 280.0], [100.0, 280.0]]
    assert dims.free_fraction(_room(inner_line=True), PPU, r) < 0.975


def test_grow_to_walls_over_a_counter_but_not_through_a_door():
    from app import regions
    walls = np.zeros((400, 500), dtype=bool)
    walls[90:100, 90:410] = True      # top wall
    walls[300:310, 90:410] = True     # bottom wall
    walls[90:310, 90:100] = True      # left wall
    walls[90:310, 400:410] = True     # right wall
    walls[150:240, 400:410] = False   # a 900 mm doorway in the right wall onto open ground
    # traced outline stopped 50 px short of the top wall at a counter line, and at the right wall
    reg = regions.Region([[100, 150], [400, 150], [400, 300], [100, 300]], 300 * 150, 900, (100, 150, 400, 300), 0, False)
    g = regions.grow_to_walls(reg, walls, 1.0, 70)
    assert g is not None
    assert abs(g.area_units - 300 * 200) < 300 * 200 * 0.02          # pushed up to the top wall
    assert max(x for x, _ in g.polygon) <= 401                          # not out through the doorway
    # already at the walls: nothing to add
    full = regions.Region([[100, 100], [400, 100], [400, 300], [100, 300]], 300 * 200, 1000, (100, 100, 400, 300), 0, False)
    assert regions.grow_to_walls(full, walls, 1.0, 70) is None


def _open_plan(kitchen_floor: str):
    from app.db import Page, Room
    tags = [{"code": c, "pos": p} for c, p in (
        (kitchen_floor, [20, 50]), ("W-3", [28, 50]), ("C-1", [20, 56]),
        ("F-2", [180, 50]), ("W-1", [188, 50]), ("C-1", [180, 56]))]
    page = Page(analysis={"labels": [{"name": "OPEN KITCHEN", "pos": [24, 40]}, {"name": "LIVING", "pos": [184, 40]}],
                        "finish_tags": tags})
    room = Room(name="OPEN KITCHEN / LIVING", polygon=[[0, 0], [200, 0], [200, 100], [0, 100]], label_pos=[24, 40])
    return page, room


def test_continuous_floor_with_two_wall_finishes_is_flagged_not_divided():
    from app import detect
    page, room = _open_plan("F-2")
    detect.propose_split(page, room, page.analysis["finish_tags"])
    assert room.split is None                     # one F-2 floor: measured once, no estimated divider
    t = detect.wall_transition(page, room)
    assert [x["name"] for x in t] == ["OPEN KITCHEN", "LIVING"]
    assert t[0]["finishes"]["wall"] == "W-3" and t[1]["finishes"]["wall"] == "W-1"
    # different floor codes: a real floor boundary, not a wall transition
    page, room = _open_plan("F-3")
    assert detect.wall_transition(page, room) is None
