"""Turn the free-text location of a job board into a list of allowed regions."""
from __future__ import annotations

import re

_ANYWHERE = ("anywhere", "worldwide", "global")
_NOISE = re.compile(r"\b(fully|100%|remote|only|based|timezones?|in)\b", re.I)
# Region names that include a country, for the hard filter.
COVERS = {"india": {"india", "apac", "asia", "apj", "south asia", "asia pacific"}}


def regions(text: str) -> list[str]:
    """Empty list means unrestricted or unknown."""
    text = text or ""
    if any(w in text.lower() for w in _ANYWHERE):
        return []
    out = []
    for part in re.split(r"[,;/|•()]|\s-\s|\bor\b|\band\b", text):
        part = _NOISE.sub("", part)
        part = re.sub(r"[^A-Za-z .&-]", "", part).strip(" .-&")
        if part:
            out.append(part)
    return out


def open_to(country: str, allowed: list[str]) -> bool:
    c = country.strip().lower()
    names = COVERS.get(c, {c})
    return not allowed or any(a.strip().lower() in names for a in allowed)
