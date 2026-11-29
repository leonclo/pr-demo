"""What the past proposals contribute to a draft.

- neighbors: the most similar past subjects, with what their proposals had;
- category staples: items a large share of a category's recent past subjects used ("in 41% of K-12 proposals");
- highlight candidates: the highlights of the nearest past subjects, offered to Claude as "#L<n>" picks.
"""

from dataclasses import dataclass

from rapidfuzz import fuzz
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.firm import FIRM
from app.models import Part, PartItem, Proposal, Subject
from app.search.subjects import SimilarSubject, similar_subjects, subject_content
from app.text import normalize_text

NEIGHBORS = 8  # candidate pools draw on this many similar past subjects
EXAMPLES = 3  # the nearest few are shown to Claude as examples of the house style
STAPLE_MIN_SHARE = 0.2
STAPLE_MIN_SUBJECTS = 5  # a category needs this many recent past subjects before it has staples
STAPLES_PER_SECTION = 25


@dataclass
class Neighbor:
    subject: SimilarSubject
    content: dict  # subject_content(): {"highlights": [...], "parts": [{"kind", "label", "sections": {...}}]}

    @property
    def label(self) -> str:
        return self.subject.label

    def items(self, section: str) -> list[dict]:
        return [x for part in self.content["parts"] for x in part["sections"].get(section, [])]


def find_neighbors(session: Session, query: str, categories: list[str], exclude_proposal_ids: set[int],
                   k: int = NEIGHBORS) -> list[Neighbor]:
    """The nearest past subjects, those sharing a category first; the same subject under two spellings counts once."""
    found, titles = [], []
    for s in similar_subjects(query, k=k + 6, exclude_proposal_ids=exclude_proposal_ids, categories=categories):
        title = normalize_text(s.title)
        if any(fuzz.token_set_ratio(title, x) >= 90 for x in titles):
            continue
        titles.append(title)
        found.append(s)
    return [Neighbor(s, subject_content(session, s.subject_id)) for s in found[:k]]


def category_staples(session: Session, categories: list[str]) -> dict[str, list[tuple[int, float, str]]]:
    """Per section: (item id, share, category) for items used by at least STAPLE_MIN_SHARE of a category's past
    subjects from the firm's `recent_from` year on."""
    best: dict[str, dict[int, tuple[float, str]]] = {}
    for category in categories:
        subjects = (select(Subject.id).join(Proposal, Proposal.id == Subject.proposal_id)
                    .where(Proposal.status == "historical", Proposal.year >= FIRM.recent_from,
                           Subject.categories.contains([category])))
        n_subjects = session.scalar(select(func.count()).select_from(subjects.subquery()))
        if not n_subjects or n_subjects < STAPLE_MIN_SUBJECTS:
            continue
        n_used = func.count(func.distinct(Part.subject_id))
        rows = session.execute(
            select(PartItem.section, PartItem.item_id, n_used).join(Part, Part.id == PartItem.part_id)
            .where(Part.subject_id.in_(subjects))
            .group_by(PartItem.section, PartItem.item_id).having(n_used >= STAPLE_MIN_SHARE * n_subjects))
        for section, item_id, n in rows:
            share = n / n_subjects
            if share > best.setdefault(section, {}).get(item_id, (0.0, ""))[0]:
                best[section][item_id] = (share, category)
    return {section: sorted(((i, share, c) for i, (share, c) in d.items()), key=lambda x: -x[1])[:STAPLES_PER_SECTION]
            for section, d in best.items()}


def highlight_candidates(neighbors: list[Neighbor], k: int = 5) -> list[dict]:
    """The highlights of the k nearest past subjects as "#L<n>" picks, most shared first (the firm's fixed opener
    is not one of them)."""
    opener = normalize_text(FIRM.highlights.opener)
    by_text: dict[str, dict] = {}
    for n in neighbors[:k]:
        for bullet in n.content["highlights"]:
            key = normalize_text(bullet)
            if not key or key == opener:
                continue
            c = by_text.setdefault(key, {"text": bullet, "used_for": []})
            if n.label not in c["used_for"]:
                c["used_for"].append(n.label)
    ranked = sorted(by_text.values(), key=lambda c: -len(c["used_for"]))
    return [{"id": f"L{i}", "text": c["text"], "provenance": "used for " + "; ".join(c["used_for"][:3])}
            for i, c in enumerate(ranked, start=1)]
