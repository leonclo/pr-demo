"""Demo-only routes (404 unless DEMO_MODE): the password or bot check, the visitor's limits and their list of drafts."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import current_user
from app.config import get_settings
from app.db import get_session
from app.demo import visitors

SessionDep = Annotated[Session, Depends(get_session)]


def demo_only() -> None:
    if not get_settings().demo_mode:
        raise HTTPException(404, "not found")


router = APIRouter(dependencies=[Depends(demo_only)])


class UnlockIn(BaseModel):
    password: str = Field(max_length=300)


@router.post("/auth/demo/unlock")
def unlock(body: UnlockIn, request: Request) -> dict:
    if not visitors.unlock(request, body.password):
        raise HTTPException(403, "wrong password")
    return {"ok": True}


class ChallengeIn(BaseModel):
    token: str = Field(max_length=2048)  # Cloudflare's limit


@router.post("/auth/demo/challenge")
def challenge(body: ChallengeIn, request: Request) -> dict:
    visitors.pass_challenge(request, body.token)
    return {"ok": True}


@router.get("/api/demo/status", dependencies=[Depends(current_user)])
def status(request: Request, session: SessionDep) -> dict:
    s = get_settings()
    return {"drafts_left": min(visitors.visitor_left(request),
                               max(0, s.demo_daily_drafts - visitors.drafts_today(session))),
            "drafts_per_visitor": s.demo_visitor_drafts, "retention_hours": s.demo_retention_hours}


@router.get("/api/demo/starter", dependencies=[Depends(current_user)])
def starter() -> dict:
    """The brief that pre-fills the home page form."""
    from app.demo import samples

    return samples.starter()


@router.get("/api/demo/drafts", dependencies=[Depends(current_user)])
def drafts(request: Request, session: SessionDep) -> list[dict]:
    """The visitor's proposals, newest first; their copies of the sample drafts are made on the first call."""
    from app.draft.service import load_proposal

    visitors.ensure_samples(request, session)
    out = []
    for pid in reversed(visitors.mine(request)):
        p = load_proposal(session, pid)
        if p is None or not p.subjects:  # deleted by the clean-up
            continue
        s = p.subjects[0]
        out.append({"id": p.id, "title": s.title, "client": p.client, "summary": s.summary,
                    "more": len(p.subjects) - 1, "sample": bool((p.draft or {}).get("sample")),
                    "drafted": bool(p.parts), "created_at": p.created_at.isoformat()})
    return out
