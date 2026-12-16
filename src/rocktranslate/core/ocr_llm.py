"""
RockTranslate — OCR with the user's AI key (vision models)

A scanned page, rendered to an image by the viewer, is read by a vision
model of a provider the user already has a key for: each printed line with
its text and its box. Nothing to install: the page goes through the same
LiteLLM route as the translation, and its tokens and cost are recorded the
same way.

Boxes come back as [ymin, xmin, ymax, xmax] on a 0-1000 grid (the format
Gemini is trained on, which other providers follow well) and are turned
into page fractions (x, y, width, height) for ocr.add_text_layer.

Path: src/rocktranslate/core/ocr_llm.py
Author: RockTranslate Contributors
License: MIT License
"""

import base64
import os
from typing import Any, Dict, List, Optional, Tuple

from loguru import logger

from .llm_client import LLMClient, litellm
from .ocr import lines_from_json

# Providers able to read a page image, in order of preference after the
# active provider: (provider name in the settings, env variable, model).
VISION_ROUTES: Tuple[Tuple[str, str, str], ...] = (
    ("Google Gemini", "GEMINI_API_KEY", "gemini/gemini-3.5-flash"),
    ("OpenAI", "OPENAI_API_KEY", "openai/gpt-5-mini"),
    ("Anthropic", "ANTHROPIC_API_KEY", "anthropic/claude-5-haiku"),
    ("Mistral AI", "MISTRAL_API_KEY", "mistral/pixtral-large-latest"),
)

# A dense two-column page holds about 150 lines of about 25 tokens
MAX_OUTPUT_TOKENS = 16000

PROMPT = (
    "This image is one page of a scanned document. Transcribe every line of text printed on it, "
    "exactly as printed, in reading order (a column from top to bottom before the next column). "
    "One item per printed line: never merge two lines, never split one, do not correct spelling, "
    "keep hyphens at line ends. Include titles, running heads, page numbers, captions, footnotes "
    "and the text of table cells (one item per line of a cell). Skip pictures without text.\n"
    "For each line give its bounding box as [ymin, xmin, ymax, xmax], integers from 0 to 1000 "
    "relative to the image height and width, tight around the letters of that line.\n"
    'Answer with JSON only: {"lines": [{"text": "...", "box_2d": [ymin, xmin, ymax, xmax]}]}'
)


def vision_route(keys: Dict[str, str], active_provider: Optional[str] = None) -> Optional[Tuple[str, str, str]]:
    """(provider, model, key) of the first provider with a key, the active one first; None if none."""
    routes = sorted(VISION_ROUTES, key=lambda r: 0 if r[0] == active_provider else 1)
    for provider, env_name, model in routes:
        key = ((keys or {}).get(provider) or os.environ.get(env_name) or "").strip()
        if key:
            return provider, model, key
    return None


def boxes_to_lines(items: Any) -> List[Dict[str, Any]]:
    """The model's lines ({"text", "box_2d": [ymin, xmin, ymax, xmax] in 0-1000}) as page fractions."""
    if isinstance(items, dict):
        items = items.get("lines") or []
    converted = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        box = item.get("box_2d") or item.get("box")
        try:
            ymin, xmin, ymax, xmax = (float(v) for v in box)
        except (TypeError, ValueError):
            continue
        # Some models swap the corners: keep the box, whatever its order
        x0, x1 = sorted((xmin, xmax))
        y0, y1 = sorted((ymin, ymax))
        converted.append({"text": item.get("text"),
                          "box": [x0 / 1000.0, y0 / 1000.0, (x1 - x0) / 1000.0, (y1 - y0) / 1000.0]})
    return lines_from_json(converted)


def read_page(image: bytes, client: LLMClient, mime: str = "image/png") -> List[Dict[str, Any]]:
    """
    The lines of one page image read by `client`'s model (a vision model).
    Tokens and cost go to client.usage. Raises on a provider error.
    """
    from .assist import _base_kwargs, _completion, _json_from

    data_url = f"data:{mime};base64,{base64.b64encode(image).decode('ascii')}"
    messages = [{"role": "user", "content": [
        {"type": "text", "text": PROMPT},
        {"type": "image_url", "image_url": {"url": data_url}},
    ]}]
    kwargs = _base_kwargs(client, messages, MAX_OUTPUT_TOKENS, 0.0)  # type: ignore[arg-type]
    kwargs["timeout"] = 300
    response = _completion(kwargs)
    client._record_usage(response, client.model)
    raw = response.choices[0].message.content or ""
    try:
        lines = boxes_to_lines(_json_from(raw))
    except ValueError:
        logger.warning(f"OCR answer is not JSON ({len(raw)} chars)")
        lines = []
    logger.info(f"OCR: {len(lines)} lines read by {client.model}")
    return lines

