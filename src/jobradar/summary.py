"""A short description of a posting, picked from its own text (no model, no network).

Postings open with company boilerplate, so sentences are scored: ones that say what
the person will do or who is wanted win over "about us" text.
"""
from __future__ import annotations

import re

_CUES = (
    "you will", "you'll", "we are looking for", "we're looking for", "looking for a", "seeking",
    "in this role", "as a ", "as an ", "role involves", "your focus", "we are hiring", "we're hiring",
    "responsible for", "join us to", "what you will do", "the role",
)
_VERBS = ("build", "design", "develop", "analyze", "analyse", "optimize", "optimise", "lead", "own", "apply", "train", "research")
_BOILER = (
    "about us", "who we are", "welcome to", "our mission", "founded in", "headquartered", "investors",
    "equal opportunity", "is a leading", "we are a leading", "benefits", "apply now", "privacy",
    "accommodation", "we take pride", "our culture", "why join",
)
_LABEL = re.compile(r"^(position|type|location|compensation|salary|contract type|language|start date|estimated[\w ]*)\s*:", re.I)
_SYMBOLS = re.compile(r"[^\w\s.,;:!?'\"()&/+#%$€£₹\-–—’“”]")


def _sentences(text: str):
    for line in text.split("\n"):
        line = " ".join(_SYMBOLS.sub(" ", line).split()).lstrip("-–—• ")
        if line.count("|") >= 1 or _LABEL.match(line):
            continue
        yield from re.split(r"(?<=[.!?])\s+(?=[A-Z])", line)


def summarize(text: str, keywords=(), limit: int = 200) -> str:
    scored = []
    for pos, s in enumerate(_sentences(text or "")):
        if len(s) < 40 or s.endswith(("?", ":")):
            continue
        low = s.lower()
        points = 4 * any(c in low for c in _CUES)
        points += 2 * low.startswith(_VERBS)
        points += min(3, sum(k.lower() in low for k in keywords))
        points -= 5 * any(b in low for b in _BOILER)
        points -= min(pos, 30) / 20  # earlier is slightly better
        scored.append((-points, pos, s))
    if not scored:
        out = " ".join(_SYMBOLS.sub(" ", text or "").split())
    else:
        out = ""
        for neg, _, s in sorted(scored):
            if out and neg > 1:  # do not pad a good sentence with boilerplate
                break
            out = f"{out} {s}".strip()
            if len(out) >= limit * 0.7:
                break
    if len(out) <= limit:
        return out
    return out[:limit].rsplit(" ", 1)[0].rstrip(".,;:") + "…"
