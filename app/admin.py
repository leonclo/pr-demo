"""Under the hood, in two layers.

`inside` (any signed-in user; in the public demo, any visitor): what the search index holds, the map of the past
subjects, a search over them by meaning, and the prompt text, all read-only. It is the demo's "how this works" page.

`admin` (ADMIN_EMAILS): who drafted what, what Claude cost, and the settings in force. What can be changed from the
admin page is in app/admin_edit.py.
"""

import logging
import tomllib
from collections import defaultdict
from dataclasses import asdict
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import overrides
from app.auth import current_user
from app.config import get_settings
from app.db import get_session
from app.firm import FIRM
from app.models import Ingest, Item, LLMCall, Proposal, Subject

log = logging.getLogger(__name__)
SessionDep = Annotated[Session, Depends(get_session)]


def require_admin(user: Annotated[dict, Depends(current_user)]) -> dict:
    if not get_settings().is_admin(user.get("email")):
        raise HTTPException(403, "this page is for the people listed in ADMIN_EMAILS")
    return user


inside = APIRouter(prefix="/api/inside", dependencies=[Depends(current_user)])
router = APIRouter(prefix="/api/admin", dependencies=[Depends(require_admin)])


# --- read-only: the data and the index ----------------------------------------------------------------------------


def _index() -> dict | None:
    """How many vectors the search index holds. None when Qdrant can't be reached (the page should still load)."""
    from app.search import items, subjects

    try:
        client = items.get_qdrant()
        return {"items": client.count(items.COLLECTION).count, "past_subjects": client.count(subjects.COLLECTION).count}
    except Exception as e:
        log.warning("search index not reachable (%s)", e)
        return None


@inside.get("")
def data(session: SessionDep) -> dict:
    """What was loaded from the firm's data files, and what of it is in the search index."""
    by_kind = defaultdict(dict)
    for kind, source, n in session.execute(select(Item.kind, Item.source, func.count())
                                           .group_by(Item.kind, Item.source)):
        by_kind[kind][source] = n
    past = (select(func.count()).select_from(Subject).join(Proposal).where(Proposal.status == "historical"))
    loads = session.scalars(select(Ingest).order_by(Ingest.id.desc()).limit(5)).all()
    return {
        "items": [{"key": t.key, "label": t.label, "searchable": t.searchable, **by_kind.get(t.key, {})}
                  for t in FIRM.items],
        "categories": len(FIRM.categories),
        "past_subjects": session.scalar(past),
        "index": _index(),
        "embedding_model": f"{get_settings().embeddings_model}, {get_settings().embeddings_dim} dimensions",
        "loads": [{"at": load.at.isoformat(), "counts": load.counts} for load in loads],
    }


@inside.get("/similar")
def similar(q: Annotated[str, Query(max_length=300)], k: int = 10) -> list[dict]:
    """The past subjects closest in meaning to a free-text description: the search every draft starts with."""
    from app.search.subjects import similar_subjects

    if not q.strip():
        return []
    return [asdict(s) for s in similar_subjects(q.strip(), k=min(max(k, 1), 30))]


@inside.get("/map")
def subject_map() -> dict:
    """The past subjects laid out so that similar ones sit together: a picture of the search index."""
    from app.search import subjects

    return subjects.subject_map()


# --- admins: use and spend ----------------------------------------------------------------------------------------


@lru_cache
def llm_prices() -> dict[str, dict]:
    """Claude's list prices per million tokens (app/llm_prices.toml), for the spend figures."""
    with open(Path(__file__).with_name("llm_prices.toml"), "rb") as f:
        return tomllib.load(f)


def call_cost(model: str, input_tokens: int, output_tokens: int, cache_read_tokens: int) -> float | None:
    """Dollars for these tokens at the listed price of `model` (or of the listed model its id starts with); None
    when the model has no listed price."""
    prices = llm_prices()
    key = max((k for k in prices if model == k or model.startswith(f"{k}-")), key=len, default=None)
    if key is None:
        return None
    p = prices[key]
    return (input_tokens * p["input"] + output_tokens * p["output"]
            + cache_read_tokens * p.get("cache_read", p["input"])) / 1_000_000


