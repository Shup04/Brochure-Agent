"""Editable text and maximum lengths for the fixed-size brochure cells."""

FIELD_LIMITS = {
    "address": 33,
    "headline": 54,
    "beds_baths": 26,
    "price": 24,
    "mls": 23,
    # The longest bullet in the handmade brochure is 225 characters.
    # fit_issues also checks the printed height of all eleven bullets together.
    **{f"summary_{i}": 225 for i in range(1, 12)},
    **{f"caption_{i}": 95 for i in range(1, 11)},
    "location": 24,
    "style": 24,
    "heating": 24,
    "fireplace": 24,
    "parking_1": 24,
    "parking_2": 24,
    **{f"includes_{i}": 24 for i in range(1, 9)},
    "taxes": 24,
    "age": 24,
    "level_1": 29,
    **{f"room_1_{i}": 42 for i in range(1, 10)},
    "level_2": 29,
    **{f"room_2_{i}": 42 for i in range(1, 7)},
    "total": 29,
}
