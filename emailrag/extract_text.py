"""Convert attachments into searchable text, and report how it was done.

  PDF     text layer via pdfplumber, tables kept as Markdown tables; pages
          without a text layer (scans) are rendered and read with OCR
  Images  a description from a local vision model (what the picture or chart
          shows), plus OCR with Tesseract for any text in it
  Word    paragraphs, and tables as Markdown tables
  Excel   every sheet, one row per line
  PowerPoint  each slide's text and tables, in slide order
  Text    plain text, CSV, Markdown; HTML with tags removed

The original file is stored separately (attachments table), so answers can
link to the real document; this text is only what makes it searchable.
"""

import io
import shutil

from bs4 import BeautifulSoup
from docx import Document
from openpyxl import load_workbook

from . import config

MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024  # skip anything larger than 10 MB
OCR_LABEL = "[Text recognized by OCR, may contain recognition errors]"
VISION_LABEL = "[Image description written by a vision model]"
IMAGE_TYPES = (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".gif", ".webp")
BLOCK_TAGS = ["p", "div", "li", "tr", "table", "blockquote", "h1", "h2", "h3", "h4", "h5", "h6"]


def ocr_available():
    """True if OCR is switched on and the Tesseract program is installed."""
    return config.OCR_ENABLED and shutil.which("tesseract") is not None


def html_to_text(html, strip_quotes=False):
    """Strip HTML tags, scripts and styles, keeping one line per block of text.

    With strip_quotes=True, quoted earlier messages (Gmail's "gmail_quote"
    blocks and <blockquote>) are removed too; used for email bodies.
    """
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "head"]):
        tag.decompose()
    if strip_quotes:
        for tag in soup.select(".gmail_quote, blockquote"):
            tag.decompose()
    for tag in soup.find_all("br"):
        tag.replace_with("\n")
    for tag in soup.find_all(BLOCK_TAGS):  # line breaks around blocks, not inline tags like <b>
        tag.insert_before("\n")
        tag.insert_after("\n")
    lines = (" ".join(line.split()) for line in soup.get_text().splitlines())
    return "\n".join(line for line in lines if line)


def markdown_table(rows):
    """Rows of cells -> a Markdown table, which keeps rows and columns readable for the LLM."""
    rows = [[" ".join(str(cell or "").split()) for cell in row] for row in rows if any(row)]
    if not rows:
        return ""
    width = max(len(row) for row in rows)
    rows = [row + [""] * (width - len(row)) for row in rows]
    lines = ["| " + " | ".join(rows[0]) + " |", "|" + "---|" * width]
    lines += ["| " + " | ".join(row) + " |" for row in rows[1:]]
    return "\n".join(lines)


def remove_grid_lines(image):
    """Erase long horizontal and vertical lines (table borders), which confuse
    OCR layout analysis. Returns (cleaned image, True if any lines were found)."""
    import numpy as np
    from PIL import Image

    gray = np.array(image.convert("L"))
    dark = gray < 160

    def thin_runs(flags, max_width=8):
        """Positions in runs of at most max_width: real lines are thin, while a solid
        block (a slide's coloured header band) forms one wide run and is left alone."""
        positions, start = [], None
        for index, flag in enumerate(list(flags) + [False]):
            if flag and start is None:
                start = index
            elif not flag and start is not None:
                if index - start <= max_width:
                    positions += range(start, index)
                start = None
        return positions

    rows = thin_runs(dark.mean(axis=1) > 0.5)                             # thin, mostly dark rows
    cols = thin_runs(dark.mean(axis=0) > 0.5 * dark.any(axis=1).mean())   # thin, tall dark columns
    cleaned = gray.copy()
    for index in rows:
        cleaned[max(index - 2, 0): index + 3, :] = 255          # lines can be a few pixels thick
    for index in cols:
        cleaned[:, max(index - 2, 0): index + 3] = 255
    return Image.fromarray(cleaned), bool(rows or cols)


def ocr_image(image):
    """Read text from an image. Tables (detected by their grid lines) are read row
    by row after erasing the lines, so each row's cells stay together."""
    import pytesseract  # imported here so the app still runs where OCR is not installed

    cleaned, has_grid = remove_grid_lines(image)
    mode = "--psm 6" if has_grid else "--psm 3"  # 6: one uniform block, read row by row
    return pytesseract.image_to_string(cleaned if has_grid else image, lang=config.OCR_LANGUAGE, config=mode)


