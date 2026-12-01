import unittest
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from lxml import etree
from PIL import Image

from brochure_agent.rendering import DOCUMENT, PHOTO_PARTS, TEMPLATE, W, render_brochure
from brochure_agent.template_fields import FIELD_LIMITS


def document_xml(package):
    return etree.fromstring(package.read(DOCUMENT))


def layout(document):
    # Leave every run, paragraph, drawing, table and property in the comparison.
    for text in document.iter(W + "t"):
        text.text = None
    return etree.tostring(document, method="c14n")


class BrochureTemplateTests(unittest.TestCase):
    def test_original_word_formatting_and_branding(self):
        source = Path(__file__).resolve().parents[1] / "inputs" / "108 Thor Drive.docx"
        if not source.exists():
            self.skipTest("Private reference document is only present on the owner's machine")
        with ZipFile(source) as original, ZipFile(TEMPLATE) as template:
            self.assertEqual(layout(document_xml(original)), layout(document_xml(template)))
            self.assertEqual(set(original.namelist()), set(template.namelist()))
            mutable = {*PHOTO_PARTS, DOCUMENT, "docProps/core.xml"}
            for part in set(template.namelist()) - mutable:
                self.assertEqual(template.read(part), original.read(part), part)
            for path in PHOTO_PARTS:
                self.assertNotEqual(original.read(path), template.read(path))
            # All fixed visible copy must be branding, section labels or the disclaimer.
            fixed = {n.text.strip() for n in document_xml(template).iter(W + "t")
                     if n.text and n.text.strip() and not n.text.startswith("{{")}
            self.assertEqual(fixed, {
                "Linda Turner & Kristy Janota", "& Associates", "REMAX Kamloops",
                "proudly presents", "Location:", "Style:", "Heating:", "Fireplace:",
                "Parking:", "Includes:", "Taxes:", "Age:", "“All measurements approximate”",
            })

    def test_all_fields_land_in_existing_runs(self):
        fields = {key: f"Field {key}" for key in FIELD_LIMITS}
        fields.update(address="27 Alder & Birch", room_1_1="Living Room | 12 x 11")
        result = render_brochure(fields)
        with ZipFile(BytesIO(result)) as brochure, ZipFile(TEMPLATE) as template:
            doc = document_xml(brochure)
            nodes = [n.text for n in doc.iter(W + "t") if n.text]
            self.assertEqual(nodes.count(fields["address"]), 4)
            self.assertIn("Living Room            12 x 11", nodes)
            self.assertFalse(any("{{" in t for t in nodes))
            for key in fields.keys() - {"room_1_1"}:
                self.assertIn(fields[key], nodes)
            self.assertEqual(layout(document_xml(template)), layout(doc))
            for part in set(template.namelist()) - {DOCUMENT}:
                self.assertEqual(template.read(part), brochure.read(part))

    def test_only_assigned_photos_change_and_unused_bullets_are_empty(self):
        red = BytesIO()
        Image.new("RGBA", (40, 100), (240, 0, 0, 255)).save(red, format="PNG")
        with ZipFile(BytesIO(render_brochure({"summary_1": "Private garden"}, [red.getvalue(), None, red.getvalue()]))) as package:
            for i, part in enumerate(PHOTO_PARTS):
                with Image.open(BytesIO(package.read(part))) as picture:
                    self.assertEqual(picture.format, "JPEG")
                    self.assertGreater(picture.width, picture.height)
                    if i in (0, 2):
                        self.assertLess(picture.getpixel((0, 0))[1], 5)
                    else:
                        self.assertEqual(picture.getpixel((0, 0)), (255, 255, 255))
            numbers = [n.get(W + "val") for n in document_xml(package).iter(W + "numId")]
            self.assertEqual(numbers, ["10"] + ["0"] * 10)

    def test_invalid_content_is_rejected(self):
        for fields, photos in [
            ({"unexpected": ""}, []),
            ({"headline": "a" * (FIELD_LIMITS["headline"] + 1)}, []),
            ({"headline": "line\nbreak"}, []),
            ({}, [None] * 12),
            ({}, [b"damaged photo"]),
        ]:
            with self.subTest(fields=fields, count=len(photos)), self.assertRaises(ValueError):
                render_brochure(fields, photos)


if __name__ == "__main__":
    unittest.main()
