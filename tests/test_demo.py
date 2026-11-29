"""The public demo: anonymous visitors, own drafts only, sample copies, caps, gates, clean-up."""

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.config import get_settings
from app.demo import samples, visitors
from app.main import app
from app.models import Item, LLMCall, Proposal
from tests.conftest import BRIEF

pytestmark = pytest.mark.usefixtures("client", "demo")
NEW = {"subjects": [BRIEF], "parts": ["session"]}


def visitor() -> TestClient:
    return TestClient(app)  # own cookie jar = own session


@pytest.fixture
def sampled(db):
    """The sample briefs, drafted as a first start does."""
    samples.draft_samples(db)
    return db.scalar(select(Proposal).where(Proposal.status == "sample"))


def test_a_visitor_gets_their_own_copy_of_the_samples(sampled, db):
    a = visitor()
    me = a.get("/api/me").json()
    assert me["demo"] is True and me["is_admin"] is False and me["email"].endswith("@demo")
    drafts = a.get("/api/demo/drafts").json()
    assert [d["title"] for d in drafts] == ["Reports for nurses"] and drafts[0]["sample"] and drafts[0]["drafted"]
    assert drafts[0]["client"] == "Gable Hospital" and drafts[0]["summary"].startswith("Charge nurses")
    copy = a.get(f"/api/proposals/{drafts[0]['id']}").json()
    assert copy["id"] != sampled.id and copy["subjects"][0]["drafted"] and copy["parts"][0]["sections"]["topic"]
    assert copy["parts"][0]["suggestions"]["topic"]  # the copy carries the sample's candidates
    assert a.get("/api/demo/drafts").json()[0]["id"] == copy["id"]  # copied once per session
    # the original, another visitor's copy and past proposals are out of reach
    b_copy = visitor().get("/api/demo/drafts").json()[0]["id"]
    historical = db.scalar(select(Proposal.id).where(Proposal.status == "historical"))
    for pid in (sampled.id, b_copy, historical):
        assert a.get(f"/api/proposals/{pid}").status_code == 404
        assert a.get(f"/api/proposals/{pid}/similar").status_code == 404
        assert a.put(f"/api/proposals/{pid}/parts/1", json={}).status_code == 404
        assert a.get(f"/api/proposals/{pid}/export.xlsx").status_code == 404


def test_a_new_proposal_belongs_to_its_visitor():
    a, b = visitor(), visitor()
    p = a.post("/api/proposals", json=NEW).json()
    assert a.get(f"/api/proposals/{p['id']}").status_code == 200
    assert b.get(f"/api/proposals/{p['id']}").status_code == 404
    assert p["id"] in [d["id"] for d in a.get("/api/demo/drafts").json()]
    b.post("/api/proposals", json=NEW)
    for scope in ("mine", "all"):  # `all` is everyone's list in the app proper
        assert [x["id"] for x in a.get("/api/proposals", params={"scope": scope}).json()] == [p["id"]]


def test_the_starter_brief_fits_the_form():
    a = visitor()
    s = a.get("/api/demo/starter").json()
    assert s["subjects"][0]["title"] == "Dashboards for store managers" and s["parts"] == ["session", "coaching"]
    assert s["subjects"][0]["details"] == {"audience": "30 store managers", "requested": "Spreadsheets"}
    assert s["details"] == {"reference": "W-200"} and s["client"] == "Fennel Grocers"
    r = a.post("/api/proposals", json=s)
    assert r.status_code == 200 and r.json()["parts_requested"] == ["session", "coaching"]


def test_draft_caps_count_every_subject(db, monkeypatch):
    monkeypatch.setattr(get_settings(), "demo_visitor_drafts", 3)
    a = visitor()
    two = {"subjects": [BRIEF, {"title": "Second", "summary": "Another dashboard to read."}], "parts": ["session"]}
    p = a.post("/api/proposals", json=two).json()
    draft = f"/api/proposals/{p['id']}/draft"
    assert a.post(draft).status_code == 200  # both at once: 2 of the 3
    assert a.get("/api/demo/status").json()["drafts_left"] == 1
    r = a.post(draft)  # two more would pass the cap, so neither is drafted
    assert r.status_code == 429 and r.json()["detail"]["code"] == "demo_quota"
    assert a.post(f"/api/proposals/{p['id']}/revise", json={"instructions": "shorter"}).status_code == 200
    assert a.post(draft, params={"subject_id": p["subjects"][0]["id"]}).status_code == 429
    assert a.get("/api/demo/status").json() == {"drafts_left": 0, "drafts_per_visitor": 3, "retention_hours": 24.0}
    # all visitors together: counted from the day's picking calls, not from cookies
    monkeypatch.setattr(get_settings(), "demo_daily_drafts", db.scalar(
        select(func.count()).select_from(LLMCall).where(LLMCall.purpose == "curate")))
    b = visitor()
    pid = b.post("/api/proposals", json=NEW).json()["id"]
    assert b.post(f"/api/proposals/{pid}/draft").status_code == 429


def test_the_admin_page_is_closed_and_the_inside_page_is_open(db):
    """Sign-in is off in the demo, which makes the dev user an admin everywhere else: never a visitor, who could
    otherwise save prompt text for every other visitor."""
    a = visitor()
    for r in (a.get("/api/admin"), a.get("/api/admin/settings"),
              a.put("/api/admin/overrides", json={"key": "anthropic_model", "value": "claude-haiku-5-5"}),
              a.post("/api/admin/texts/try", json={"key": "prompts.house_rules", "value": "x", "proposal_id": 1})):
        assert r.status_code == 403, r.request.url
    assert a.get("/api/inside").json()["past_subjects"] == 8
    assert a.get("/api/inside/map").status_code == 200 and a.get("/api/inside/texts").status_code == 200
    assert a.get("/api/inside/similar", params={"q": "x" * 301}).status_code == 422


