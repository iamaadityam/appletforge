"""Tolerant JSON extraction.

Hosted Claude with structured outputs always returns clean JSON, but small
local models often wrap it in prose or Markdown fences. This keeps both
paths working behind the same interface.
"""

from __future__ import annotations

import json
import re
from typing import Any

_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)


def extract_json(text: str) -> Any:
    text = text.strip()
    if not text:
        raise ValueError("empty response")
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    for block in _FENCE.findall(text):
        try:
            return json.loads(block.strip())
        except json.JSONDecodeError:
            continue

    decoder = json.JSONDecoder()
    for opener in ("{", "["):
        idx = text.find(opener)
        while idx != -1:
            try:
                obj, _ = decoder.raw_decode(text[idx:])
                return obj
            except json.JSONDecodeError:
                idx = text.find(opener, idx + 1)
    raise ValueError("no JSON object found in model output")
