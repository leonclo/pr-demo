"""Drafting, step 2: a pool of candidates per item type, each with where it comes from.

Candidates come in two tiers:
- "catalog": the firm's catalog items in the subject's categories, ranked by relevance to this brief, then by
  their rank in the firm's list ("in your catalog: K-12 schools");
- "history": items of past proposals (the similar past subjects': "used for <title> (<client>, <year>)"; a
  category's staples: "used in 41% of K-12 schools proposals"), catalog items filed elsewhere and the catalog's
  cross-category staples, weighted by the year they were last used.
An item type's `mode` decides the order: catalog_first puts the catalog tier first; peers ranks both together.
An item type with no catalog (not searchable) has only the history tier.

Relevance is rank fusion over several searches (the brief, and each phrase Claude read out of it), raised by the
evidence of past proposals.
"""

from collections import defaultdict

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.draft.extraction import predicted_categories
from app.draft.history import Neighbor, category_staples
from app.firm import FIRM
from app.models import Category, Item, ItemCategory, Part, PartItem, Proposal
from app.search.items import encode_queries, search_many
from app.text import near_duplicate

CATALOG_POOL = 150  # catalog tier: in-category items per item type
RRF_K = 60
STAPLE_MIN_CATEGORIES = 4  # a catalog item filed under this many categories is a staple everywhere
# ranking bonuses (a fusion score is about 0.016 per hit) for the evidence of past proposals
NEIGHBOR_BONUS = 0.02  # per similar past subject that used the item, weighted by its rank
CATEGORY_SHARE_BONUS = 0.05  # times the share of the category's past subjects that used it
# history tier: weight by the year an item was last used
RECENCY_WEIGHTS = [(2024, 1.0), (2022, 0.75)]
RECENCY_OLD = 0.5
RECENCY_NEVER = 0.6  # e.g. catalog items of other categories that no past proposal used


def build_queries(subject_text: str, extraction: dict) -> list[str]:
    queries = [subject_text[:2000]]
    for key in ("themes", "priorities", "suggested_highlights"):
        queries += [q for q in extraction.get(key, []) if q.strip()]
    return list(dict.fromkeys(queries))


def _recency(year: int | None) -> float:
    if year is None:
        return RECENCY_NEVER
    return next((weight for y, weight in RECENCY_WEIGHTS if year >= y), RECENCY_OLD)


def _past_use(session: Session, ids: list[int], exclude: set[int], aggregate, *where):
    """item id -> an aggregate over the past proposals that used it (the draft's own proposal excluded)."""
    if not ids:
        return {}
    q = (select(PartItem.item_id, aggregate).join(Part, Part.id == PartItem.part_id)
         .join(Proposal, Proposal.id == Part.proposal_id)
         .where(Proposal.status == "historical", PartItem.item_id.in_(ids), *where).group_by(PartItem.item_id))
    if exclude:
        q = q.where(Proposal.id.not_in(exclude))
    return {item_id: value for item_id, value in session.execute(q) if value}


def _provenance(item: Item, tier: str, categories: list[str], ctx: dict) -> str:
    listed = sorted({link.category.slug for link in item.category_links})
    names = FIRM.category_name
    out = []
    if tier == "catalog":
        out.append("in your catalog: " + ", ".join(names(c) for c in listed if c in categories))
    elif listed:
        out.append("in your catalog under " + ", ".join(names(c) for c in listed))
    if item.id in ctx["used_for"]:
        labels = [label for _, label in ctx["used_for"][item.id]]
        out.append("used for " + "; ".join(labels[:3]) + (f" +{len(labels) - 3} more" if len(labels) > 3 else ""))
    if item.id in ctx["staple_share"]:
        share, category = ctx["staple_share"][item.id]
        out.append(f"used in {share:.0%} of {names(category)} proposals")
    elif ctx["recent"].get(item.id) and item.id not in ctx["used_for"]:
        n = ctx["recent"][item.id]
        out.append(f"used in {n} proposal{'s' if n > 1 else ''} since {FIRM.recent_from}")
    if tier == "history":
        if item.id in ctx["last_used"] and not ctx["recent"].get(item.id):
            out.append(f"last used {ctx['last_used'][item.id]}")
        if item.id in ctx["catalog_staples"]:
            out.append(f"staple: in {ctx['catalog_staples'][item.id]} of your catalog's categories")
        elif item.id in ctx["matched_by"] and item.id not in ctx["used_for"]:
            out.append(f"matches '{ctx['matched_by'][item.id][:60]}'")
    return "; ".join(out)


