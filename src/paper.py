from functools import lru_cache
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer


@lru_cache(maxsize=1)
def install_fonts():
    folder = Path("/usr/share/fonts/truetype/dejavu")
    if folder.is_dir():
        pair = [folder / f"DejaVuSans{weight}.ttf" for weight in ("", "-Bold")]
    else:
        folder = Path("/System/Library/Fonts/Supplemental")
        pair = [folder / f"Arial{weight}.ttf" for weight in ("", " Bold")]
    for name, file in zip(("Text", "Display"), pair):
        pdfmetrics.registerFont(TTFont(name, str(file)))


def compose(job, note):
    install_fonts()
    buffer = BytesIO()
    ink = colors.HexColor("#1B1B36")
    violet = colors.HexColor("#6454B8")
    muted = colors.HexColor("#605F7A")
    width, height = A4
    inset = 64
    book = SimpleDocTemplate(buffer, pagesize=A4, title=job["title"], author="Лист",
                             topMargin=110, bottomMargin=78, leftMargin=inset - 6, rightMargin=inset - 6)
    headline = ParagraphStyle("main", fontName="Display", fontSize=26, leading=33, textColor=ink)
    prose = ParagraphStyle("prose", fontName="Text", fontSize=11.5, leading=18, spaceAfter=13,
                           textColor=ink, allowOrphans=False, allowWidows=False)

    def margin(page, doc):
        page.saveState()
        page.setFillColor(colors.white)
        page.rect(0, 0, width, height, stroke=0, fill=1)
        # Stacked sheets from the site's wordmark, on a white page for printing.
        y = height - 61
        for offset, tint in ((-5, violet), (0, colors.HexColor("#B4AAFF")),
                             (5, colors.HexColor("#FFAE80"))):
            sheet = page.beginPath()
            sheet.moveTo(inset, y + offset)
            sheet.lineTo(inset + 12, y + offset + 6)
            sheet.lineTo(inset + 24, y + offset)
            sheet.lineTo(inset + 12, y + offset - 6)
            sheet.close()
            page.setFillColor(tint)
            page.drawPath(sheet, fill=1, stroke=0)
        page.setFillColor(ink)
        page.setFont("Display", 16)
        page.drawString(inset + 32, y - 5, "Лист")
        page.setFillColor(muted)
        page.setFont("Text", 9)
        page.drawString(inset + 94, y - 4, "КОНСПЕКТ ЛЕКЦИИ")
        page.drawString(inset, 41, "ID  " + job["ticket"])
        page.setFillColor(colors.HexColor("#EFECFF"))
        page.circle(width - inset - 13, 44, 13, stroke=0, fill=1)
        page.setFont("Display", 10)
        page.setFillColor(violet)
        page.drawCentredString(width - inset - 13, 40.5, str(doc.page))
        page.restoreState()

    content = [Paragraph(escape(job["title"]), headline), Spacer(1, 21)]
    content.extend(Paragraph(escape(p.strip()), prose) for p in note.splitlines() if p.strip())
    book.build(content, onFirstPage=margin, onLaterPages=margin)
    return buffer.getvalue()
