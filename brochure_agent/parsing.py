"""Prepare uploaded sources for one multimodal Responses API request."""

import base64
import io
from email import policy
from email.parser import BytesParser
from html.parser import HTMLParser
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from lxml import etree
from PIL import Image, ImageOps
from pypdf import PdfReader

MAX_DOCUMENTS = 10
MAX_PHOTOS = 30
MAX_TEXT_CHARS = 100_000
MAX_PDF_PAGES = 30
MAX_TOTAL_PDF_PAGES = 40
DOCUMENT_TYPES = {".pdf", ".docx", ".txt", ".eml"}
WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
FALLBACK = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"


def _data_url(mime: str, data: bytes) -> str:
    return f"data:{mime};base64," + base64.b64encode(data).decode("ascii")


class _EmailHTML(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "head"}:
            self.hidden += 1
        elif tag in {"br", "div", "p", "li", "tr", "td"} and not self.hidden:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in {"script", "style", "head"}:
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def _email_sources(data: bytes) -> tuple[str, list[tuple[str, bytes]], list[str]]:
    """Read the email body and document attachments. Photos have a dedicated picker."""
    message = BytesParser(policy=policy.default).parsebytes(data)
    body = message.get_body(preferencelist=("plain", "html"))
    body_text = body.get_content() if body else ""
    if body and body.get_content_type() == "text/html":
        html = _EmailHTML()
        html.feed(body_text)
        html.close()
        body_text = "".join(html.parts)
    subject = str(message.get("Subject", "")).strip()
    text = "\n".join(part for part in (subject, body_text) if part)
    attachments = []
    skipped = False
    for part in message.iter_attachments():
        name = part.get_filename() or ""
        if Path(name).suffix.lower() in DOCUMENT_TYPES - {".eml"}:
            attachments.append((name, part.get_payload(decode=True) or b""))
        else:
            skipped = True
    warnings = ["Some email attachments were skipped. Add listing photos in the Photos section."] if skipped else []
    return text, attachments, warnings


def _docx_text(data: bytes) -> str:
    try:
        with ZipFile(io.BytesIO(data)) as archive:
            info = archive.getinfo("word/document.xml")
            if info.file_size > 4_000_000:
                raise ValueError("The Word document contains too much text. Upload a shorter extract.")
            parser = etree.XMLParser(resolve_entities=False, no_network=True)
            root = etree.fromstring(archive.read(info), parser)
    except (BadZipFile, etree.XMLSyntaxError, KeyError, RuntimeError, OSError) as exc:
        raise ValueError("The Word document could not be read. Save it as a new DOCX or paste the listing text.") from exc

    parts = []

    def collect(node):
        if node.tag in {WORD + "del", WORD + "moveFrom", FALLBACK}:
            return
        if node.tag == WORD + "t":
            parts.append(node.text or "")
        elif node.tag in {WORD + "tab", WORD + "br"}:
            parts.append(" ")
        for child in node:
            collect(child)
        if node.tag == WORD + "p":
            parts.append("\n")

    collect(root)
    return "".join(parts)


def _plain_text(data: bytes) -> str:
    encodings = ("utf-16",) if data.startswith((b"\xff\xfe", b"\xfe\xff")) else ("utf-8-sig", "cp1252")
    for encoding in encodings:
        try:
            text = data.decode(encoding)
        except UnicodeDecodeError:
            continue
        if "\x00" not in text:
            return text
    raise ValueError("Save the text file as UTF-8 or paste its contents.")


def _pdf_page_count(data: bytes) -> int:
    if b"%PDF-" not in data[:1024]:
        raise ValueError("The listing PDF could not be read. Export a new PDF or paste the listing text.")
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise ValueError("Unlock the listing PDF before uploading it.")
        count = len(reader.pages)
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("The listing PDF could not be read. Export a new PDF or paste the listing text.") from exc
    if not 1 <= count <= MAX_PDF_PAGES:
        raise ValueError(f"Use a listing PDF with 1–{MAX_PDF_PAGES} pages.")
    return count


def document_content(notes: str, documents: list[tuple[str, bytes]]) -> tuple[list[dict], list[str]]:
    notes = notes.strip()
    content = [{"type": "input_text", "text": notes}] if notes else []
    remaining = list(documents)
    warnings = []
    pages = 0
    characters = len(notes)
    # Email document attachments are appended and go through the same validation.
    for filename, data in remaining:
        if len(remaining) > MAX_DOCUMENTS:
            raise ValueError(f"Use up to {MAX_DOCUMENTS} source documents, including email attachments.")
        suffix = Path(filename).suffix.lower()
        if not data:
            raise ValueError("A source document is empty. Remove it or export a new copy.")
        if suffix == ".pdf":
            pages += _pdf_page_count(data)
            if pages > MAX_TOTAL_PDF_PAGES:
                raise ValueError(f"Use at most {MAX_TOTAL_PDF_PAGES} PDF pages across all sources.")
            content.append({"type": "input_file", "filename": "listing.pdf", "file_data": _data_url("application/pdf", data)})
            continue
        if suffix == ".eml":
            try:
                text, attachments, notices = _email_sources(data)
            except (LookupError, ValueError, RecursionError) as exc:
                raise ValueError("The email could not be read. Paste its text or export a new EML.") from exc
            remaining.extend(attachments)
            warnings.extend(notices)
        elif suffix == ".docx":
            text = _docx_text(data)
        elif suffix == ".txt":
            text = _plain_text(data)
        else:
            raise ValueError("Use PDF, DOCX, TXT or EML source documents.")
        if text.strip():
            characters += len(text)
            content.append({"type": "input_text", "text": text.strip()})
        elif suffix != ".eml":
            raise ValueError("A source document contains no readable text. Upload a PDF scan or paste its contents.")
    if not content:
        raise ValueError("Paste some property details or attach a listing document.")
    if characters > MAX_TEXT_CHARS:
        raise ValueError(f"Use up to {MAX_TEXT_CHARS:,} characters of listing text.")
    return content, list(dict.fromkeys(warnings))


def photo_content(photos: list[bytes]) -> list[dict]:
    if len(photos) > MAX_PHOTOS:
        raise ValueError(f"Choose up to {MAX_PHOTOS} photos.")
    content = []
    for index, data in enumerate(photos):
        try:
            with Image.open(io.BytesIO(data), formats=["JPEG", "PNG", "WEBP", "GIF"]) as source:
                if source.width * source.height > 32_000_000:
                    raise ValueError(f"Reduce the resolution of photo {index + 1} and try again.")
                source.load()
                photo = ImageOps.exif_transpose(source)
                photo.thumbnail((900, 900), Image.Resampling.LANCZOS)
                buffer = io.BytesIO()
                photo.convert("RGB").save(buffer, "JPEG", quality=80)
        except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
            raise ValueError(f"Photo {index + 1} could not be read. Use a JPG, PNG, GIF or WebP image.") from exc
        content.append({"type": "input_text", "text": f"Photo index {index}"})
        content.append({"type": "input_image", "detail": "auto", "image_url": _data_url("image/jpeg", buffer.getvalue())})
    return content
