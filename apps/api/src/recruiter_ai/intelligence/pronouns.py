"""F-25: nobody's pronouns are guessed from a name or a resume.

Model-written text is made neutral before it is stored or shown. Quoted words
belong to whoever wrote them and are left alone. This is a backstop for short
notes, not a grammar engine: a later verb in the same sentence may keep its
"s", which is a smaller fault than misgendering someone.
"""

from __future__ import annotations

import re

_QUOTED = re.compile(r'("[^"]*"|“[^”]*”)')
_IRREGULAR = {
    "is": "are", "was": "were", "has": "have", "does": "do", "isn't": "aren't", "wasn't": "weren't",
    "hasn't": "haven't", "doesn't": "don't", "isn’t": "aren’t", "wasn’t": "weren’t", "hasn’t": "haven’t",
    "doesn’t": "don’t", "focuses": "focus",
}
_ADVERB = r"(?:also|always|never|only|still|then|now|just|often|sometimes|perhaps|clearly|\w+ly)"
_SUBJECT = re.compile(
    rf"\b(?P<he>[Hh]e|[Ss]he)(?:/s?he| or s?he)?\b(?:(?P<s>['’]s)\b)?(?P<adv>(?:\s+{_ADVERB}\b)*)(?:(?P<gap>\s+)(?P<verb>[A-Za-z]+n['’]t|[A-Za-z]+))?")
# After "she's": a past participle means "has", anything else means "is".
_PARTICIPLE = re.compile(r"(?:ed|been|had|done|led|built|run|made|held|grown|taken|given|written|seen|shown|kept|won|spent|set)$")
_AFTER_OBJECT = (r"(?=\s*(?:$|[.,;:!?)\]—–-])|\s+(?:and|or|but|about|to|for|from|in|on|at|as|by|with|if|when|while|because|"
                 r"that|what|how|why|whether|is|was|has|again|directly|today|tomorrow|next|before|after)\b)")


def _verb(word: str) -> str:
    low = word.lower()
    if low in _IRREGULAR:
        return _IRREGULAR[low]
    if not low.endswith("s") or low.endswith(("ss", "us", "is")):
        return word
    if low.endswith("ies") and len(low) > 4:
        return word[:-3] + "y"
    if re.search(r"(?:ss|sh|ch|x|zz|o)es$", low):
        return word[:-2]
    return word[:-1]


def _case(like: str, word: str) -> str:
    return word.capitalize() if like[0].isupper() else word


def _subject(m: re.Match[str]) -> str:
    verb, adverbs = m["verb"] or "", m["adv"] or ""
    they = _case(m["he"], "they")
    if m["s"]:
        they += m["s"][0] + ("ve" if _PARTICIPLE.search(verb.lower()) else "re")
    else:
        verb = _verb(verb)
    return f"{they}{adverbs}{m['gap'] or ''}{verb}"


def _plain(text: str) -> str:
    text = re.sub(r"\b([Hh]is|[Hh]er)(?:/(?:his|hers?)| or (?:his|hers?))\b", lambda m: _case(m[1], "their"), text)
    text = re.sub(r"\b([Hh]im|[Hh]er)(?:/(?:him|her)| or (?:him|her))\b", lambda m: _case(m[1], "them"), text)
    text = _SUBJECT.sub(_subject, text)
    text = re.sub(r"\b([Hh]imself|[Hh]erself)\b", lambda m: _case(m[1], "themselves"), text)
    text = re.sub(r"\b([Hh]im)\b", lambda m: _case(m[1], "them"), text)
    text = re.sub(r"\b([Hh]ers)\b", lambda m: _case(m[1], "theirs"), text)
    text = re.sub(r"\b([Hh]is)\b(?=\s*(?:$|[.,;:!?)\]]))", lambda m: _case(m[1], "theirs"), text)
    text = re.sub(r"\b([Hh]er)\b" + _AFTER_OBJECT, lambda m: _case(m[1], "them"), text)
    return re.sub(r"\b([Hh]is|[Hh]er)\b", lambda m: _case(m[1], "their"), text)


def neutral(text: str | None) -> str | None:
    if not text:
        return text
    return "".join(part if i % 2 else _plain(part) for i, part in enumerate(_QUOTED.split(text)))
