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

## Phases
1. Areas: upload, viewer, scale calibration, rooms, wet/dry, walls/skirting/ceilings, review overlay, POMI export (xlsx + pdf).
2. Electrical: legend reading, point counts, cable/conduit length estimates.
3. Plumbing: sanitary, drainage, rainwater, AC drain line — lengths by diameter, fittings, manholes, gully traps, risers.
4. DWG/IFC, revision compare, rates library.

## Stack
Next.js + TypeScript + Tailwind/shadcn (RTL), Python FastAPI service (PyMuPDF, OpenCV/OCR, Claude vision), PostgreSQL, file storage.

## Next session
Inspect plan + legend pages in samples, tune room detection, scaffold `boq-system/` app, build Phase 1.
