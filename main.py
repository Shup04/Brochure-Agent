"""Brochure Agent web application. Run locally with uvicorn main:app."""

import json
import os
import re
from base64 import b64encode
from contextlib import asynccontextmanager
from hmac import compare_digest
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from openai import APIConnectionError, APIError, RateLimitError
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import FormData, UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from brochure_agent.parsing import MAX_DOCUMENTS, MAX_PHOTOS
from brochure_agent.pipeline import draft_brochure
from brochure_agent.rendering import render_brochure
from brochure_agent.template_fields import FIELD_LIMITS
from brochure_agent.template_fit import TemplateFitError, fit_issues

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
MAX_REQUEST = 4_250_000
MAX_RESPONSE = 4_500_000
PHOTO_SLOTS = 11
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
PRIVATE = {"Cache-Control": "private, no-store"}


class RequestError(Exception):
    def __init__(self, message: str, status: int = 400, issues: dict[str, str] | None = None):
        super().__init__(message)
        self.message = message
        self.status = status
        self.issues = issues


@app.exception_handler(RequestError)
async def request_error(_request: Request, exc: RequestError):
    body = {"error": exc.message}
    if exc.issues:
        body["field_issues"] = exc.issues
    return JSONResponse(body, status_code=exc.status, headers=PRIVATE)


def local_workspace(request: Request) -> bool:
    loopback = {"127.0.0.1", "::1", "localhost"}
    return (not os.environ.get("VERCEL") and request.client is not None
            and request.client.host in loopback and request.url.hostname in loopback)


def authorize(request: Request) -> None:
    password = os.environ.get("BROCHURE_PASSWORD", "")
    if not password:
        if local_workspace(request):
            return
        raise RequestError("Set BROCHURE_PASSWORD in the server environment. On Vercel, redeploy after saving it.", 503)
    given = request.headers.get("Authorization", "").encode()
    basic = b"Basic " + b64encode(b":" + password.encode())
    if not compare_digest(given, basic) and not compare_digest(given, f"Bearer {password}".encode()):
        raise RequestError("Enter the workspace password to continue.", 401)


@asynccontextmanager
async def uploads(request: Request, max_files: int):
    authorize(request)
    if request.headers.get("content-type", "").split(";")[0].lower() != "multipart/form-data":
        raise RequestError("Send the listing as a file upload.", 415)
    length = request.headers.get("content-length")
    if length is not None and (not length.isdecimal() or len(length) > 12 or int(length) > MAX_REQUEST):
        raise RequestError("This upload is too large. Try a smaller file or fewer photos.", 413)

    async def limited_stream():
        size = 0
        async for chunk in request.stream():
            size += len(chunk)
            if size > MAX_REQUEST:
                raise MultiPartException("Upload exceeds the size limit.")
            yield chunk

    try:
        form = await MultiPartParser(
            request.headers, limited_stream(), max_files=max_files, max_fields=4, max_part_size=400_000
        ).parse()
    except MultiPartException as exc:
        raise RequestError("Check the upload size, file count, and form fields.", 413) from exc
    try:
        yield form
    finally:
        await form.close()


async def files(form: FormData, key: str, limit: int) -> list[tuple[str, bytes]]:
    values = form.getlist(key)
    if len(values) > limit:
        raise RequestError(f"Choose at most {limit} {key}.")
    result = []
    for value in values:
        if not isinstance(value, UploadFile) or not value.filename:
            raise RequestError(f"Choose a file for {key}.")
        result.append((value.filename, await value.read()))
    return result


def text_field(form: FormData, key: str, default: str = "") -> str:
    value = form.get(key, default)
    if not isinstance(value, str):
        raise RequestError(f"Check the {key} field.")
    return value


@app.get("/api/template")
def template(request: Request):
    return {"field_limits": FIELD_LIMITS, "photo_count": PHOTO_SLOTS,
            "password_required": bool(os.environ.get("BROCHURE_PASSWORD")) or not local_workspace(request)}


@app.post("/api/access")
async def access(request: Request):
    authorize(request)
    return Response(status_code=204, headers=PRIVATE)


@app.post("/api/draft")
async def draft(request: Request):
    async with uploads(request, MAX_PHOTOS + MAX_DOCUMENTS) as form:
        notes = text_field(form, "notes")
        documents = await files(form, "documents", MAX_DOCUMENTS)
        photos = [data for _, data in await files(form, "photos", MAX_PHOTOS)]
    try:
        result = await run_in_threadpool(draft_brochure, notes, documents, photos)
    except ValueError as exc:
        raise RequestError(str(exc), 422) from exc
    except RateLimitError as exc:
        raise RequestError("AI drafting is at its usage limit. Try later or enter the brochure manually.", 429) from exc
    except APIConnectionError as exc:
        raise RequestError("The AI service could not be reached in time. Try again or enter the brochure manually.", 503) from exc
    except APIError as exc:
        raise RequestError("The AI service could not generate a draft. Check the files and the site's model and API settings.", 502) from exc
    except RuntimeError as exc:
        raise RequestError(str(exc), 503) from exc
    body = result.model_dump()
    if issues := fit_issues(result.draft):
        body["field_issues"] = issues
    return JSONResponse(body, headers=PRIVATE)


@app.post("/api/render")
async def render(request: Request):
    async with uploads(request, PHOTO_SLOTS) as form:
        images = [data for _, data in await files(form, "photos", PHOTO_SLOTS)]
        try:
            fields = json.loads(text_field(form, "draft"))
            slots = json.loads(text_field(form, "photo_slots", json.dumps(list(range(len(images))))))
        except (ValueError, RecursionError) as exc:
            raise RequestError("The brochure form could not be read. Review the fields and try again.") from exc
    if not isinstance(fields, dict) or any(key not in FIELD_LIMITS or not isinstance(value, str) for key, value in fields.items()):
        raise RequestError("The draft contains an unrecognized field or a value other than text.")
    if not fields.get("address", "").strip():
        raise RequestError("Enter the property address before downloading.", 422)
    if (not isinstance(slots, list) or len(slots) != len(images)
            or any(type(slot) is not int or not 0 <= slot < PHOTO_SLOTS for slot in slots)
            or len(set(slots)) != len(slots)):
        raise RequestError("Review the photo assignments. Each photo needs its own brochure slot.")
    ordered = [None] * PHOTO_SLOTS
    for slot, image in zip(slots, images):
        ordered[slot] = image
    try:
        document = await run_in_threadpool(render_brochure, fields, ordered)
    except TemplateFitError as exc:
        raise RequestError("Shorten the marked fields to fit the Word template.", 422, exc.issues) from exc
    except ValueError as exc:
        raise RequestError(str(exc), 422) from exc
    if len(document) > MAX_RESPONSE:
        raise RequestError("The Word file exceeds the download limit. Use smaller photos and try again.", 413)
    address = re.sub(r'[^\w -]', '', fields["address"]).strip() or "Property"
    filename = quote(f"{address} brochure.docx", safe="")
    return Response(document, media_type=DOCX, headers={
        **PRIVATE,
        "Content-Disposition": f"attachment; filename=\"brochure.docx\"; filename*=UTF-8''{filename}",
    })


if os.environ.get("VERCEL"):
    @app.get("/")
    def home():
        return RedirectResponse("/index.html")
else:
    app.mount("/", StaticFiles(directory=Path(__file__).parent / "public", html=True), name="web")
