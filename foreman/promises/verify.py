"""Word-for-word quote check (P5.2, FR-11).

A promise is only ever stored if its quote appears in the source message. Normalisation is
deliberately narrow: case, runs of whitespace, and curly vs straight quotes/dashes. A paraphrase
("we'll send the drawings Friday" for "we will have the revised shop drawings to you by Friday")
fails. A quote that fails is never tuned away (see docs/05 section 6).
"""

from __future__ import annotations

import re

_TRANS = str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"', "–": "-", "—": "-", " ": " "})


def normalize(s: str) -> str:
    return re.sub(r"\s+", " ", s.translate(_TRANS)).strip().lower()


def quote_in(quote: str, body: str) -> bool:
    q = normalize(quote)
    return bool(q) and q in normalize(body)
