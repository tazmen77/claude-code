# BOQ System — Plan (Highlight Contracting)

## Goal
Upload construction drawings → measure areas (wet/dry), read legends, count/measure MEP items → POMI BOQ (Excel + PDF).

## Decisions
- Single user, web app, desktop + tablet. Bilingual EN/AR with full RTL. Dark mode built but off.
- Design: loaded UI/UX skills. Brand: gold `#E8B530`, royal blue `#1F4FA6` (from `assets/logo.jpg`; refine with exact codes).
- BOQ standard: POMI (GCC). Currency setting (default AED). Rates + wastage % editable, blank by default.
- Areas: finishes = net (deduct columns/shafts); structure = gross.
- Wet rooms: bath, toilet, WC, wash, laundry, kitchen (kitchen floor/wall optional; finish tile/paint/other).
- Also: wall tiling area (height setting), skirting length, ceiling area.
- Missing data (scale, room names, floor heights) → ask user before final estimate.
- Inputs: mostly vector PDF + scanned PDF/images. Claude vision in Phase 1 (API key via secure form, never chat).

## Sample findings (4 PDFs)
| File | Pages | Content | Reading |
|---|---|---|---|
| 2709 Architectural & utilities | 18 | text + vectors, dims mm | direct |
| 2709 Structural | 13 | text + vectors, mm, "do not scale" | direct (gross qty later) |
| VF240044 villa | 55 | text + vectors; room labels carry size e.g. `BATH 1800x2000` | direct, best area source |
| STAMPED | 10 | no text layer (outlined) | Claude vision / OCR |

## Tuning against the samples (Phase 1)
| Set | What the pipeline does now |
|---|---|
| VF240044 | Labels are **rotated 90°** with the size on the next line (`BATH` / `1800x2000`, `GUEST ROOM (4000X 4000)`); read via PyMuPDF line direction. No `1:N` text on plans → scale inferred from label sizes vs measured outlines, snapped to 1:100, shared across the set. Furniture drawn in rooms (labels sit on tables) → containment tree walks out of furniture to the room. Thermal / net-area copies and MEP/structure sheets auto-excluded. 35 label-checked rooms: 32 within 5%, all within 10%; where an outline can't be confirmed (>10% off) the label size is used and flagged. |
| 2709 Architectural | No sizes on labels; two-line names (`MASTER` / `BEDROOM`), finish tags under each name (`F-2 W-1 C-1 SK-1`). Scale `1:100` from text, confirmed against grid dimensions. Room-name text style is learned so unlisted names (`GAMING AREA`, `COFFEE CORNER`, `DRY`) are still found. Open-plan spaces with two labels merge into one room. Dimension strings are to grid / centrelines, not internal faces — measured internal areas are smaller, as expected. |
| 2709 Structural | Classified structural; excluded from finishes (gross quantities later). |
| STAMPED | Same building as 2709, outlined text, A3. Needs Claude vision for labels (API key in Settings). Tap-to-measure works but over-measures on A3 double-line walls (cavities ~3 pt); prefer the vector set when both exist. |

Finish codes (done): 2709's schedule (23 codes: F, W, C, SK, EFF, EW, R) is read from sheet 1 and every room with a tag box gets its codes (43 rooms); the BOQ prices per code. VF240044 has no finish schedule (its `W-n` are windows) and stays on the generic wet/dry items.

Next: validate VF areas against its "Net Area Plan" sheets; external finishes (EFF / EW) and roof (R) quantities.

## Phases
1. Areas: upload, viewer, scale calibration, rooms, wet/dry, walls/skirting/ceilings, review overlay, POMI export (xlsx + pdf).
2. Electrical: legend reading, point counts, cable/conduit length estimates.
3. Plumbing: sanitary, drainage, rainwater, AC drain line — lengths by diameter, fittings, manholes, gully traps, risers.
4. DWG/IFC, revision compare, rates library.

## Stack
Next.js + TypeScript + Tailwind/shadcn (RTL), Python FastAPI service (PyMuPDF, OpenCV/OCR, Claude vision), PostgreSQL, file storage.

## Status
Phase 1 built (`api/` FastAPI, `web/` Next.js) and tuned on the four samples above.
