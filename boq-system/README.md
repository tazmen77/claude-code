# BOQ Studio — Highlight Contracting

Upload construction drawings, measure rooms (wet/dry), and export a POMI bill of quantities in
English or Arabic (Excel + PDF). Phase 1 of [PLAN.md](PLAN.md): internal finishes.

## What Phase 1 does

| Step | How |
|---|---|
| Upload | Vector PDF, scanned PDF, PNG/JPG/TIFF. Every page is rendered and its text read with coordinates. Sheets are tagged plan / structural / legend; non-plan sheets start outside the BOQ. |
| Scale | Read from sheet text (`1:100`), **inferred from room label sizes** (`BATH 1800x2000`) when the sheet has no scale text, snapped to a standard 1:N and shared with the other sheets of the set; or set by tapping two points of a known dimension, or typing `1:N`. Auto scales must be confirmed. |
| Sheets | Each sheet is classified from its title (floor plan, plan copy such as thermal / net-area, MEP, structural, elevation/detail, legend). Only floor plans with room labels start in the BOQ, and repeated copies of the same level are switched off so nothing is counted twice. |
| Rooms | Room-name labels are read in their own direction (rotated 90° labels are common), stacked lines are joined (`MASTER` / `BEDROOM` / `4000x3600`), and the label text style is learned so unlisted names are found too. Each label seeds a room measurement on the wall raster: the enclosure under the label is found in a containment tree, stepping out of furniture (tables, showers) to the room; door gaps are bridged by stepped dilation; solid islands (columns, shafts) are deducted. With a size on the label the matching candidate wins, and if the outline is >10% off the label size is used and flagged. Two labels in one open-plan space merge. Tap-to-measure and draw-outline tools for anything missed; vertices are draggable. "Detect all sheets" runs the whole set. |
| Finishes | The **schedule of finishes** is read from the drawings (`F - 2  APPROVED INTERIOR PORCELAIN FLOOR TILES…`, grouped by its floor / wall / ceiling / skirting / external / roof headings) and kept as an editable project list. The **tag boxes** next to each room name (`F-2 W-1` / `C-1 SK-1`) are attached to the room; a `W-3` with no floor or ceiling code beside it (window tags on some sets) is ignored, and door/window schedules are not mistaken for finishes. Codes can be changed per room. The BOQ then has one line per finish code with the schedule's own description; wall codes are read as tiling, paint, or "tiles above counter + paint" (tiled band height is a setting). Rooms without codes keep the generic wet/dry items and are flagged. |
| Kitchen counters | On vector PDFs the worktop run is measured from the drawing: thin lines running parallel to a wall at worktop depth (450–780 mm) inside the kitchen, merged across sinks and hobs and carried into the wall at L / U corners. Walls are found as solid or hollow (double-line) blobs, dimension text and saturated-colour annotation are ignored, dashed grid / section lines are rejected, and in open-plan rooms ("KITCHEN & DINING / LIVING HALL") only runs nearer the kitchen label count. The runs are drawn on the plan for the selected room; a length typed in by hand always wins. Scanned sheets are not measured. |
| Shared floors (RC5) | An open-plan outline holding two room names (e.g. "OPEN KITCHEN & DINING / LIVING HALL") is measured once. When the two names carry different finish tags, an estimated straight divider is proposed halfway between the labels and flagged until confirmed. A divider is x1,y1,x2,y2 in percent of the room's bounding box; it must separate the two names. The first share is the total times the clipped (shoelace) area ratio rounded to 0.001 m², the second is the residual, so shares never exceed or double the whole. Each share gets its own finish codes; the divider adds no wall length. |
| Evidence review (RC5) | Evidence tab: readable, unencrypted PDFs up to 20 MB with a 1-based page, reference (document, revision, location), reviewer and declaration; SHA-256 recorded, history kept, current = latest per subject (not acceptance). Main reinforcement check: count × π × (d/2000)² × 7850 × height. Service routes: one straight leg per line, net = Σ√(h² + v²), compared with the saved provisional plan; changing the plan invalidates the comparison; mechanical is opt-in. None of these add BOQ lines. |
| Independent check (RC5) | Blank CSV (codes, descriptions, units, no quantities) for an independent takeoff; uploaded CSV is compared with the BOQ: counts exactly, other quantities within 2 %, zeros exactly, missing and extra lines are differences. After a complete match a QS sign-off PDF with the same reviewer completes the record; it goes stale when quantities change. Optional strict validation blocks Excel/PDF exports until signed off. The app checks files and arithmetic, not credentials or signatures. |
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

Browser tests: `cd web && npm run test:e2e` (Playwright). They start their own API on port 8010 with a
fresh data folder (`web/e2e/.data`) and a production build of the web app (built into `web/.next-e2e`, so
a local `next dev` is untouched) on port 3010, generate the sample plan with the API's
test fixture, and cover counter measuring, the plan overlay, overrides and batch uploads. Needs Python with
the API's requirements and a Chromium for Playwright 1.63 (`npx playwright install chromium` if missing).
Room outlines are also measured on a walls-only mask and a mask without thin coloured strokes (dimension
lines), each trusted only when it stays closed. Where a room's outline is cut short by dimension lines or
leaks through an opening without a door leaf, its wall faces are found by casting rays from the label, and
when the sheet prints figures matching both the width and the depth, the room is taken as that rectangle at
the printed sizes (`app/dims.py`). The rectangle is used only if it is empty of walls, holds no other label and
its sides run along walls. A traced outline is only shrunk to sides that are real walls, so glass screens and
low partitions inside a bathroom don't split it. Open-plan rooms (kitchen, dining, living, majlis...) may share
one traced space; it is then pushed out over kitchen counters and bulkhead lines to the walls behind them (up
to 700 mm, only in pieces closed off by walls, so it never runs out through a door or window). Two labels
in one space with the same floor code are one continuous floor, measured once (RC5 §2: a wall finish change
does not define a floor boundary); when their wall finishes differ, a review warning names both codes and
says which one the walls are priced at until the change is marked with a divider or the room is reviewed.
Only different floor codes get an estimated halfway divider. Against the RC5 reference register for project
2709, 26 of 45 rooms are within 2 %, 31 within 5 % and 36 within 10 % (none were within 2 % originally);
kitchen + living (one F-2 floor) are within 1.2 % and guest dining + majlis within 0.01 %. VF240044 is unchanged (22 of 24 outlined rooms within 2 % of their printed sizes).
L-shaped rooms and rooms with no printed size chain are still traced outlines: check them against the
printed dimensions.

CI runs both suites on pull requests that touch `boq-system/` (`.github/workflows/boq-tests.yml`).

## Layout

```
api/app/ingest.py      render pages, words, scale text, room labels (BATH 1800x2000)
api/app/regions.py     wall mask + flood fill with door bridging / hatch removal
api/app/detect.py      labels → regions → scale inference → rooms
api/app/vision.py      Claude vision label reader for scanned sheets (tiles large sheets)
api/app/finishes.py    schedule of finishes parser, plan tag reading, per-room code assignment
api/app/rules.py       default settings + editable wet/dry keyword rules
api/app/quantities.py  room quantities, POMI items, readiness checks
api/app/exports.py     Excel + PDF (Arabic shaping, RTL)
web/                   Next.js 15 + Tailwind 4 UI
```
Fonts: IBM Plex Sans Arabic (SIL OFL, `api/app/fonts/OFL.txt`).