def _pdf_text(data):
    """Returns (text, method). Text pages are read directly; scanned pages use OCR."""
    import pdfplumber
    parts, methods = [], set()
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        for number, page in enumerate(pdf.pages[: config.MAX_PDF_PAGES], start=1):
            text = page.extract_text() or ""
            if len(text.strip()) >= 20:  # a real text layer
                methods.add("text")
                parts.append(text)
                for table in page.extract_tables():
                    table_text = markdown_table(table)
                    if table_text:
                        methods.add("tables")
                        parts.append(f"Table on page {number}:\n{table_text}")
            elif ocr_available():  # no text layer: a scanned page
                import pypdfium2
                image = pypdfium2.PdfDocument(data)[number - 1].render(scale=config.OCR_SCALE).to_pil()
                methods.add("ocr")
                parts.append(f"{OCR_LABEL}\n{ocr_image(image)}")
    return "\n\n".join(parts), "+".join(sorted(methods)) or "text"


def _image_text(data):
    """A vision-model description of the image, plus any text in it read with OCR."""
    from PIL import Image

    from .vision import describe_image

    parts, methods = [], []
    description, _ = describe_image(data)
    if description:
        parts.append(f"{VISION_LABEL}\n{description}")
        methods.append("vision")
    if ocr_available():
        image = Image.open(io.BytesIO(data))
        image.seek(0)  # first frame of an animated GIF
        text = ocr_image(image.convert("RGB")).strip()
        if len(text) >= 3:
            parts.append(f"{OCR_LABEL}\n{text}")
            methods.append("ocr")
    return "\n\n".join(parts), "+".join(methods) or "nothing readable"


def _docx_text(data):
    document = Document(io.BytesIO(data))
    parts = [paragraph.text for paragraph in document.paragraphs]
    for table in document.tables:
        parts.append(markdown_table([[cell.text for cell in row.cells] for row in table.rows]))
    return "\n".join(parts), "text"


def _pptx_text(data):
    from pptx import Presentation
    parts = []
    for number, slide in enumerate(Presentation(io.BytesIO(data)).slides, start=1):
        texts = []
        for shape in slide.shapes:
            if shape.has_text_frame and shape.text_frame.text.strip():
                texts.append(shape.text_frame.text.strip())
            if getattr(shape, "has_table", False) and shape.has_table:
                texts.append(markdown_table([[cell.text for cell in row.cells] for row in shape.table.rows]))
        if texts:
            parts.append(f"Slide {number}:\n" + "\n".join(texts))
    return "\n\n".join(parts), "text"


def _xlsx_text(data):
    workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    lines = []
    for sheet in workbook.worksheets:
        lines.append(f"Sheet: {sheet.title}")
        for row in sheet.iter_rows(values_only=True):
            cells = [str(cell) for cell in row if cell is not None]
            if cells:
                lines.append(" | ".join(cells))
    return "\n".join(lines), "text"


def attachment_to_text(filename, content_type, data):
    """Return (text, method, None) when the attachment was read, or (None, None, reason) when skipped.

    method says how the text was obtained, e.g. "text", "text+tables" or "ocr".
    """
    name = (filename or "").lower()
    if len(data) > MAX_ATTACHMENT_BYTES:
        return None, None, "larger than 10 MB"
    try:
        if name.endswith(".pdf") or content_type == "application/pdf":
            text, method = _pdf_text(data)
        elif name.endswith(IMAGE_TYPES) or content_type.startswith("image/"):
            text, method = _image_text(data)
        elif name.endswith(".docx"):
            text, method = _docx_text(data)
        elif name.endswith(".xlsx"):
            text, method = _xlsx_text(data)
        elif name.endswith(".pptx"):
            text, method = _pptx_text(data)
        elif name.endswith((".html", ".htm")) or content_type == "text/html":
            text, method = html_to_text(data.decode("utf-8", errors="replace")), "text"
        elif content_type.startswith("text/") or name.endswith((".txt", ".csv", ".md")):
            text, method = data.decode("utf-8", errors="replace"), "text"
        else:
            return None, None, f"unsupported type ({content_type})"
    except Exception as error:  # one broken file must not stop the whole import
        return None, None, f"could not be read ({type(error).__name__})"
    text = text.strip()
    if not text:
        return None, None, "no text found" if method != "nothing readable" else "image without readable text"
    return text, method, None