def _spend(session: Session) -> dict:
    month = func.to_char(func.date_trunc("month", LLMCall.created_at), "YYYY-MM")
    model = func.coalesce(LLMCall.served_by, LLMCall.model)
    tokens = [func.coalesce(func.sum(c), 0) for c in (LLMCall.input_tokens, LLMCall.output_tokens,
                                                      LLMCall.cache_read_tokens)]
    rows = session.execute(select(month, model, LLMCall.purpose, LLMCall.proposal_id, func.count(), *tokens)
                           .group_by(month, model, LLMCall.purpose, LLMCall.proposal_id)).all()
    started_by = dict(session.execute(select(Proposal.id, Proposal.created_by)
                                      .where(Proposal.id.in_({r[3] for r in rows if r[3] is not None}))).all())

    def who(proposal_id: int | None) -> str:
        if proposal_id is None:
            return "other jobs (no proposal)"
        if proposal_id not in started_by:
            return "proposals since deleted"
        return started_by[proposal_id] or "nobody recorded"

    def bucket() -> dict:
        return {"calls": 0, "input_tokens": 0, "output_tokens": 0, "cost": 0.0}

    months, purposes, people = defaultdict(bucket), defaultdict(bucket), defaultdict(bucket)
    per_proposal: dict[int, float] = defaultdict(float)
    people_proposals: dict[str, set[int]] = defaultdict(set)
    unpriced: set[str] = set()
    for m, mdl, purpose, proposal_id, calls, t_in, t_out, t_cache in rows:
        cost = call_cost(mdl, t_in, t_out, t_cache)
        if cost is None:
            unpriced.add(mdl)
        person = who(proposal_id)
        for b in (months[m], purposes[purpose], people[person]):
            b["calls"] += calls
            b["input_tokens"] += t_in + t_cache
            b["output_tokens"] += t_out
            b["cost"] += cost or 0.0
        if proposal_id is not None:
            people_proposals[person].add(proposal_id)
            per_proposal[proposal_id] += cost or 0.0

    def table(buckets: dict, key: str, order) -> list[dict]:
        return [{key: name, **b, "cost": round(b["cost"], 2)} for name, b in sorted(buckets.items(), key=order)]

    return {
        "months": table(months, "month", lambda kv: kv[0])[::-1][:12],  # newest first
        "purposes": table(purposes, "purpose", lambda kv: -kv[1]["cost"]),
        "people": [{**row, "proposals": len(people_proposals[row["who"]])}
                   for row in table(people, "who", lambda kv: -kv[1]["cost"])],
        "per_proposal": round(sum(per_proposal.values()) / len(per_proposal), 3) if per_proposal else None,
        "this_month": round(months.get(datetime.now(UTC).strftime("%Y-%m"), bucket())["cost"], 2),
        "total": round(sum(b["cost"] for b in months.values()), 2),
        "since": (first := session.scalar(select(func.min(LLMCall.created_at)))) and first.isoformat(),
        "unpriced_models": sorted(unpriced),
    }


def _proposals(session: Session) -> list[dict]:
    rows = session.execute(
        select(Proposal.created_by, func.count(), func.max(Proposal.updated_at))
        .where(Proposal.status == "draft").group_by(Proposal.created_by)
        .order_by(func.max(Proposal.updated_at).desc())).all()
    return [{"who": who, "proposals": n, "last_change": last.isoformat() if last else None} for who, n, last in rows]


def _settings() -> list[dict]:
    """The settings that change behaviour, as in force now. Secrets show only whether they are set."""
    s = get_settings()
    changed = overrides.current()

    def is_set(value) -> str:
        return "set" if value else "not set"

    rows = [
        ("APP_ENV", s.app_env, ""),
        ("FIRM_DIR", s.firm_dir, f"the firm's folder: {FIRM.name}"),
        ("GOOGLE_OAUTH_CLIENT_ID", "sign-in on" if s.auth_enabled else "sign-in off", ""),
        ("ALLOWED_EMAILS", ", ".join(sorted(s.allowed_email_set)) or "nobody", "who can sign in"),
        ("ADMIN_EMAILS", s.admin_emails or "nobody", "who can open this page"),
        ("ANTHROPIC_API_KEY", is_set(s.anthropic_api_key), ""),
        ("ANTHROPIC_MODEL", changed.get("anthropic_model", s.anthropic_model),
         "drafts and revisions" + (" (changed under Settings)" if "anthropic_model" in changed else "")),
        ("EMBEDDINGS_PROVIDER", s.embeddings_provider, s.embeddings_model),
        ("QDRANT_PREFIX", s.qdrant_prefix or "none", "prefix of the search index's collections"),
    ]
    return [{"name": name, "value": value, "note": note} for name, value, note in rows]


@router.get("")
def admin(session: SessionDep) -> dict:
    return {"proposals": _proposals(session), "spend": _spend(session), "settings": _settings()}
