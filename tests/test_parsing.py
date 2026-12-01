import io
import unittest
from datetime import date
from email.message import EmailMessage
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZipFile

from PIL import Image
from pypdf import PdfWriter

from brochure_agent.copywriting import property_age
from brochure_agent.models import BrochureCopy, DEFAULT_MODEL
from brochure_agent.parsing import document_content
from brochure_agent.pipeline import draft_brochure


class PropertyAgeTests(unittest.TestCase):
    def test_age_from_construction_year_follows_calendar_and_ignores_future_year(self):
        with patch("brochure_agent.copywriting.date", wraps=date) as calendar:
            calendar.today.return_value = date(2030, 12, 31)
            self.assertEqual(property_age(2000, None), "30 Years")
            self.assertEqual(property_age(2030, 3), "0 Years")
            self.assertEqual(property_age(2031, 3), "")
            calendar.today.return_value = date(2031, 1, 1)
            self.assertEqual(property_age(2000, None), "31 Years")

    def test_missing_construction_year_uses_only_explicit_age(self):
        self.assertEqual(property_age(None, 1), "1 Year")
        self.assertEqual(property_age(None, None), "")


def document_xml(text):
    result = io.BytesIO()
    with ZipFile(result, "w") as archive:
        archive.writestr("word/document.xml", f"""
            <w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
            <w:body><w:p><w:del><w:r><w:t>Outdated amount</w:t></w:r></w:del>
            <w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>""")
    return result.getvalue()


def photo_bytes():
    result = io.BytesIO()
    Image.new("RGB", (450, 250), "blue").save(result, "JPEG")
    return result.getvalue()


class ListingSourceTests(unittest.TestCase):
    def test_eml_html_docx_attachment_and_inline_scan_pdf(self):
        message = EmailMessage()
        message["Subject"] = "Updated listing"
        message.set_content("<p>Kitchen has a pantry.</p><script>tracking</script>", subtype="html")
        message.add_attachment(document_xml("New asking price"), maintype="application", subtype="octet-stream", filename="facts.docx")
        message.add_attachment(b"photo", maintype="image", subtype="jpeg", filename="exterior.jpg")
        document = PdfWriter()
        document.add_blank_page(width=80, height=120)
        buffer = io.BytesIO()
        document.write(buffer)
        content, warnings = document_content("", [("input.eml", message.as_bytes()), ("scanned.pdf", buffer.getvalue())])
        text = "\n".join(item["text"] for item in content if item["type"] == "input_text")
        for expected in ("Updated listing", "Kitchen has a pantry.", "New asking price"):
            self.assertIn(expected, text)
        self.assertNotIn("Outdated amount", text)
        self.assertNotIn("tracking", text)
        self.assertTrue(warnings)
        pdf, = (item for item in content if item["type"] == "input_file")
        self.assertTrue(pdf["file_data"].startswith("data:application/pdf;base64,JVBER"))

    def test_source_errors_precede_ai_request(self):
        bad_inputs = [
            ("", [], []),
            ("", [("listing.docx", b"broken")], []),
            ("", [("listing.pdf", b"broken")], []),
            ("facts", [], [photo_bytes()[:-100]]),
        ]
        with patch("brochure_agent.pipeline.build_client") as client:
            for notes, docs, photos in bad_inputs:
                with self.subTest(notes=notes, docs=len(docs), photos=len(photos)), self.assertRaises(ValueError):
                    draft_brochure(notes, docs, photos)
            client.assert_not_called()


class DraftTests(unittest.TestCase):
    def test_images_and_captions_track_selected_slot(self):
        with patch("brochure_agent.pipeline.build_client") as build_client:
            def parse(**request):
                self.assertEqual(request["model"], DEFAULT_MODEL)
                self.assertFalse(request["store"])
                self.assertIs(request["text_format"], BrochureCopy)
                choices = request["input"][1]["content"]
                photo_inputs = [item for item in choices if item["type"] == "input_image"]
                self.assertEqual(len(photo_inputs), 3)
                self.assertTrue(all(i["image_url"].startswith("data:image/jpeg;base64,") for i in photo_inputs))
                response = BrochureCopy(
                    address="12 Example Lane", headline="Kitchen with a pantry", beds_baths="",
                    price="", mls="", summary=[], location="", style="", heating="", fireplace="",
                    parking=[], includes=[], taxes="", year_built=None, age_years=None, floors=[],
                    total="", photos=[
                        {"index": 2, "caption": ""},
                        {"index": 2, "caption": "Repeated photo"},
                        {"index": 100, "caption": "Unknown photo"},
                        {"index": 0, "caption": "A pantry keeps the kitchen organised."},
                    ], warnings=[],
                )
                return SimpleNamespace(status="completed", output_parsed=response)

            build_client.return_value.__enter__.return_value.responses.parse.side_effect = parse
            with patch.dict("os.environ", {"OPENAI_MODEL": DEFAULT_MODEL}):
                result = draft_brochure("12 Example Lane", [], [photo_bytes()] * 3)
        self.assertEqual(result.photo_order, [2, 0])
        self.assertEqual(result.draft["caption_1"], "A pantry keeps the kitchen organised.")
        self.assertEqual(result.draft["caption_2"], "")
        self.assertEqual(result.draft["mls"], "")
        self.assertEqual(len(result.warnings), 1)


if __name__ == "__main__":
    unittest.main()
