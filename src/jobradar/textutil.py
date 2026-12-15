from __future__ import annotations

import html
import re

_BR = re.compile(r"<\s*(br|/p|/li|/div|p|li)\s*/?>", re.I)
_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"[ \t\r\f\v]+")


def html_to_text(raw: str) -> str:
    """Very small HTML-to-text: line breaks at block tags, strip the rest, unescape."""
    if not raw:
        return ""
    text = _BR.sub("\n", raw)
    text = _TAG.sub("", text)
    text = html.unescape(text)
    lines = [_WS.sub(" ", ln).strip() for ln in text.split("\n")]
    return "\n".join(ln for ln in lines if ln)
