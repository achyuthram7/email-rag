"""Convert attachments (PDF, Word, Excel, text, HTML) into plain text for searching."""

import io

from bs4 import BeautifulSoup
from docx import Document
from openpyxl import load_workbook
from pypdf import PdfReader

MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024  # skip anything larger than 10 MB


BLOCK_TAGS = ["p", "div", "li", "tr", "table", "blockquote", "h1", "h2", "h3", "h4", "h5", "h6"]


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


def _pdf_text(data):
    reader = PdfReader(io.BytesIO(data))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def _docx_text(data):
    document = Document(io.BytesIO(data))
    parts = [paragraph.text for paragraph in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            parts.append(" | ".join(cell.text for cell in row.cells))
    return "\n".join(parts)


def _xlsx_text(data):
    workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    lines = []
    for sheet in workbook.worksheets:
        lines.append(f"Sheet: {sheet.title}")
        for row in sheet.iter_rows(values_only=True):
            cells = [str(cell) for cell in row if cell is not None]
            if cells:
                lines.append(" | ".join(cells))
    return "\n".join(lines)


def attachment_to_text(filename, content_type, data):
    """Return (text, None) if the attachment was read, or (None, reason) if it was skipped."""
    name = (filename or "").lower()
    if len(data) > MAX_ATTACHMENT_BYTES:
        return None, "larger than 10 MB"
    try:
        if name.endswith(".pdf") or content_type == "application/pdf":
            text = _pdf_text(data)
        elif name.endswith(".docx"):
            text = _docx_text(data)
        elif name.endswith(".xlsx"):
            text = _xlsx_text(data)
        elif name.endswith((".html", ".htm")) or content_type == "text/html":
            text = html_to_text(data.decode("utf-8", errors="replace"))
        elif content_type.startswith("text/") or name.endswith((".txt", ".csv", ".md")):
            text = data.decode("utf-8", errors="replace")
        else:
            return None, f"unsupported type ({content_type})"
    except Exception as error:  # one broken file must not stop the whole import
        return None, f"could not be read ({type(error).__name__})"
    text = text.strip()
    if not text:
        return None, "no text found (it may be a scanned image)"
    return text, None
