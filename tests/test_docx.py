import unittest
from io import BytesIO
from pathlib import Path
import re
from zipfile import ZipFile

from lxml import etree
from PIL import Image

from brochure_agent.rendering import DOCUMENT, PHOTO_PARTS, TEMPLATE, W, render_brochure
from brochure_agent.template_fields import FIELD_LIMITS
from brochure_agent.template_fit import TemplateFitError, fit_issues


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
            # The width estimate must also admit the original's printed content.
            fields = {}
            for sample, tagged in zip(document_xml(original).iter(W + "p"), document_xml(template).iter(W + "p")):
                match = re.search(r"\{\{(\w+)\}\}", "".join(tagged.itertext()))
                if match:
                    fields[match[1]] = "".join(sample.itertext())
            self.assertEqual(fit_issues(fields), {})
            original_summary = {key: text for key, text in fields.items() if key.startswith("summary_")}
            self.assertEqual(len(original_summary), 11)
            with ZipFile(BytesIO(render_brochure(original_summary))) as brochure:
                text_runs = {node.text for node in document_xml(brochure).iter(W + "t")}
                for text in original_summary.values():
                    self.assertIn(text.strip(), text_runs)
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

    def test_wide_text_is_reported_under_character_limits(self):
        fields = {
            "address": "410-1234 West Woodlands Boulevard",
            "location": "North Thompson Valley",
            "level_1": "Western Mountain Wing (2,000)",
            "room_1_2": "Family / Recreation Room | 17’11 x 14’2",
            "caption_3": "WIDE WINDOWS OVERLOOK THE MOUNTAINS FROM THIS WEST-FACING ROOM WITH WRAPAROUND VALLEY VIEWS",
        }
        self.assertTrue(all(len(value) <= FIELD_LIMITS[key] for key, value in fields.items()))
        with self.assertRaises(TemplateFitError) as caught:
            render_brochure(fields)
        self.assertEqual(set(caught.exception.issues), set(fields))
        self.assertIn("Level 1, room 2", caught.exception.issues["room_1_2"])
        self.assertFalse(fit_issues({
            "address": "104-789 Little Lilac Trail", "headline": "Welcoming Mountain Home With Views Across The Valley",
            "room_1_2": "Family Room | 17’11 x 14’2", "level_1": "Main floor (1,834 sq. ft.)",
            "caption_3": "The spacious family room with large windows opens to the covered deck with mountain views.",
        }))

    def test_summary_capacity_is_shared_across_all_eleven_bullets(self):
        text = "MULTIPURPOSE ROOMS WITH WIDE WINDOWS OVERLOOK THE MOUNTAINS AND OFFER ACCESS TO THE COVERED DECK AND PRIVATE GARDEN"
        fields = {f"summary_{i}": text for i in range(1, 12)}
        self.assertEqual(set(fit_issues(fields)), {"summary_1"})
        self.assertFalse(fit_issues({"summary_1": text}))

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
