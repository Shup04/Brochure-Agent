import json
import os
import unittest
from base64 import b64encode
from io import BytesIO
from unittest.mock import patch
from zipfile import ZipFile

import httpx2
from lxml import etree
from PIL import Image

from brochure_agent.models import DraftResult
from brochure_agent.rendering import DOCUMENT, PHOTO_PARTS, W
from main import MAX_REQUEST, app


class WebWorkflowTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        # Every test has the same access rules as the hosted app.
        environment = patch.dict(os.environ, {"VERCEL": "1", "BROCHURE_PASSWORD": "test-access"})
        environment.start()
        self.addCleanup(environment.stop)
        self.client = httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app), base_url="https://brochure.test",
            headers={"Authorization": "Bearer test-access"},
        )
        self.addAsyncCleanup(self.client.aclose)

    async def test_hosted_routes_require_workspace_access(self):
        for route in ("access", "draft", "render"):
            denied = await self.client.post(f"/api/{route}", headers={"Authorization": "Bearer incorrect"})
            self.assertEqual(denied.status_code, 401)
            with patch.dict(os.environ, {"BROCHURE_PASSWORD": ""}):
                unconfigured = await self.client.post(f"/api/{route}")
                self.assertEqual(unconfigured.status_code, 503)

    async def test_unlock_before_uploading(self):
        password = "Büro 🔑"
        header = b64encode((":" + password).encode()).decode("ascii")
        with patch.dict(os.environ, {"BROCHURE_PASSWORD": password}):
            config = await self.client.get("/api/template")
            self.assertTrue(config.json()["password_required"])
            unlocked = await self.client.post("/api/access", headers={"Authorization": "Basic " + header})
            self.assertEqual(unlocked.status_code, 204)
            self.assertIn("no-store", unlocked.headers["cache-control"])
            self.assertFalse(unlocked.content)

    async def test_draft_and_reviewed_download(self):
        picture = BytesIO()
        Image.new("RGB", (100, 80), "navy").save(picture, "JPEG")
        jpeg = picture.getvalue()
        suggested = DraftResult(draft={"address": "123 Alder"}, photo_order=[0], warnings=[])
        with patch("main.draft_brochure", return_value=suggested) as generate:
            draft = await self.client.post("/api/draft", data={"notes": "Listing notes"}, files=[
                ("documents", ("email.txt", b"123 Alder", "text/plain")),
                ("photos", ("outside.jpg", jpeg, "image/jpeg")),
            ])
            self.assertEqual(draft.status_code, 200)
            self.assertEqual(draft.json(), suggested.model_dump())
            generate.assert_called_once_with("Listing notes", [("email.txt", b"123 Alder")], [jpeg])

        fields = draft.json()["draft"] | {"address": "124 Alder", "caption_3": "Garden"}
        result = await self.client.post("/api/render", data={
            "draft": json.dumps(fields), "photo_slots": "[3]"
        }, files={"photos": ("garden.jpg", jpeg, "image/jpeg")})
        self.assertEqual(result.status_code, 200)
        self.assertIn("no-store", result.headers["cache-control"])
        self.assertIn("124%20Alder", result.headers["content-disposition"])
        with ZipFile(BytesIO(result.content)) as package:
            words = [n.text for n in etree.fromstring(package.read(DOCUMENT)).iter(W + "t")]
            self.assertEqual(words.count("124 Alder"), 4)
            self.assertIn("Garden", words)
            for index, part in enumerate(PHOTO_PARTS):
                with Image.open(BytesIO(package.read(part))) as frame:
                    self.assertEqual(frame.getpixel((0, 0)) == (255, 255, 255), index != 3)

    async def test_reject_invalid_draft_and_oversized_upload(self):
        for fields in ({}, {"address": "x" * 100}, {"address": "Oak", "bad": "value"}):
            result = await self.client.post("/api/render", files={"draft": (None, json.dumps(fields))})
            self.assertGreaterEqual(result.status_code, 400)
            self.assertIn("error", result.json())
        with patch("main.draft_brochure") as generate:
            response = await self.client.post("/api/draft", files={"documents": ("big.txt", b"x" * MAX_REQUEST)})
            self.assertEqual(response.status_code, 413)
            generate.assert_not_called()

    async def test_wide_text_can_be_reviewed_before_export(self):
        fields = {"address": "W" * 24}
        with patch("main.draft_brochure", return_value=DraftResult(draft=fields, photo_order=[], warnings=[])):
            draft = await self.client.post("/api/draft", files={"notes": (None, "Review this address")})
        self.assertEqual(draft.status_code, 200)
        self.assertIn("address", draft.json()["field_issues"])
        render = await self.client.post("/api/render", files={"draft": (None, json.dumps(fields))})
        self.assertEqual(render.status_code, 422)
        self.assertEqual(render.json()["field_issues"], draft.json()["field_issues"])
