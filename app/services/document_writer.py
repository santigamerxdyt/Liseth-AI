"""Render user-provided text into a document that its native reader can open."""
import csv
import io
from pathlib import Path


def render_document(filename: str, text: str) -> bytes:
    ext = Path(filename).suffix.lower()
    out = io.BytesIO()
    if ext in {".docx", ".pptx", ".xlsx", ".pdf"} and len(text) > 250_000:
        raise ValueError("El documento supera el límite de 250.000 caracteres.")
    if ext == ".docx":
        from docx import Document
        document = Document()
        for line in text.splitlines() or [""]:
            document.add_paragraph(line)
        document.save(out)
    elif ext == ".xlsx":
        from openpyxl import Workbook
        workbook = Workbook()
        for row, values in enumerate(csv.reader(io.StringIO(text)), start=1):
            if len(values) > 16384:
                raise ValueError("Demasiadas columnas para Excel.")
            for col, value in enumerate(values, start=1):
                if len(value) > 32767:
                    raise ValueError("Una celda excede la longitud admitida por Excel.")
                cell = workbook.active.cell(row, col, value)
                cell.data_type = "s"
        workbook.save(out)
        workbook.close()
    elif ext == ".pptx":
        from pptx import Presentation
        deck = Presentation()
        for section in text.split("\n---\n"):
            lines = section.splitlines() or [""]
            slide = deck.slides.add_slide(deck.slide_layouts[1])
            slide.shapes.title.text = lines[0]
            slide.placeholders[1].text = "\n".join(lines[1:])
        deck.save(out)
    elif ext == ".pdf":
        from xml.sax.saxutils import escape
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.platypus import Paragraph, SimpleDocTemplate
        style = getSampleStyleSheet()["BodyText"]
        paragraphs = [Paragraph(escape(line) or "&#160;", style) for line in text.splitlines() or [""]]
        SimpleDocTemplate(out, title=Path(filename).stem).build(paragraphs)
    elif ext in {"", ".txt", ".md", ".csv", ".tsv", ".json", ".xml", ".yaml", ".yml", ".html", ".htm",
                 ".css", ".js", ".jsx", ".ts", ".tsx", ".py", ".c", ".cpp", ".h", ".java", ".toml", ".ini", ".sql", ".log", ".rst"}:
        return text.encode("utf-8")
    else:
        raise ValueError("El editor admite texto, PDF, DOCX, XLSX y PPTX. Usa Subir para conservar un archivo binario existente.")
    return out.getvalue()
