"""Fill the existing Word package while retaining its runs, drawings and tables."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from lxml import etree
from PIL import Image, ImageOps, UnidentifiedImageError

from .template_fields import FIELD_LIMITS
from .template_fit import TemplateFitError, field_label, fit_issues, room_line

TEMPLATE = Path(__file__).resolve().parent.parent / "templates" / "brochure.docx"
DOCUMENT = "word/document.xml"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
WP = "{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
# Cover, first five gallery frames, second five gallery frames. The two PNGs
# outside this list are the original team card and ornamental divider.
PHOTO_PARTS = tuple(f"word/media/image{i}.jpg" for i in (7, 1, 2, 3, 4, 5, 9, 10, 11, 12, 13))


def _field_text(key: str, fields: Mapping[str, str]) -> str:
    text = fields.get(key, "")
    if not isinstance(text, str) or len(text) > FIELD_LIMITS[key]:
        raise ValueError(f"{field_label(key)} must be text of at most {FIELD_LIMITS[key]} characters.")
    if any(ord(c) < 32 or 0xd800 <= ord(c) <= 0xdfff or ord(c) in (0xfffe, 0xffff) for c in text):
        raise ValueError(f"{field_label(key)} must be a single line of printable text.")
    if key.startswith("room_"):
        return room_line(text)
    return text.strip()


def _fill_document(document: etree._Element, fields: Mapping[str, str]) -> None:
    for paragraph in document.iter(W + "p"):
        for node in paragraph.iterfind(f"./{W}r/{W}t"):
            token = re.fullmatch(r"\{\{(\w+)\}\}", node.text or "")
            if token:
                key = token[1]
                node.text = _field_text(key, fields)
                if key.startswith("summary_") and not node.text:
                    # Keep the empty paragraph and its row height. A vacant
                    # list paragraph would otherwise print a stray bullet.
                    number = paragraph.find(f"./{W}pPr/{W}numPr/{W}numId")
                    number.set(W + "val", "0")


def _photo_dimensions(document: etree._Element, relationships: bytes) -> dict[str, tuple[int, int]]:
    targets = {rel.get("Id"): "word/" + rel.get("Target") for rel in etree.fromstring(relationships)}
    result = {}
    for frame in document.iter(WP + "inline"):
        extent = frame.find(WP + "extent")
        blip = frame.find(".//" + A + "blip")
        path = targets[blip.get(R + "embed")]
        result[path] = (int(extent.get("cx")), int(extent.get("cy")))
    return result


def _prepare_photo(raw: bytes, frame: tuple[int, int], index: int) -> bytes:
    try:
        with Image.open(BytesIO(raw), formats=("JPEG", "PNG", "WEBP", "GIF")) as original:
            if original.width * original.height > 32_000_000:
                raise ValueError(f"Photo {index + 1} exceeds 32 megapixels.")
            # Resize before allocating a full RGB raster for large JPEGs.
            original.draft("RGB", (1600, 1600))
            photo = ImageOps.exif_transpose(original)
            if photo.has_transparency_data:
                rgba = photo.convert("RGBA")
                photo = Image.new("RGB", rgba.size, "white")
                photo.paste(rgba, mask=rgba.getchannel("A"))
            else:
                photo = photo.convert("RGB")
            width = 960 if index == 0 else 640
            height = round(width * frame[1] / frame[0])
            photo = ImageOps.fit(photo, (width, height), Image.Resampling.LANCZOS)
            output = BytesIO()
            # Omit original metadata (EXIF can contain GPS coordinates).
            photo.save(output, format="JPEG", quality=86, optimize=True)
            return output.getvalue()
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError) as exc:
        raise ValueError(f"Photo {index + 1} could not be read as a supported image.") from exc


def render_brochure(fields: Mapping[str, str], photos: Sequence[bytes | None] = ()) -> bytes:
    """Return a DOCX with the cover first in photos, followed by gallery 1–10."""
    if len(photos) > len(PHOTO_PARTS):
        raise ValueError("The brochure has one cover and ten gallery photo frames.")
    unknown = fields.keys() - FIELD_LIMITS.keys()
    if unknown:
        raise ValueError(f"Unknown brochure field: {min(unknown)}")
    output = BytesIO()
    with ZipFile(TEMPLATE) as template, ZipFile(output, "w") as result:
        document = etree.fromstring(template.read(DOCUMENT))
        _fill_document(document, fields)
        if issues := fit_issues(fields):
            raise TemplateFitError(issues)
        frames = _photo_dimensions(document, template.read("word/_rels/document.xml.rels"))
        changes = {DOCUMENT: etree.tostring(document, encoding="UTF-8", xml_declaration=True, standalone=True)}
        for index, raw in enumerate(photos):
            if raw is not None:
                path = PHOTO_PARTS[index]
                changes[path] = _prepare_photo(raw, frames[path], index)
        for member in template.infolist():
            data = changes[member.filename] if member.filename in changes else template.read(member)
            result.writestr(member, data)
    return output.getvalue()
