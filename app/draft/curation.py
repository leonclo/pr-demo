"""Drafting, step 3: Claude picks. It sees the brief, what was read into it and the candidate pools, and answers
with the highlights and one ordered list per item type.

In a list, "#<id>" picks a candidate; any other string is a new item of Claude's own (kept, and marked as such in
the app). All wording comes from the firm's prompts.toml and house_rules.md; this module only assembles it.
"""

import json
import re
from string import Template

from pydantic import Field, create_model

from app.draft.extraction import predicted_categories
from app.draft.history import Neighbor
from app.firm import FIRM
from app.llm import structured
from app.prompts import render, text

# Claude's structured answer: the highlights, then one ordered list per item type (profile.toml)
Curation = create_model(
    "Curation",
    highlights=(list[str], Field(description=FIRM.highlights.description)),
    **{t.key: (list[str], Field(description=t.description)) for t in FIRM.items},
)


def _and(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def sourcing_rules() -> str:
    """One rule per sourcing mode in use, naming its item types (profile.toml `mode`)."""
    by_mode = {mode: [t.plural for t in FIRM.items if t.searchable and t.mode == mode]
               for mode in ("catalog_first", "peers")}
    return "\n".join(render(f"curation.{mode}", types=_and(types)) for mode, types in by_mode.items() if types)


def house_rules() -> str:
    """house_rules.md with the profile's numbers filled in: $<item type> targets and the highlights' counts."""
    rules = re.sub(r"<!--.*?-->\s*", "", text("house_rules"), flags=re.S)
    h = FIRM.highlights
    return Template(rules).safe_substitute(
        highlights_total=h.target, highlights_opener=h.opener, highlights_rest=h.target - bool(h.opener),
        **{t.key: t.target for t in FIRM.items})


def _pool_block(pools: dict[str, list[dict]]) -> str:
    out = []
    for item_type in FIRM.items:
        pool = pools.get(item_type.key)
        if not pool:
            continue
        out.append(render("curation.pool_heading", name=item_type.label.upper()))
        if item_type.searchable and item_type.mode == "catalog_first":
            groups = [(text("curation.pool_catalog"), [c for c in pool if c["tier"] == "catalog"]),
                      (text("curation.pool_other"), [c for c in pool if c["tier"] != "catalog"])]
        else:  # one list ranked by relevance; each candidate's label says where it comes from
            groups = [("", pool)]
        for title, candidates in groups:
            if not candidates:
                continue
            if title:
                out.append(f"### {title}")
            out += [f"#{c['id']} {c['text']}" + (f"  [{c['provenance']}]" if c["provenance"] else "")
                    for c in candidates]
    return "\n".join(out)


def _examples_block(neighbors: list[Neighbor]) -> str:
    """The house style by example: the highlights and one item type's list of the nearest past subjects."""
    kind = text("curation.settings.examples_type")
    out = [text("curation.examples_heading")]
    for n in neighbors:
        out.append(render("curation.example", label=n.label, highlights=" | ".join(n.content["highlights"]),
                          examples="; ".join(x["text"] for x in n.items(kind))))
    return "\n".join(out)


def curate(subject_text: str, extraction: dict, pools: dict[str, list[dict]], parts: list[str], proposal_id: int,
           neighbors: list[Neighbor], highlight_pool: list[dict], client_requests: str | None = None,
           instructions: str | None = None, current: str | None = None) -> Curation:
    opened = predicted_categories(extraction)  # categories under the confidence bar are not shown
    shown = {**extraction, "categories": [c for c in extraction.get("categories", []) if c["slug"] in opened]}
    user = [render("curation.subject", subject=subject_text),
            render("curation.analysis", analysis=json.dumps(shown, ensure_ascii=False)), _pool_block(pools)]
    if highlight_pool:
        user.append(text("curation.highlights_heading") + "\n" + "\n".join(
            f"#{c['id']} {c['text']}  [{c['provenance']}]" for c in highlight_pool))
    if neighbors:
        user.append(_examples_block(neighbors))
    notes = text("curation").get("part_notes", {})
    user += [notes[kind] for kind in dict.fromkeys(parts) if kind in notes]
    labels = [p.label for kind in parts if (p := FIRM.part(kind))]
    user.append(render("curation.parts", parts=", ".join(labels)))
    if client_requests and client_requests.strip():  # what the client asked for: rules, not background
        user.append(render("curation.client_requests", requests=client_requests.strip()))
    if instructions:
        user.append(render("curation.current_draft", current=current or "(empty)"))
        user.append(render("curation.revision", instructions=instructions))
    system = render("curation.system", house_rules=house_rules(), sourcing_rules=sourcing_rules())
    return structured("curate", system, "\n\n".join(user), Curation, proposal_id=proposal_id, effort="medium")
