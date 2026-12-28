"""One city, several names. A search for either finds people who wrote the other."""

from __future__ import annotations

import re

_SAME = (
    ("bangalore", "bengaluru"), ("bombay", "mumbai"), ("madras", "chennai"), ("calcutta", "kolkata"), ("gurgaon", "gurugram"),
    ("poona", "pune"), ("trivandrum", "thiruvananthapuram"), ("cochin", "kochi"), ("mysore", "mysuru"), ("mangalore", "mangaluru"),
    ("baroda", "vadodara"), ("vizag", "visakhapatnam"), ("pondicherry", "puducherry"), ("allahabad", "prayagraj"),
    ("kiev", "kyiv"), ("saigon", "ho chi minh"), ("munich", "münchen"), ("cologne", "köln"), ("vienna", "wien"), ("new york", "nyc"),
)
_OTHER = {a: b for pair in _SAME for a, b in (pair, pair[::-1])}
_NAMED = re.compile(r"(?<!\w)(?:" + "|".join(sorted(map(re.escape, _OTHER), key=len, reverse=True)) + r")(?!\w)", re.IGNORECASE)


def other_name(city: str) -> str | None:
    return _OTHER.get(" ".join(city.split()).lower())


def spellings(text: str) -> list[str]:
    """The words as given, then with each city in them by its other name."""
    out = [text]
    for m in _NAMED.finditer(text):
        out += [t for t in [_NAMED.sub(lambda n, at=m.start(): _OTHER[n.group().lower()] if n.start() == at else n.group(), text)] if t not in out]
    if len(out) > 2:  # two cities named: also both by their other names
        out.append(_NAMED.sub(lambda n: _OTHER[n.group().lower()], text))
    return out
