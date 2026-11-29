"""Under the hood: what anyone signed in can look at, and what only admins see and change."""

import pytest
from sqlalchemy import select

from app import admin, overrides
from app.auth import current_user
from app.config import get_settings
from app.main import app
from app.models import LLMCall, Override
from tests.conftest import drafted


def _signed_in_as(monkeypatch, email: str) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "google_oauth_client_id", "cid")
    monkeypatch.setattr(s, "admin_emails", "Boss@Example.com")
    app.dependency_overrides[current_user] = lambda: {"email": email}


def test_the_admin_page_is_for_admins_and_the_inside_page_for_everyone_signed_in(client, monkeypatch):
    _signed_in_as(monkeypatch, "member@example.com")
    assert client.get("/api/me").json()["is_admin"] is False
    for call in (client.get("/api/admin"), client.get("/api/admin/settings"), client.get("/api/admin/history?key=x"),
                 client.put("/api/admin/overrides", json={"key": "anthropic_model", "value": "claude-haiku-5-5"}),
                 client.post("/api/admin/texts/try", json={"key": "prompts.house_rules", "value": "x",
                                                           "proposal_id": 1})):
        assert call.status_code == 403
    for path in ("/api/inside", "/api/inside/map", "/api/inside/texts", "/api/inside/similar?q=charts"):
        assert client.get(path).status_code == 200
    _signed_in_as(monkeypatch, "boss@example.com")
    assert client.get("/api/me").json()["is_admin"] is True and client.get("/api/admin").status_code == 200


def test_inside_shows_the_data_and_the_index(client):
    d = client.get("/api/inside").json()
    assert d["categories"] == 5 and d["past_subjects"] == 8
    assert d["index"] == {"items": 22, "past_subjects": 8}
    topics, takeaways = d["items"][0], d["items"][2]
    assert topics["label"] == "Topics" and topics["catalog"] == 11 and topics["history"] == 1
    assert takeaways == {"key": "takeaway", "label": "Takeaways", "searchable": False, "history": 6}
    assert d["loads"][0]["counts"]["past_proposals"] == 7
    found = client.get("/api/inside/similar", params={"q": "reading charts for the sales team"}).json()
    assert found[0]["title"] == "Charts for the sales team" and "similarity" in found[0]
    assert client.get("/api/inside/similar", params={"q": " "}).json() == []
    assert len(client.get("/api/inside/map").json()["points"]) == 8
    texts = {t["key"]: t for t in client.get("/api/inside/texts").json()}
    assert texts["prompts.house_rules"]["placeholders"] == [
        "followup", "highlights_opener", "highlights_rest", "highlights_total", "takeaway", "tool", "topic"]
    assert "prompts.extraction.fields.themes" in texts and "prompts.curation.settings.examples_type" not in texts


def test_spend_is_worked_out_from_the_logged_tokens(client, db):
    p = drafted(client)  # two calls of 1,000 tokens in and 100 out, at $2 / $10 per million
    db.add(LLMCall(purpose="extract", model="mystery-model", prompt_hash="x", latency_ms=1, input_tokens=5,
                   output_tokens=5, cache_read_tokens=0))
    db.commit()
    a = client.get("/api/admin").json()
    spend = a["spend"]
    assert spend["total"] == pytest.approx(0.01, abs=0.005) and spend["per_proposal"] == pytest.approx(0.006)
    assert {x["purpose"]: x["calls"] for x in spend["purposes"]} == {"curate": 1, "extract": 2}
    assert spend["unpriced_models"] == ["mystery-model"]
    people = {x["who"]: x for x in spend["people"]}
    assert people["dev@localhost"]["proposals"] == 1 and "other jobs (no proposal)" in people
    assert a["proposals"][0]["who"] == "dev@localhost" and a["proposals"][0]["proposals"] == 1
    assert {"name": "FIRM_DIR", "value": "tests/firm", "note": "the firm's folder: Testwell Studio"} in a["settings"]
    assert admin.call_cost("claude-sonnet-5-5-20261001", 1_000_000, 0, 0) == 2.0  # a dated id: its family's price
    assert p["id"]


def test_prompt_text_can_be_changed_checked_and_set_back(client, db, claude):
    key = "prompts.curation.catalog_first"
    put = lambda value, k=key: client.put("/api/admin/overrides", json={"key": k, "value": value})  # noqa: E731
    r = put("- For $types, start from the catalog. $extra")
    assert r.status_code == 422 and "no value for $extra" in r.json()["detail"]
    assert "Missing $types" in put("- Start from the catalog.").json()["detail"]
    assert put(" ").status_code == 422 and put("x", "prompts.nope").status_code == 422
    assert put("- For $types, START from the catalog.").status_code == 200
    drafted(client)
    assert "- For topics and follow-ups, START from the catalog." in claude.last("curate")[0]
    assert client.get("/api/admin/settings").json()["log"][0] == {
        "label": "curation.catalog_first", "at": db.scalar(select(Override.edited_at)).isoformat(),
        "by": "dev@localhost", "value": "edited"}
    assert [v["value"] for v in client.get("/api/admin/history", params={"key": key}).json()] == [
        "- For $types, START from the catalog."]
    assert put(None).status_code == 200 and overrides.get(key, "default") == "default"
    # the model that drafts: one the app has a price for
    assert put("gpt-9", "anthropic_model").status_code == 422
    assert put("claude-haiku-5-5", "anthropic_model").status_code == 200
    setting = client.get("/api/admin/settings").json()["settings"][0]
    assert setting["value"] == "claude-haiku-5-5" and setting["default"] == "claude-sonnet-5-5"


def test_trying_an_edit_shows_before_and_after_and_saves_nothing(client, db, claude):
    p = drafted(client)
    claude.answers = {"topic": ["Only this topic"]}
    body = {"key": "prompts.house_rules", "proposal_id": p["id"],
            "value": "# Rules\n$highlights_total $highlights_opener $highlights_rest $topic $tool $takeaway $followup"}
    r = client.post("/api/admin/texts/try", json=body)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["title"] == "Dashboards for store managers"
    assert "Topics:\n- Reading a chart" in out["before"] and "Topics:\n- Only this topic" in out["after"]
    assert out["after"].startswith("Goals:\n- Hands-on from the first hour")
    assert "# Rules\n3 Hands-on from the first hour 2 4 3 3 2" in claude.last("curate")[0]  # the edit was used
    assert client.get(f"/api/proposals/{p['id']}").json()["parts"] == p["parts"]  # and nothing changed
    assert db.scalar(select(Override.id)) is None
    assert client.post("/api/admin/texts/try", json={**body, "proposal_id": 999999}).status_code == 409
