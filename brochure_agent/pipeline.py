"""Draft the brochure in memory using a single multimodal model request."""

import json
import os

from pydantic import ValidationError

from .copywriting import INSTRUCTIONS, assemble_draft
from .dependencies import build_client
from .models import BrochureCopy, DEFAULT_MODEL, DraftResult
from .parsing import document_content, photo_content


def draft_brochure(notes: str, documents: list[tuple[str, bytes]], photos: list[bytes]) -> DraftResult:
    content, warnings = document_content(notes, documents)
    content.extend(photo_content(photos))

    try:
        with build_client() as client:
            response = client.responses.parse(
                model=os.getenv("OPENAI_MODEL") or DEFAULT_MODEL,
                input=[
                    {"role": "developer", "content": INSTRUCTIONS},
                    {"role": "user", "content": content},
                ],
                text_format=BrochureCopy,
                reasoning={"effort": "medium"},
                max_output_tokens=10_000,
                store=False,
            )
    except (ValidationError, json.JSONDecodeError) as exc:
        raise RuntimeError("The draft was incomplete. Try generating it again.") from exc
    if response.status != "completed" or response.output_parsed is None:
        raise RuntimeError("The AI could not produce a complete draft. Check the source material and try again.")
    return assemble_draft(response.output_parsed, len(photos), warnings)
