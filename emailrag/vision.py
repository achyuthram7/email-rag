"""Describe images with a local vision model, so pictures and charts become searchable.

The model runs in Ollama like Mistral (default: Qwen2.5-VL 7B, Apache-2.0).
Descriptions are made once, at ingestion time, and stored as searchable text
next to the original image, so asking questions never waits for the vision model.
"""

import io
import time

import ollama

from . import config

PROMPT = """Describe this image so it can be found by a text search.
Start with what kind of image it is (photo, chart, diagram, screenshot, table, scanned document, logo).
If it is a chart: give its type, title, axis labels, and the key values and trends,
including which item is largest and smallest.
If it is a diagram: name the parts and how they connect.
Copy any important visible text exactly. Describe only what is visible; do not guess.
Use at most 150 words."""


def worth_describing(data):
    """Skip tiny images (logos, icons, tracking pixels): they add noise, not meaning."""
    from PIL import Image
    try:
        width, height = Image.open(io.BytesIO(data)).size
    except Exception:
        return False
    return min(width, height) >= config.VISION_MIN_SIDE


def prepare_image(data):
    """Scale large images down (longest side VISION_MAX_SIDE pixels) and convert to PNG.
    A 1400 x 900 chart becomes about a third of the visual tokens, with no loss of meaning."""
    from PIL import Image
    image = Image.open(io.BytesIO(data))
    image.seek(0)
    image = image.convert("RGB")
    image.thumbnail((config.VISION_MAX_SIDE, config.VISION_MAX_SIDE))  # keeps the aspect ratio
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()


def describe_image(data):
    """Returns (description, seconds), or (None, reason) if no description was made."""
    if not config.VISION_ENABLED:
        return None, "vision disabled"
    if not worth_describing(data):
        return None, "too small to describe"
    started = time.perf_counter()
    try:
        response = ollama.chat(
            model=config.VISION_MODEL,
            messages=[{"role": "user", "content": PROMPT, "images": [prepare_image(data)]}],
            options={"temperature": 0},
        )
    except Exception as error:  # e.g. the model is not downloaded: keep going without a description
        return None, f"vision model unavailable ({type(error).__name__})"
    description = (response.message.content or "").strip()
    return (description or None), time.perf_counter() - started
