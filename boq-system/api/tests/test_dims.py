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
