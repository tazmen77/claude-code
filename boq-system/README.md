# BOQ Studio — Highlight Contracting

Upload construction drawings, measure rooms (wet/dry), and export a POMI bill of quantities in
English or Arabic (Excel + PDF). Phase 1 of [PLAN.md](PLAN.md): internal finishes.

## What Phase 1 does

| Step | How |
|---|---|
| Upload | Vector PDF, scanned PDF, PNG/JPG/TIFF. Every page is rendered and its text read with coordinates. Sheets are tagged plan / structural / legend; non-plan sheets start outside the BOQ. |
| Scale | Read from sheet text (`1:100`), **cross-checked against room label sizes** (`BATH 1800x2000`), or set by tapping two points of a known dimension, or typing `1:N`. Auto scales must be confirmed. |
| Rooms | Room-name labels (EN + AR dictionary, editable) seed a flood fill of the wall raster. Text is masked, door gaps are bridged by stepped dilation, tile hatches are filtered; when the label carries a size the candidate closest to it wins. Fallback: rectangle from the label size. Tap-to-measure and draw-outline tools for anything missed; vertices are draggable. |
| Scanned sheets | Claude vision (`claude-opus-5-5`) reads room labels and their positions, then the same flood fill measures them. Needs an Anthropic API key (Settings ▸ key icon, stored server-side, write-only) or `ANTHROPIC_API_KEY`. |
| Wet/dry | Keyword rules per category (wet, kitchen, external, dry), editable in the Rules tab; a type set by hand is pinned. Kitchen floor as wet and kitchen wall finish (tile/paint/other) are options. |
| Quantities | Net floor area (columns/shafts inside a room are excluded automatically; manual deduction field), perimeter, wall tiles (wet, to tile height), paint (dry + above tiles), skirting (perimeter − doors), ceilings (MR board for wet/kitchen), waterproofing (floor + upturn). Voids ≤ 0.5 m² not deducted. |
| Review | Colour overlay (wet blue, kitchen teal, dry gold, external grey), confidence dots, “to review” filter, per-room overrides (height, doors, area, deduction, label-size vs outline). |
| Readiness | Missing scale, ceiling height, unnamed/unmeasured rooms are errors; unconfirmed scale and unreviewed rooms are warnings. Exports are stamped **DRAFT** until errors are cleared. |
| Export | Excel: BOQ with live formulas (qty × (1+waste) × rate), Summary, Room Schedule, Assumptions; RTL sheets for Arabic. PDF: branded, A4 landscape, shaped Arabic. Rates and wastage are blank until you enter them. |

UI: English/Arabic with full RTL, desktop and tablet (sheets and inspector become drawers, touch pan/pinch).
Dark mode tokens are built in but off.

## Run

```bash
pip install -r api/requirements.txt
(cd web && npm install)
./dev.sh             # API :8000, web :3000 (proxies /api)
```

Storage: `DATABASE_URL=postgresql://user:pass@host/db` for PostgreSQL; without it a SQLite file is
used under `api/data/` (also where uploads and page renders live; override with `BOQ_DATA_DIR`).

Tests: `cd api && python3 -m pytest -q` (synthetic 1:100 plan: labels, scale cross-check, door gaps,
hatched bath, BOQ maths, xlsx/pdf in both languages).

## Layout

```
api/app/ingest.py      render pages, words, scale text, room labels (BATH 1800x2000)
api/app/regions.py     wall mask + flood fill with door bridging / hatch removal
api/app/detect.py      labels → regions → scale inference → rooms
api/app/vision.py      Claude vision label reader for scanned sheets (tiles large sheets)
api/app/rules.py       default settings + editable wet/dry keyword rules
api/app/quantities.py  room quantities, POMI items, readiness checks
api/app/exports.py     Excel + PDF (Arabic shaping, RTL)
web/                   Next.js 15 + Tailwind 4 UI
```
Fonts: IBM Plex Sans Arabic (SIL OFL, `api/app/fonts/OFL.txt`).
