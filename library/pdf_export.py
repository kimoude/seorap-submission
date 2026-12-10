"""Turn a plain-text task result into a downloadable A4 PDF."""
from io import BytesIO
import os
from pathlib import Path
from threading import Lock
from xml.sax.saxutils import escape


_render_lock = Lock()


def task_pdf(title, text):
    from reportlab.lib.enums import TA_LEFT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

    with _render_lock:
        font = "DrawerKorean"
        if font not in pdfmetrics.getRegisteredFontNames():
            paths = (Path("/usr/share/fonts/truetype/nanum/NanumGothic.ttf"),
                     Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts/malgun.ttf")
            source = next((path for path in paths if path.is_file()), None)
            if source is None:
                raise RuntimeError("PDF 한글 글꼴을 찾지 못했습니다.")
            pdfmetrics.registerFont(TTFont(font, str(source)))

        output = BytesIO()
        document = SimpleDocTemplate(output, pagesize=A4, title=title, author="서랍",
                                     leftMargin=18 * mm, rightMargin=18 * mm,
                                     topMargin=18 * mm, bottomMargin=18 * mm)
        body = ParagraphStyle("Body", fontName=font, fontSize=10.5, leading=16,
                              alignment=TA_LEFT, wordWrap="CJK")
        heading = ParagraphStyle("Title", parent=body, fontSize=20, leading=28, spaceAfter=14)
        blocks = [Paragraph(escape(title), heading)]
        for line in text.splitlines():
            blocks.append(Paragraph(escape(line), body) if line.strip() else Spacer(1, 7))
        document.build(blocks)
        return output.getvalue()
