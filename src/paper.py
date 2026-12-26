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
    ink, green = "#152E29", "#12634F"
    book = SimpleDocTemplate(buffer, pagesize=A4, title=job["title"], author="Лист",
                             topMargin=100, bottomMargin=78, leftMargin=52, rightMargin=52)
    headline = ParagraphStyle("main", fontName="Display", fontSize=23, leading=30, textColor=colors.HexColor(ink))
    prose = ParagraphStyle("prose", fontName="Text", fontSize=11, leading=17.5, spaceAfter=12,
                           textColor=colors.HexColor(ink), allowOrphans=False, allowWidows=False)

    def margin(page, doc):
        page.setFillColor(colors.HexColor(green))
        page.setFont("Display", 13)
        page.drawString(58, 778, "Лист")
        page.setFont("Text", 9)
        page.drawRightString(537, 778, "КОНСПЕКТ ЛЕКЦИИ")
        page.setStrokeColor(colors.HexColor("#ABD3BF"))
        page.line(58, 765, 537, 765)
        page.line(58, 62, 537, 62)
        page.drawString(58, 43, "ID  " + job["ticket"])
        page.drawRightString(537, 43, str(doc.page))

    content = [Paragraph(escape(job["title"]), headline), Spacer(1, 21)]
    content.extend(Paragraph(escape(p.strip()), prose) for p in note.splitlines() if p.strip())
    book.build(content, onFirstPage=margin, onLaterPages=margin)
    return buffer.getvalue()