def test_contact_fields_are_not_collected():
    a = visitor()
    assert [f["key"] for f in a.get("/api/profile").json()["proposal_fields"]] == ["reference"]
    assert a.post("/api/proposals", json={**NEW, "details": {"contact": "Sam"}}).status_code == 422
    pid = a.post("/api/proposals", json=NEW).json()["id"]
    assert a.patch(f"/api/proposals/{pid}", json={"details": {"contact": "Sam"}}).status_code == 422


def test_password(monkeypatch):
    monkeypatch.setattr(get_settings(), "demo_password", "lantern")
    a = visitor()
    r = a.get("/api/profile")
    assert r.status_code == 401 and r.json()["detail"]["code"] == "demo_password"
    assert a.post("/auth/demo/unlock", json={"password": "nope"}).status_code == 403
    assert a.post("/auth/demo/unlock", json={"password": "lantern"}).status_code == 200
    assert a.get("/api/profile").json()["name"] == "Testwell Studio"


@pytest.fixture
def bot_check(monkeypatch):
    """The Turnstile keys are set, and Cloudflare passes the token "good". Returns what was sent to Cloudflare."""
    s = get_settings()
    monkeypatch.setattr(s, "turnstile_site_key", "site-key")
    monkeypatch.setattr(s, "turnstile_secret_key", "secret-key")
    sent = []

    def post(url, json, timeout):
        sent.append((url, json))
        return httpx.Response(200, json={"success": json["response"] == "good", "error-codes": []})

    monkeypatch.setattr(visitors.httpx, "post", post)
    return sent


def test_the_bot_check_gates_everything_until_passed(db, bot_check):
    a = visitor()
    r = a.get("/api/profile")
    assert r.status_code == 401 and r.json()["detail"]["code"] == "demo_challenge"
    assert r.json()["detail"]["site_key"] == "site-key" and "secret-key" not in r.text
    before = db.scalar(select(func.count()).select_from(Proposal))
    for call in (a.get("/api/demo/drafts"), a.post("/api/proposals", json=NEW), a.get("/api/inside"),
                 a.get("/api/catalog/search", params={"section": "topic", "q": "x"})):
        assert call.status_code == 401
    assert db.scalar(select(func.count()).select_from(Proposal)) == before  # no sample copies for a bot
    assert a.post("/auth/demo/challenge", json={"token": "bad"}).status_code == 403
    assert a.post("/auth/demo/challenge", json={"token": "x" * 2049}).status_code == 422
    assert a.post("/auth/demo/challenge", json={"token": "good"}).status_code == 200
    assert a.get("/api/profile").json()["name"] == "Testwell Studio"  # the cookie carries the pass
    assert [body["response"] for _, body in bot_check] == ["bad", "good"]
    assert visitor().get("/api/profile").status_code == 401  # another visitor still has to pass


def test_the_gates_cannot_be_played_against_each_other(bot_check, monkeypatch):
    a = visitor()
    assert a.post("/auth/demo/unlock", json={"password": "anything"}).status_code == 403  # no password is set
    assert a.get("/api/profile").status_code == 401
    monkeypatch.setattr(get_settings(), "demo_password", "lantern")  # a password wins over the bot check
    assert a.get("/api/profile").json()["detail"]["code"] == "demo_password"
    assert a.post("/auth/demo/challenge", json={"token": "good"}).status_code == 404 and not bot_check


@pytest.mark.parametrize("answer", [
    httpx.ConnectError("no route"),
    httpx.Response(502, text="<html>bad gateway</html>"),
])
def test_the_bot_check_fails_closed_when_cloudflare_cant_answer(bot_check, monkeypatch, answer):
    def post(*a, **k):
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(visitors.httpx, "post", post)
    a = visitor()
    assert a.post("/auth/demo/challenge", json={"token": "good"}).status_code == 503
    assert a.get("/api/profile").status_code == 401


@pytest.mark.parametrize("keys, missing", [
    ({"turnstile_site_key": "k"}, "TURNSTILE_SECRET_KEY"),
    ({"turnstile_secret_key": "k"}, "TURNSTILE_SITE_KEY"),
])
def test_half_a_bot_check_setup_refuses_to_start(keys, missing):
    prod = {"app_env": "production", "demo_mode": True, "session_secret": "s", "public_base_url": "https://demo.test"}
    with pytest.raises(RuntimeError, match=missing):
        get_settings().model_copy(update={**prod, **keys}).check_production()
    both = {"turnstile_site_key": "k", "turnstile_secret_key": "k"}
    get_settings().model_copy(update={**prod, **both}).check_production()


def test_old_visitor_drafts_are_deleted(db, sampled):
    a = visitor()
    pid = a.post("/api/proposals", json=NEW).json()["id"]
    a.post(f"/api/proposals/{pid}/draft")
    typed = a.post("/api/items", json={"section": "topic", "text": "A visitor's own topic"}).json()["id"]
    assert visitors.cleanup(db) == 0  # nothing is old yet
    old = datetime.now(UTC) - timedelta(hours=25)
    db.get(Proposal, pid).created_at = old
    db.get(Item, typed).first_seen = old
    db.commit()
    assert visitors.cleanup(db) == 1
    assert db.get(Proposal, pid) is None and db.get(Item, typed) is None
    assert db.get(Proposal, sampled.id) is not None  # the samples and the past proposals stay
    assert db.scalar(select(func.count()).select_from(Proposal).where(Proposal.status == "historical")) == 7
