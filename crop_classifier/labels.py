"""Shared labels for Honeycomb's circled-content classifier."""

LABELS = ["table", "chart", "equation", "diagram", "ink", "text", "mixed"]
LABEL_TO_ID = {label: i for i, label in enumerate(LABELS)}

# Text is the only class whose meaning OCR can normally carry without the
# pixels. Every other class depends on layout, glyphs, marks, or image structure.
PIXELS_REQUIRED = {
    "table": True,
    "chart": True,
    "equation": True,
    "diagram": True,
    "ink": True,
    "text": False,
    "mixed": True,
}
