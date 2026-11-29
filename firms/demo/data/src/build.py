"""How the demo firm's data files were made. Nothing in the app runs this: it is here so the invented data can be
changed and rebuilt.

    python firms/demo/data/src/build.py

Reads, next to this script:
    catalog.toml   per category: ranked lists per item type, plus typical win themes (`highlights`) and typical
                   clarifications, which the firm keeps in no catalog
    history.toml   the past bids, each listing only what was specific to it
Writes, one folder up, the two files the app loads (see app/ingest.py for their format):
    catalog.toml   the lists of the item types that have a catalog
    history.jsonl  the past bids in full: what was specific to each, then items from its categories' lists, mostly
                   from the top, the way an estimator lifts most of a bid from the firm's standard lists
The same input always gives the same output.
"""

import json
import random
import re
import tomllib
from pathlib import Path

SRC = Path(__file__).resolve().parent
FIRM = SRC.parent.parent

# items a past bid takes from its (first, second) category's list, per item type
PICKS = {"scope": (6, 3), "equipment": (3, 2), "clarification": (5, 3), "reference": (3, 2), "credential": (4, 2),
         "task": (5, 3)}
YEAR = re.compile(r"\((\d{4})\)\s*$")  # a reference project ends with the year it was finished


def _toml(path: Path) -> dict:
    with open(path, "rb") as f:
        return tomllib.load(f)


def _pick(rng: random.Random, ranked: list[str], n: int, have: list[str], by: int) -> list[str]:
    """n entries from near the top of a ranked list, kept in the list's order. A bid cites projects finished before
    it was written: entries ending in the year `by` or a later one are left out."""
    rest = [x for x in ranked if x not in have and not ((m := YEAR.search(x)) and int(m.group(1)) >= by)]
    window = rest[: n + 3]
    chosen = set(rng.sample(window, min(n, len(window))))
    return [x for x in rest if x in chosen]


def main() -> None:
    profile = _toml(FIRM / "profile.toml")
    catalog, bids = _toml(SRC / "catalog.toml"), _toml(SRC / "history.toml")["bid"]
    searchable = [t["key"] for t in profile["item"] if t.get("searchable")]
    sections = {p["kind"]: p["sections"] for p in profile["part"]}
    opener = profile["highlights"].get("opener")

    lines = ["# The demo firm's catalog: one table per category, one ranked list per item type (the top of a list",
             "# is what the firm reaches for first). Made by src/build.py from src/catalog.toml; all of it invented,",
             "# except the names of manufacturers and industry credentials."]
    for slug, lists in catalog.items():
        lines += ["", f"[{slug}]"]
        lines += [f"{key} = {json.dumps(lists[key], ensure_ascii=False)}" for key in searchable if lists.get(key)]
    (FIRM / "data" / "catalog.toml").write_text("\n".join(lines) + "\n", encoding="utf-8")

    out = []
    for i, bid in enumerate(bids):
        rng = random.Random(f"{bid['title']}|{i}")
        categories = bid["categories"]
        typical = catalog.get(categories[0], {}).get("highlights", [])[:1]
        highlights = list(dict.fromkeys([*([opener] if opener else []), *typical, *bid.get("highlights", [])]))
        parts = []
        for kind in bid["parts"]:
            filled = {}
            for key in sections[kind]:
                entries = list(bid.get(key, []))
                for n, slug in zip(PICKS[key], categories, strict=False):
                    entries += _pick(rng, catalog.get(slug, {}).get(key, []), n, entries, bid["year"])
                if entries:
                    filled[key] = list(dict.fromkeys(entries))
            parts.append({"kind": kind, "sections": filled})
        subject = {"title": bid["title"], "summary": bid["summary"], "categories": categories,
                   "details": {"facility": bid["facility"]} if bid.get("facility") else {},
                   "highlights": highlights, "parts": parts}
        out.append({"client": bid["client"], "year": bid["year"], "subjects": [subject]})
    with open(FIRM / "data" / "history.jsonl", "w", encoding="utf-8", newline="\n") as f:
        f.writelines(json.dumps(p, ensure_ascii=False) + "\n" for p in out)
    print(f"{len(catalog)} categories, {len(out)} past bids -> data/catalog.toml, data/history.jsonl")


if __name__ == "__main__":
    main()
