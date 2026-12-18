"""POMI BOQ exports: Excel (live formulas, RTL for Arabic) and PDF (shaped Arabic, branded)."""
from __future__ import annotations

import io
from datetime import date
from pathlib import Path

from openpyxl import Workbook
from openpyxl.drawing.image import Image as XLImage
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .i18n import T

ASSETS = Path(__file__).resolve().parents[2] / "assets"
LOGO = ASSETS / "logo.jpg"
FONT_DIR = Path(__file__).resolve().parent / "fonts"
BRAND_BLUE = "1D48A4"
BRAND_GOLD = "DAB842"
INK = "1B2333"
COMPANY = {"en": "Highlight Contracting", "ar": "هايلايت للمقاولات"}


def _cat(tr: dict, c: str) -> str:
    return tr.get(c, c)


def _codes(room: dict) -> str:
    f = room.get("finishes") or {}
    return " ".join(f[k] for k in ("floor", "wall", "ceiling", "skirting") if f.get(k))


# ----------------------------------------------------------------------------- Excel
def build_xlsx(project, boq: dict, evidence_rows: list | None = None) -> bytes:
    lang = boq["lang"]
    tr = T[lang]
    rtl = lang == "ar"
    wb = Workbook()
    thin = Side(style="thin", color="C9CFDA")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    head_fill = PatternFill("solid", fgColor=BRAND_BLUE)
    sec_fill = PatternFill("solid", fgColor="EEF2FA")
    gold_fill = PatternFill("solid", fgColor="FBF3DC")
    hfont = Font(bold=True, color="FFFFFF")
    align_main = Alignment(horizontal="right" if rtl else "left", vertical="top", wrap_text=True)
    num = '#,##0.00'

    def header_block(ws, title: str, ncols: int) -> int:
        ws.sheet_view.rightToLeft = rtl
        ws.sheet_view.showGridLines = False
        if LOGO.exists():
            img = XLImage(str(LOGO))
            img.width, img.height = 56, 56
            ws.add_image(img, "A1")
        ws.row_dimensions[1].height = 22
        ws.row_dimensions[2].height = 22
        c = ws.cell(row=1, column=2, value=COMPANY[lang])
        c.font = Font(bold=True, size=14, color=BRAND_BLUE)
        c = ws.cell(row=2, column=2, value=title)
        c.font = Font(bold=True, size=12, color=INK)
        meta = [(tr["project"], project.name), (tr["client"], project.client), (tr["location"], project.location),
                (tr["date"], date.today().isoformat()), (tr["currency"], project.currency)]
        r = 4
        for k, v in meta:
            if not v:
                continue
            ws.cell(row=r, column=2, value=k).font = Font(bold=True, color="5B6475")
            ws.cell(row=r, column=3, value=v)
            r += 1
        status = ws.cell(row=r, column=2, value=tr["final"] if boq["ready"] else tr["draft"])
        status.font = Font(bold=True, color="1E7B4A" if boq["ready"] else "B42318")
        ws.cell(row=r + 1, column=2, value=tr["standard"]).font = Font(italic=True, color="5B6475", size=9)
        return r + 3

    # --- BOQ sheet
    ws = wb.active
    ws.title = "BOQ" if not rtl else "جدول الكميات"
    r0 = header_block(ws, f'{tr["boq_title"]} — {tr["bill_finishes"]}', 8)
    cols = [tr["item"], tr["description"], tr["unit"], tr["qty"], tr["wastage"], tr["qty_total"],
            f'{tr["rate"]} ({boq["currency"]})', f'{tr["amount"]} ({boq["currency"]})']
    widths = [9, 62, 8, 12, 11, 14, 14, 16]
    for i, (h, w) in enumerate(zip(cols, widths), start=1):
        c = ws.cell(row=r0, column=i, value=h)
        c.font, c.fill, c.border = hfont, head_fill, border
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.row_dimensions[r0].height = 32
    ws.freeze_panes = ws.cell(row=r0 + 1, column=1)
    r = r0 + 1
    amount_cells = []
    cur_section = None
    for it in boq["items"]:
        if it["section"] != cur_section:
            cur_section = it["section"]
            ws.cell(row=r, column=1, value=cur_section).font = Font(bold=True, color=BRAND_BLUE)
            c = ws.cell(row=r, column=2, value=it["section_name"])
            c.font = Font(bold=True, color=BRAND_BLUE)
            for ci in range(1, 9):
                ws.cell(row=r, column=ci).fill = sec_fill
                ws.cell(row=r, column=ci).border = border
            r += 1
        ws.cell(row=r, column=1, value=it["code"])
        ws.cell(row=r, column=2, value=it["description"]).alignment = align_main
        ws.cell(row=r, column=3, value=it["unit_label"]).alignment = Alignment(horizontal="center")
        ws.cell(row=r, column=4, value=it["qty"]).number_format = num
        ws.cell(row=r, column=5, value=it["wastage"] if it["wastage"] is not None else None).number_format = '0.0'
        ws.cell(row=r, column=6, value=f"=ROUND(D{r}*(1+N(E{r})/100),2)").number_format = num
        ws.cell(row=r, column=7, value=it["rate"]).number_format = num
        ws.cell(row=r, column=8, value=f'=IF(G{r}="","",ROUND(F{r}*G{r},2))').number_format = num
        for ci in (5, 7):  # inputs the estimator fills in
            ws.cell(row=r, column=ci).fill = gold_fill
        for ci in range(1, 9):
            ws.cell(row=r, column=ci).border = border
            if ci != 2:
                ws.cell(row=r, column=ci).alignment = Alignment(vertical="top",
                                                                horizontal="center" if ci in (1, 3) else None)
        amount_cells.append(f"H{r}")
        r += 1
    ws.cell(row=r, column=2, value=tr["bill_total"]).font = Font(bold=True)
    tot = ws.cell(row=r, column=8, value=f"=SUM({amount_cells[0]}:{amount_cells[-1]})" if amount_cells else 0)
    tot.font, tot.number_format = Font(bold=True), num
    for ci in range(1, 9):
        ws.cell(row=r, column=ci).border = Border(top=Side(style="medium", color=BRAND_BLUE))
    bill_total_ref = f"'{ws.title}'!H{r}"
    ws.print_options.horizontalCentered = True
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.print_title_rows = f"{r0}:{r0}"

    # --- Summary
    ss = wb.create_sheet(tr["summary"])
    r1 = header_block(ss, tr["summary"], 3)
    for i, (h, w) in enumerate(zip([tr["item"], tr["description"], f'{tr["amount"]} ({boq["currency"]})'],
                                   [10, 60, 20]), start=1):
        c = ss.cell(row=r1, column=i, value=h)
        c.font, c.fill, c.border = hfont, head_fill, border
        ss.column_dimensions[get_column_letter(i)].width = w
    ss.cell(row=r1 + 1, column=1, value="1").border = border
    ss.cell(row=r1 + 1, column=2, value=tr["bill_finishes"]).border = border
    c = ss.cell(row=r1 + 1, column=3, value=f"={bill_total_ref}")
    c.number_format, c.border = num, border
    c = ss.cell(row=r1 + 2, column=2, value=tr["total"])
    c.font = Font(bold=True)
    c = ss.cell(row=r1 + 2, column=3, value=f"=C{r1 + 1}")
    c.font, c.number_format = Font(bold=True), num

    # --- Room schedule
    rs = wb.create_sheet(tr["room_schedule"])
    r2 = header_block(rs, tr["room_schedule"], 12)
    rcols = [tr["room"], tr["level"], tr["category"], tr["finish_codes"], tr["area"], tr["perimeter"], tr["height"],
             tr["doors"], tr["wall_tile"], tr["wall_paint"], tr["skirting"], tr["ceiling"], tr["source"]]
    rw = [22, 22, 10, 20, 11, 12, 10, 8, 13, 11, 11, 11, 10]
    for i, (h, w) in enumerate(zip(rcols, rw), start=1):
        c = rs.cell(row=r2, column=i, value=h)
        c.font, c.fill, c.border = hfont, head_fill, border
        c.alignment = Alignment(horizontal="center", wrap_text=True)
        rs.column_dimensions[get_column_letter(i)].width = w
    rs.freeze_panes = rs.cell(row=r2 + 1, column=1)
    rr = r2 + 1
    for room in boq["rooms"]:
        vals = [room["name"], room["level"], _cat(tr, room["category"]), _codes(room), room["area_m2"], room["perimeter_m"],
                room["height_m"], room["doors"], room["wall_tile_m2"], room["wall_paint_m2"], room["skirting_m"],
                room["ceiling_m2"], room["area_source"]]
        for i, v in enumerate(vals, start=1):
            c = rs.cell(row=rr, column=i, value=v)
            c.border = border
            if isinstance(v, float):
                c.number_format = num
        if room["category"] == "wet":
            rs.cell(row=rr, column=3).fill = PatternFill("solid", fgColor="E3ECFA")
        rr += 1

    # --- Assumptions & open items
    asum = wb.create_sheet(tr["assumptions"])
    r3 = header_block(asum, tr["assumptions"], 2)
    asum.column_dimensions["A"].width = 4
    asum.column_dimensions["B"].width = 100
    for issue in boq["issues"]:
        c = asum.cell(row=r3, column=2, value=("⚠ " if issue["severity"] == "warning" else "✖ ") + issue["text"])
        c.font = Font(color="B42318" if issue["severity"] == "error" else "B54708")
        r3 += 1
    r3 += 1
    for a in boq["assumptions"]:
        asum.cell(row=r3, column=2, value="• " + a).alignment = align_main
        r3 += 1

    # --- Evidence register: metadata only, never the PDFs themselves
    if evidence_rows:
        ev = wb.create_sheet(tr["evidence"])
        if rtl:
            ev.sheet_view.rightToLeft = True
        cols = tr["evidence_cols"]
        for i, h in enumerate(cols, start=1):
            c = ev.cell(row=1, column=i, value=h)
            c.font = Font(bold=True)
            c.fill = PatternFill("solid", fgColor="E3ECFA")
        for rr, e in enumerate(evidence_rows, start=2):
            res = e.get("result") or {}
            summary = "; ".join(f"{k} {v}" for k, v in res.items() if not isinstance(v, (list, dict)))
            vals = [e["subject"], e["kind"], tr["yes"] if e["current"] else "", e["filename"], e["page"],
                    e["reference"], e["reviewer"], e["sha256"], summary, e["created_at"][:19].replace("T", " ")]
            for i, v in enumerate(vals, start=1):
                ev.cell(row=rr, column=i, value=v)
        for col, w in zip("ABCDEFGHIJ", (22, 12, 9, 28, 7, 40, 20, 66, 40, 20)):
            ev.column_dimensions[col].width = w

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ----------------------------------------------------------------------------- PDF
_fonts_ready = False


