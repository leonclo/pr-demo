"""Demo visitors (DEMO_MODE): anonymous sessions instead of Google sign-in.

- A visitor is a random id in the signed session cookie, created on the first request, or after the shared password
  (DEMO_PASSWORD) or the bot check (TURNSTILE_SITE_KEY + TURNSTILE_SECRET_KEY) when one is set.
- A visitor sees only the proposals in their own session (their drafts and their copies of the samples): any other
  proposal id answers 404, past proposals included.
- Claude calls are capped: DEMO_VISITOR_DRAFTS drafts + revisions per visitor per UTC day (counted in the session),
  DEMO_DAILY_DRAFTS for all visitors together (counted from llm_calls, so clearing cookies doesn't reset it).
- Visitor drafts are deleted DEMO_RETENTION_HOURS after they were created (hourly clean-up thread).
"""

import logging
import secrets
import threading
from datetime import UTC, datetime, time, timedelta

import httpx
from fastapi import HTTPException, Request
from sqlalchemy import delete, exists, func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Item, LLMCall, PartItem, Proposal

log = logging.getLogger(__name__)

VISITOR, MINE, QUOTA, SAMPLES = "demo_visitor", "demo_mine", "demo_quota", "demo_samples"
MAX_MINE = 40  # proposals remembered per visitor (the cookie stays small)
TURNSTILE_VERIFY = "https://challenges.cloudflare.com/turnstile/v0/siteverify"


def _new_visitor(request: Request) -> str:
    vid = secrets.token_hex(8)
    request.session.clear()
    request.session[VISITOR] = vid
    return vid


def visitor(request: Request) -> dict:
    """`current_user` in demo mode."""
    vid = request.session.get(VISITOR)
    if vid is None:
        s = get_settings()
        if s.demo_password:
            raise HTTPException(401, {"code": "demo_password", "message": "This demo asks for a password."})
        if s.turnstile_site_key:
            raise HTTPException(401, {"code": "demo_challenge", "message": "This demo checks for bots first.",
                                      "site_key": s.turnstile_site_key})
        vid = _new_visitor(request)
    return {"email": f"visitor-{vid}@demo", "name": "Demo visitor", "visitor": vid}


def unlock(request: Request, password: str) -> bool:
    expected = get_settings().demo_password
    if not expected or not secrets.compare_digest(password.encode(), expected.encode()):
        return False  # with no password set, this route must not open a session past the bot check
    if request.session.get(VISITOR) is None:
        _new_visitor(request)
    return True


def pass_challenge(request: Request, token: str) -> None:
    """Bot check: confirm the browser's Turnstile token with Cloudflare (each token works once), then open a session."""
    s = get_settings()
    if s.demo_password or not s.turnstile_secret_key:  # not this deployment's gate: it must open nothing
        raise HTTPException(404, "not found")
    try:
        answer = httpx.post(TURNSTILE_VERIFY, json={"secret": s.turnstile_secret_key, "response": token},
                            timeout=10).json()
    except (httpx.HTTPError, ValueError) as e:
        log.warning("bot check: no answer from Cloudflare: %s", e)
        raise HTTPException(503, "The bot check isn't available right now.") from e
    if not answer.get("success"):
        # invalid-input-secret here means TURNSTILE_SECRET_KEY is wrong, not that the visitor is a bot
        log.warning("bot check refused: %s", answer.get("error-codes"))
        raise HTTPException(403, "The bot check didn't pass.")
    if request.session.get(VISITOR) is None:
        _new_visitor(request)


def mine(request: Request) -> list[int]:
    return list(request.session.get(MINE, []))


def claim(request: Request, proposal_id: int) -> None:
    request.session[MINE] = [*[i for i in mine(request) if i != proposal_id], proposal_id][-MAX_MINE:]


def guard(request: Request) -> None:
    """Router dependency: in demo mode, a proposal in the path must be one of this visitor's."""
    if not get_settings().demo_mode:
        return
    pid = request.path_params.get("proposal_id")
    if pid is not None and int(pid) not in mine(request):
        raise HTTPException(404, "proposal not found")


def _day_start() -> datetime:
    return datetime.combine(datetime.now(UTC).date(), time.min, tzinfo=UTC)


def drafts_today(session: Session) -> int:
    """Drafts + revisions by all visitors today (one curation call each)."""
    return session.scalar(select(func.count()).select_from(LLMCall)
                          .where(LLMCall.purpose == "curate", LLMCall.created_at >= _day_start())) or 0


def visitor_left(request: Request) -> int:
    q = request.session.get(QUOTA) or {}
    used = q.get("n", 0) if q.get("day") == datetime.now(UTC).date().isoformat() else 0
    return max(0, get_settings().demo_visitor_drafts - used)


def use_draft(request: Request, session: Session, n: int = 1) -> None:
    """Before `n` drafts or revisions (one per subject drafted): refuse (429) over either cap, else count them for
    this visitor."""
    s = get_settings()
    if not s.demo_mode:
        return
    left = visitor_left(request)
    if left < n:
        raise HTTPException(429, {"code": "demo_quota", "message":
                                  f"The demo allows {s.demo_visitor_drafts} drafts or revisions per visitor a day. "
                                  "The sample drafts stay open to explore."})
    if drafts_today(session) + n > s.demo_daily_drafts:
        raise HTTPException(429, {"code": "demo_quota", "message":
                                  "The demo has reached today's limit of drafts. The sample drafts stay open to "
                                  "explore; new drafts open again tomorrow."})
    today = datetime.now(UTC).date().isoformat()
    request.session[QUOTA] = {"day": today, "n": s.demo_visitor_drafts - left + n}


def ensure_samples(request: Request, session: Session) -> None:
    """A visitor's first look at the drafts list: copy every sample into their own drafts (once per session)."""
    from app.demo.samples import clone, samples

    if request.session.get(SAMPLES):
        return
    for src in samples(session):
        claim(request, clone(session, src, visitor(request)["email"]).id)
    session.commit()
    request.session[SAMPLES] = True


def cleanup(session: Session) -> int:
    """Delete visitor drafts older than the retention period, and items only they used (Claude's / typed ones)."""
    cutoff = datetime.now(UTC) - timedelta(hours=get_settings().demo_retention_hours)
    n = session.execute(delete(Proposal).where(Proposal.status == "draft", Proposal.created_at < cutoff)).rowcount
    used = exists().where(PartItem.item_id == Item.id)
    session.execute(delete(Item).where(Item.source.in_(("llm", "user")), Item.first_seen < cutoff, ~used))
    session.commit()
    return n


def start_cleanup(every_hours: float = 1.0) -> None:
    def loop():
        from app.db import SessionLocal

        while True:
            try:
                with SessionLocal() as s:
                    n = cleanup(s)
                if n:
                    log.info("demo clean-up: deleted %d visitor drafts", n)
            except Exception:
                log.exception("demo clean-up failed")
            threading.Event().wait(every_hours * 3600)

    threading.Thread(target=loop, daemon=True, name="demo-cleanup").start()
