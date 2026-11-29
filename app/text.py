"""Text keys: how two spellings of an item are told to be the same, or nearly the same."""

import re
import unicodedata

FILLER = {"and", "or", "the", "of", "a", "an", "for", "to", "in", "with", "on", "all", "s"}


def normalize_text(text: str) -> str:
    """An item's identity: lowercase, unicode-folded, punctuation-light. "Owner Training." = "owner training"."""
    s = unicodedata.normalize("NFKC", text).lower()
    s = s.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    s = re.sub(r"[^\w\s&+']", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _tokens(text: str) -> list[str]:
    """Content words: "&" is "and", filler words are dropped, a plural "s" is dropped."""
    words = normalize_text(text.replace("&", " and ").replace("+", " ")).replace("'", " ").split()
    return [w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w for w in words if w not in FILLER]


def near_duplicate(a: str, b: str, mode: str) -> bool:
    """One of the two is enough in a draft. "unordered": the same content words in any order ("rooftop unit
    replacement" / "replacement of rooftop units"); "ordered": the same words in the same order."""
    ta, tb = _tokens(a), _tokens(b)
    if not ta:
        return False
    return ta == tb if mode == "ordered" else sorted(ta) == sorted(tb)


def drop_near(items: list, mode: str, text=lambda it: it.text) -> list:
    """The first of any near-duplicate pair stays."""
    out: list = []
    for it in items:
        if not any(near_duplicate(text(it), text(k), mode) for k in out):
            out.append(it)
    return out
