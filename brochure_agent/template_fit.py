"""Estimate text fit without resizing or reflowing the handmade Word template."""

from __future__ import annotations

import re
from collections.abc import Mapping

from ._serif_metrics import BOLD, BOLDITALIC, ITALIC, REGULAR, width_em

# Widths are in points, from the template's fixed table cells (1 point = 20
# twips). The address repeats in four cells. It must fit the narrowest header.
# Each caption has a different width and leading in the handmade document.
_CAPTIONS = (
    (97.65, 6), (104.15, 8), (96.1, 6), (109.3, 6), (106.15, 7),
    (109.6, 7), (105.4, 6), (96.35, 6), (108.75, 9), (108.25, 8),
)
_LABELS = {
    "address": "Street address", "headline": "Headline", "beds_baths": "Beds and baths",
    "price": "Asking price", "mls": "MLS number", "total": "Total area",
}


class TemplateFitError(ValueError):
    def __init__(self, issues: dict[str, str]):
        self.issues = issues
        super().__init__(" ".join(issues.values()))


def field_label(key: str) -> str:
    prefix, _, index = key.partition("_")
    if prefix == "room":
        level, room = index.split("_")
        return f"Level {level}, room {room}"
    if prefix == "level":
        return f"Level {index} heading"
    names = {"summary": "Description line", "caption": "Caption", "includes": "Included item", "parking": "Parking line"}
    if prefix in names:
        return f"{names[prefix]} {index}"
    return _LABELS.get(key, key.capitalize())


def room_line(text: str) -> str:
    """Reproduce the original room column's space-aligned measurements."""
    if "|" not in text:
        return text.strip()
    room, size = (part.strip() for part in text.split("|", 1))
    if room and size:
        spaces = max(2, round((8.6 - width_em(room, BOLD)) / 0.25))
        return room + " " * spaces + size
    return room or size


def _line_count(text: str, advances: dict[str, int], point_size: float, width: float) -> int:
    """Estimate Word wrapping, including spaces, hyphenated words and long tokens."""
    capacity = width / point_size
    lines = 1
    used = gap = 0.0
    # A hyphen is a potential line break attached to the preceding syllable.
    for token in re.findall(r" +|[^ -]+-?|-", text.strip()):
        length = width_em(token, advances)
        if token.isspace():
            gap += length
            continue
        if used and used + gap + length > capacity:
            lines += 1
            used = gap = 0.0
        if length > capacity:
            for char in token:
                char_width = width_em(char, advances)
                if used + char_width > capacity:
                    lines += 1
                    used = 0.0
                used += char_width
        else:
            used += gap + length
        gap = 0.0
    return lines


def fit_issues(fields: Mapping[str, str]) -> dict[str, str]:
    """Return fields likely to clip at their original font size and geometry."""
    issues = {}
    for key, raw in fields.items():
        if key.startswith("summary_"):
            continue
        text = raw.strip()
        if not text:
            continue
        if key.startswith("caption_"):
            index = int(key.split("_")[1]) - 1
            width, allowed_lines = _CAPTIONS[index]
            font, point_size = ITALIC, 9.5 if index == 5 else 10
        elif key in ("address", "headline", "beds_baths", "price", "mls", "total") or key.startswith("level_"):
            width, allowed_lines = 234, 3 if key == "headline" else 1
            font = REGULAR if key == "mls" else BOLDITALIC
            point_size = {"price": 22, "mls": 11}.get(key, 18)
        elif key.startswith("room_"):
            text = room_line(text)
            width, allowed_lines, font, point_size = 236, 1, BOLD, 16
        else:
            width = 154.7 if key == "includes_5" else 157
            allowed_lines, font, point_size = 1, BOLD, 16
        if _line_count(text, font, point_size, width) > allowed_lines:
            lines = "one line" if allowed_lines == 1 else f"{allowed_lines} printed lines"
            issues[key] = f"{field_label(key)} may clip in Word. Shorten it to fit {lines}."
    # The eleven paragraphs share a single 443-point cell. Empty entries still
    # occupy a paragraph. The original 10.5-point body uses ~12.1-point lines
    # and an 18-point hanging indent inside a 240-point column.
    description_lines = 0
    first_summary = ""
    for i in range(1, 12):
        key = f"summary_{i}"
        text = fields.get(key, "")
        if text and not first_summary:
            first_summary = key
        description_lines += _line_count(text, REGULAR, 10.5, 222)
    # The following team card begins to clip line 36 in a rendered document.
    if description_lines > 35:
        excess = description_lines - 35
        unit = "line" if excess == 1 else "lines"
        issues[first_summary] = (
            "The property description may clip in Word. Shorten the description bullets "
            f"by about {excess} printed {unit} in total."
        )
    return issues