def _collapse_near(pool: list[dict], mode: str) -> list[dict]:
    """Keep the best-ranked of each near-duplicate group; the catalog's spelling wins."""
    out: list[dict] = []
    for c in pool:
        j = next((j for j, kept in enumerate(out) if near_duplicate(c["text"], kept["text"], mode)), None)
        if j is None:
            out.append(c)
        elif c["source"] == "catalog" and out[j]["source"] != "catalog":
            out[j] = {**c, "provenance": "; ".join(x for x in (c["provenance"], f"also listed as {out[j]['text']}")
                                                   if x)}
    return out


def retrieve(session: Session, subject_text: str, extraction: dict, neighbors: list[Neighbor],
             exclude_proposal_ids: set[int]) -> dict[str, list[dict]]:
    categories = predicted_categories(extraction)
    queries = build_queries(subject_text, extraction)
    vectors = encode_queries(queries)
    staples = category_staples(session, categories)

    pools: dict[str, list[dict]] = {}
    for item_type in FIRM.items:
        kind = item_type.key
        score: dict[int, float] = defaultdict(float)
        matched_by: dict[int, str] = {}
        in_category: dict[int, int] = {}  # catalog items in the subject's categories -> best rank
        catalog_staples: dict[int, int] = {}
        if item_type.searchable:
            for query, hits in zip(queries, search_many(kind, vectors, categories=categories, k=40), strict=True):
                for rank, hit in enumerate(hits):
                    score[hit.item_id] += 1 / (RRF_K + rank)
                    matched_by.setdefault(hit.item_id, query)
            in_category = dict(session.execute(
                select(Item.id, func.min(ItemCategory.position))
                .join(ItemCategory, ItemCategory.item_id == Item.id)
                .join(Category, Category.id == ItemCategory.category_id)
                .where(Item.kind == kind, Category.slug.in_(categories)).group_by(Item.id)).all())
            n_categories = func.count(ItemCategory.category_id)
            catalog_staples = dict(session.execute(
                select(Item.id, n_categories).join(ItemCategory, ItemCategory.item_id == Item.id)
                .where(Item.kind == kind).group_by(Item.id).having(n_categories >= STAPLE_MIN_CATEGORIES)
                .order_by(n_categories.desc(), Item.id).limit(item_type.staples)).all())

        # the evidence of past proposals raises relevance in both tiers
        used_for: dict[int, list[tuple[int, str]]] = defaultdict(list)
        for rank, n in enumerate(neighbors):
            for item_id in {x["id"] for x in n.items(kind)}:
                used_for[item_id].append((rank, n.label))
        staple_share = {i: (share, c) for i, share, c in staples.get(kind, [])}
        for item_id, uses in used_for.items():
            score[item_id] += sum(NEIGHBOR_BONUS / (1 + rank / 4) for rank, _ in uses)
        for item_id, (share, _) in staple_share.items():
            score[item_id] += CATEGORY_SHARE_BONUS * share

        tier1 = sorted(in_category, key=lambda i: (-score.get(i, 0.0), in_category[i]))[:CATALOG_POOL]
        rest = [i for i in dict.fromkeys([*score, *catalog_staples, *used_for, *staple_share]) if i not in in_category]
        last_used = _past_use(session, rest, exclude_proposal_ids, func.max(Proposal.year))
        weighted = {i: (score.get(i, 0.0) + 1e-6) * _recency(last_used.get(i)) for i in rest}
        tier2 = sorted(rest, key=lambda i: -weighted[i])[: item_type.pool_size]
        if item_type.mode == "peers":  # catalog items and past proposals' items ranked together
            peer = {**{i: score.get(i, 0.0) for i in tier1}, **{i: weighted[i] for i in tier2}}
            ranked = sorted(peer, key=lambda i: (-peer[i], in_category.get(i, 9999)))
        else:
            ranked = [*tier1, *tier2]

        items = {it.id: it for it in session.scalars(
            select(Item).where(Item.id.in_(ranked))
            .options(selectinload(Item.category_links).selectinload(ItemCategory.category)))}
        ctx = {"used_for": used_for, "staple_share": staple_share, "last_used": last_used,
               "recent": _past_use(session, ranked, exclude_proposal_ids, func.count(func.distinct(Proposal.id)),
                                   Proposal.year >= FIRM.recent_from),
               "catalog_staples": catalog_staples, "matched_by": matched_by}
        pool = []
        for item_id in ranked:
            if item_id not in items:  # the index named an item the database no longer has
                continue
            item = items[item_id]
            tier = "catalog" if item_id in in_category else "history"
            pool.append({"id": item_id, "text": item.text, "source": item.source, "tier": tier,
                         "provenance": _provenance(item, tier, categories, ctx),
                         "score": round(score.get(item_id, 0.0), 4), "similar": item_id in used_for})
        pools[kind] = _collapse_near(pool, item_type.near_dupes) if item_type.near_dupes else pool
    return pools