def _register_fonts():
    global _fonts_ready
    if _fonts_ready:
        return
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    pdfmetrics.registerFont(TTFont("Plex", str(FONT_DIR / "IBMPlexSansArabic-Regular.ttf")))
    pdfmetrics.registerFont(TTFont("Plex-SB", str(FONT_DIR / "IBMPlexSansArabic-SemiBold.ttf")))
    from reportlab.lib.fonts import addMapping
    addMapping("Plex", 0, 0, "Plex")
    addMapping("Plex", 1, 0, "Plex-SB")
    _fonts_ready = True


def _shape(text: str, rtl: bool) -> str:
    if not rtl or text is None:
        return "" if text is None else str(text)
    import arabic_reshaper
    from bidi.algorithm import get_display
    return get_display(arabic_reshaper.reshape(str(text)))


def _wrap_rtl(text: str, font: str, size: float, width: float) -> str:
    """Wrap logical-order Arabic text to width, then bidi-reorder each line (reportlab can't wrap RTL)."""
    from reportlab.pdfbase.pdfmetrics import stringWidth
    import arabic_reshaper
    from bidi.algorithm import get_display
    from xml.sax.saxutils import escape
    lines, cur = [], ""
    for w in str(text).split():
        cand = f"{cur} {w}".strip()
        if cur and stringWidth(arabic_reshaper.reshape(cand), font, size) > width:
            lines.append(cur)
            cur = w
        else:
            cur = cand
    if cur:
        lines.append(cur)
    return "<br/>".join(escape(get_display(arabic_reshaper.reshape(l))) for l in lines)


def _fmt(v, dec=2) -> str:
    if v is None or v == "":
        return ""
    return f"{v:,.{dec}f}"


def build_pdf(project, boq: dict) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_LEFT, TA_RIGHT
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import (Image, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table,
                                    TableStyle)

    _register_fonts()
    lang = boq["lang"]
    tr = T[lang]
    rtl = lang == "ar"
    S = lambda t: _shape(t, rtl)  # noqa: E731

    def P(text, style, width=None):
        """Paragraph that wraps correctly in both directions. width in points (cell width minus padding)."""
        from xml.sax.saxutils import escape
        if not rtl:
            return Paragraph(escape(str(text or "")), style)
        return Paragraph(_wrap_rtl(text or "", style.fontName, style.fontSize, (width or 400) - 14), style)
    blue = colors.HexColor("#" + BRAND_BLUE)
    gold = colors.HexColor("#" + BRAND_GOLD)
    ink = colors.HexColor("#" + INK)
    muted = colors.HexColor("#5B6475")
    align = TA_RIGHT if rtl else TA_LEFT
    st_body = ParagraphStyle("b", fontName="Plex", fontSize=8.5, leading=12, textColor=ink, alignment=align)
    st_small = ParagraphStyle("s", parent=st_body, fontSize=7.5, textColor=muted, leading=10)
    st_h = ParagraphStyle("h", parent=st_body, fontName="Plex-SB", fontSize=15, leading=19, textColor=blue)
    st_h2 = ParagraphStyle("h2", parent=st_body, fontName="Plex-SB", fontSize=11, leading=15)
    st_cell = ParagraphStyle("c", parent=st_body, fontSize=8, leading=10.5)
    st_head = ParagraphStyle("hd", parent=st_cell, fontName="Plex-SB", textColor=colors.white,
                             alignment=1)

    buf = io.BytesIO()
    page_size = landscape(A4)
    doc = SimpleDocTemplate(buf, pagesize=page_size, leftMargin=14 * mm, rightMargin=14 * mm, topMargin=14 * mm,
                            bottomMargin=16 * mm, title=f'{tr["boq_title"]} — {project.name}',
                            author=COMPANY["en"])
    draft = not boq["ready"]

    def on_page(c, d):
        c.saveState()
        w, h = page_size
        c.setStrokeColor(gold)
        c.setLineWidth(2)
        c.line(14 * mm, h - 9 * mm, w - 14 * mm, h - 9 * mm)
        c.setFont("Plex", 7.5)
        c.setFillColor(muted)
        foot = f'{COMPANY["en"]} · {project.name} · {date.today().isoformat()}'
        c.drawString(14 * mm, 8 * mm, foot)
        c.drawRightString(w - 14 * mm, 8 * mm, f"{d.page}")
        if draft:
            c.setFont("Plex-SB", 64)
            c.setFillColor(colors.Color(0.71, 0.14, 0.09, alpha=0.07))
            c.translate(w / 2, h / 2)
            c.rotate(28)
            c.drawCentredString(0, 0, "DRAFT")
        c.restoreState()

    story = []
    logo = Image(str(LOGO), width=16 * mm, height=16 * mm) if LOGO.exists() else Spacer(16 * mm, 16 * mm)
    title_block = [P(COMPANY[lang], st_h, 600), P(f'{tr["boq_title"]} — {tr["bill_finishes"]}', st_h2, 600),
                   P(tr["standard"], st_small, 600)]
    hdr = Table([[title_block, logo] if rtl else [logo, title_block]],
                colWidths=[None, 20 * mm] if rtl else [20 * mm, None])
    hdr.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
    story += [hdr, Spacer(1, 4 * mm)]
    meta = [(tr["project"], project.name), (tr["client"], project.client), (tr["location"], project.location),
            (tr["currency"], project.currency), (tr["date"], date.today().isoformat())]
    meta_rows = [[P(v, st_body, 90 * mm), P(k, st_small, 30 * mm)] if rtl else
                 [P(k, st_small), P(v, st_body)] for k, v in meta if v]
    mt = Table(meta_rows, colWidths=[90 * mm, 30 * mm] if rtl else [30 * mm, 90 * mm],
               hAlign="RIGHT" if rtl else "LEFT")
    mt.setStyle(TableStyle([("BOTTOMPADDING", (0, 0), (-1, -1), 1), ("TOPPADDING", (0, 0), (-1, -1), 1)]))
    story += [mt, Spacer(1, 2 * mm)]
    status_style = ParagraphStyle("st", parent=st_body, fontName="Plex-SB",
                                  textColor=colors.HexColor("#1E7B4A" if boq["ready"] else "#B42318"))
    story += [P(tr["final"] if boq["ready"] else tr["draft"], status_style, 250 * mm), Spacer(1, 4 * mm)]

    cur = boq["currency"]
    head = [tr["item"], tr["description"], tr["unit"], tr["qty"], tr["wastage"], tr["qty_total"],
            f'{tr["rate"]} ({cur})', f'{tr["amount"]} ({cur})']
    widths = [16 * mm, 108 * mm, 14 * mm, 22 * mm, 17 * mm, 24 * mm, 24 * mm, 30 * mm]
    rows = [[P(h, st_head, w) for h, w in zip(head, widths)]]
    styles = [("BACKGROUND", (0, 0), (-1, 0), blue), ("VALIGN", (0, 0), (-1, -1), "TOP"),
              ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#C9CFDA")),
              ("FONTNAME", (0, 0), (-1, -1), "Plex"), ("FONTSIZE", (0, 0), (-1, -1), 8),
              ("ALIGN", (2, 1), (-1, -1), "RIGHT")]
    cur_sec = None
    for it in boq["items"]:
        if it["section"] != cur_sec:
            cur_sec = it["section"]
            sec_p = P(it["section_name"], ParagraphStyle("sec", parent=st_cell, fontName="Plex-SB", textColor=blue), 200 * mm)
            # after RTL mirroring the spanned cell's content must sit in the span's first column
            rows.append([it["section"]] + ([""] * 6 + [sec_p] if rtl else [sec_p] + [""] * 6))
            i = len(rows) - 1
            styles += [("BACKGROUND", (0, i), (-1, i), colors.HexColor("#EEF2FA")), ("SPAN", (1, i), (-1, i))]
        rows.append([it["code"], P(it["description"], st_cell, widths[1]), S(it["unit_label"]), _fmt(it["qty"]),
                     _fmt(it["wastage"], 1), _fmt(it["qty_total"]), _fmt(it["rate"]), _fmt(it["amount"])])
    rows.append(["", P(tr["bill_total"], ParagraphStyle("t", parent=st_cell, fontName="Plex-SB"), widths[1]),
                 "", "", "", "", "", _fmt(boq["total"])])
    n = len(rows) - 1
    styles += [("FONTNAME", (0, n), (-1, n), "Plex-SB"), ("LINEABOVE", (0, n), (-1, n), 1.2, blue)]
    if rtl:
        rows = [list(reversed(r)) for r in rows]
        widths = list(reversed(widths))
        styles = [_mirror_style(s, len(head)) for s in styles]
    t = Table(rows, colWidths=widths, repeatRows=1)
    t.setStyle(TableStyle(styles))
    story += [t, Spacer(1, 6 * mm)]

    # Open items + assumptions
    block = [P(tr["assumptions"], st_h2, 250 * mm), Spacer(1, 2 * mm)]
    for issue in boq["issues"]:
        col = "#B42318" if issue["severity"] == "error" else "#B54708"
        block.append(P(("✖ " if issue["severity"] == "error" else "⚠ ") + issue["text"],
                       ParagraphStyle("i", parent=st_body, textColor=colors.HexColor(col)), 250 * mm))
    for a in boq["assumptions"]:
        block.append(P("• " + a, st_body, 250 * mm))
    story.append(KeepTogether(block))

    # Room schedule annex
    story += [Spacer(1, 6 * mm), P(tr["room_schedule"], st_h2, 250 * mm), Spacer(1, 2 * mm)]
    rhead = [tr["room"], tr["level"], tr["category"], tr["finish_codes"], tr["area"], tr["perimeter"], tr["height"],
             tr["doors"], tr["wall_tile"], tr["wall_paint"], tr["skirting"], tr["ceiling"]]
    rwidths = [36 * mm, 38 * mm, 15 * mm, 26 * mm] + [17.6 * mm] * 8
    rrows = [[P(h, st_head, w) for h, w in zip(rhead, rwidths)]]
    for r in boq["rooms"]:
        rrows.append([P(r["name"], st_cell, rwidths[0]), P(r["level"], st_cell, rwidths[1]),
                      S(_cat(tr, r["category"])), _codes(r), _fmt(r["area_m2"]), _fmt(r["perimeter_m"]),
                      _fmt(r["height_m"]), str(r["doors"]), _fmt(r["wall_tile_m2"]), _fmt(r["wall_paint_m2"]),
                      _fmt(r["skirting_m"]), _fmt(r["ceiling_m2"])])
    rstyles = [("BACKGROUND", (0, 0), (-1, 0), blue), ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#C9CFDA")),
               ("FONTNAME", (0, 0), (-1, -1), "Plex"), ("FONTSIZE", (0, 0), (-1, -1), 7.5),
               ("ALIGN", (4, 1), (-1, -1), "RIGHT"), ("VALIGN", (0, 0), (-1, -1), "TOP")]
    if rtl:
        rrows = [list(reversed(r)) for r in rrows]
        rwidths = list(reversed(rwidths))
        rstyles = [_mirror_style(s, len(rhead)) for s in rstyles]
    rt = Table(rrows, colWidths=rwidths, repeatRows=1)
    rt.setStyle(TableStyle(rstyles))
    story.append(rt)

    doc.build(story, onFirstPage=on_page, onLaterPages=on_page)
    return buf.getvalue()


def _mirror_style(s: tuple, ncols: int) -> tuple:
    """Mirror a TableStyle command's column indices for RTL tables."""
    cmd, (c0, r0), (c1, r1), *rest = s

    def m(c):
        c = c if c >= 0 else ncols + c
        return ncols - 1 - c
    a, b = m(c0), m(c1)
    if cmd == "ALIGN" and rest and rest[0] == "RIGHT":
        rest = ["LEFT"]
    return (cmd, (min(a, b), r0), (max(a, b), r1), *rest)
