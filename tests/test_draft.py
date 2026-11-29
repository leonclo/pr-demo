"""A draft: what Claude is shown, and what is made of its answer."""

from sqlalchemy import select

from app.draft import curation
from app.draft.extraction import predicted_categories
from app.draft.service import highlight_block
from app.models import Item, LLMCall
from tests.conftest import drafted, new_proposal


def _texts(part: dict, section: str, selected_only: bool = False) -> list[str]:
    return [x["text"] for x in part["sections"][section] if x["selected"] or not selected_only]


def _part(p: dict, kind: str) -> dict:
    return next(x for x in p["parts"] if x["kind"] == kind)


def test_a_draft_fills_the_requested_parts_from_the_candidates(client, db):
    p = drafted(client)
    subject = p["subjects"][0]
    assert subject["drafted"] and subject["categories"][0] == {"slug": "data", "confidence": 0.9,
                                                               "name": "Data & Analytics"}
    # the opener first, then past bullets picked by their "#L<n>"
    assert subject["highlights"][0] == "Hands-on from the first hour"
    assert "everyone leaves able to read the weekly dashboard" in subject["highlights"]
    assert [x["kind"] for x in p["parts"]] == ["session", "coaching"]
    session, coaching = p["parts"]
    assert list(session["sections"]) == ["topic", "tool", "takeaway"] and list(coaching["sections"]) == ["followup"]
    assert len(session["sections"]["topic"]) == 4  # the profile's target
    assert "Reading a chart" in _texts(session, "topic") and "Office hours" in _texts(coaching, "followup")
    # where each item comes from is kept with it
    by_text = {x["text"]: x for x in session["sections"]["topic"]}
    assert by_text["Reading a chart"]["provenance"].startswith("in your catalog: Data & Analytics")
    assert "used for " in by_text["Reading a chart"]["provenance"]
    # a type with no catalog is drafted from past proposals alone
    assert "A one-page chart checklist" in _texts(session, "takeaway")
    assert all(x["source"] == "history" for x in session["sections"]["takeaway"])
    # what was not picked stays on offer
    offered = {c["text"] for c in session["suggestions"]["topic"]}
    assert offered and not offered & set(_texts(session, "topic"))
    assert db.scalar(select(LLMCall.purpose).order_by(LLMCall.id.desc())) == "curate"


def test_only_the_requested_parts_are_made(client):
    p = drafted(client, parts=["coaching"])
    assert [x["kind"] for x in p["parts"]] == ["coaching"]


def test_what_claude_is_shown(client, claude):
    drafted(client, client_requests="Do not use SQL.", details={"reference": "W-7", "contact": "sam@fennel.test"})
    system, user = claude.last("extract")
    assert "Testwell Studio" in system
    assert "- data (Data & Analytics): Reading a chart; Asking a question of data; Spreadsheet hygiene" in user
    brief = user.split("Request:\n")[1]
    assert brief.startswith("Workshop title: Dashboards for store managers\nClient: Fennel Grocers\nReference #: W-7")
    assert "Audience: 30 store managers" in brief and "Brief:\nStore managers get" in brief
    assert "Client requests:\nDo not use SQL." in user
    system, user = claude.last("curate")
    assert "- For topics and follow-ups, the catalog comes first." in system
    assert "- For tools, the catalog and past proposals are equal sources." in system
    assert 'The first is always exactly "Hands-on from the first hour"; write the other 2.' in system
    assert "About 4 topics. About 3 tools, 3 takeaways and 2 follow-ups." in system and "<!--" not in system
    assert "## TOPICS candidates\n### From the catalog\n#" in user and "### From past proposals and elsewhere" in user
    assert "## TAKEAWAYS candidates\n#" in user  # no catalog: one list
    assert "## GOAL candidates\n#L1 " in user and "# Examples from similar past workshops" in user
    assert "# Parts requested\nWorkshop session, Follow-up coaching" in user
    assert "# Follow-up coaching requested" in user and "# Client requests: hard constraints\nDo not use SQL." in user
    for _, system, user in claude.calls:  # private header fields never reach Claude
        assert "sam@fennel.test" not in system + user


def test_candidates_say_where_they_come_from(client, db):
    p = new_proposal(client)
    client.post(f"/api/proposals/{p['id']}/draft")
    from app.models import Subject

    pools = db.get(Subject, p["subjects"][0]["id"]).draft["candidates"]
    topics = {c["text"]: c for c in pools["topic"]}
    assert topics["Reading a chart"]["tier"] == "catalog" and topics["Reading a chart"]["similar"]
    assert "used in 100% of Data & Analytics proposals" in topics["Reading a chart"]["provenance"]
    assert topics["Giving feedback"]["tier"] == "history"  # the catalog files it under another category
    assert topics["Giving feedback"]["provenance"].startswith("in your catalog under Leadership")
    # catalog_first: the catalog's in-category items lead the pool
    tiers = [c["tier"] for c in pools["topic"]]
    assert tiers == sorted(tiers)
    old = next(c for c in pools["topic"] if c["text"] == "Pivot tables for everyone")
    assert "last used 2021" in old["provenance"]
    assert all(c["tier"] == "history" for c in pools["takeaway"])
    assert pools["takeaway"][0]["text"] == "A one-page chart checklist"  # the one most past subjects used


def test_what_the_client_named_is_pinned_first_and_new_text_is_kept(client, claude, db):
    claude.answers = {"tool": ["#999999", "A flip chart"], "topic": ["Reading a chart well", "reading a chart well"]}
    brief = {"title": "Charts", "summary": "Read the dashboard.", "details": {"requested": "Notebooks; Our own tool"}}
    session = _part(drafted(client, subjects=[brief]), "session")
    tools = session["sections"]["tool"]
    assert [x["text"] for x in tools] == ["Notebooks", "Our own tool", "A flip chart"]  # "#999999" is no candidate
    assert [x["source"] for x in tools] == ["catalog", "user", "llm"]
    assert _texts(session, "topic") == ["Reading a chart well"]  # the same text twice is one item
    assert db.scalar(select(Item.index_dirty).where(Item.text == "A flip chart")) is False  # never searched for


def test_an_item_type_can_refuse_what_claude_makes_up(client, claude):
    # the profile says `new_items = false` for follow-ups
    claude.answers = {"followup": ["A year of weekly calls", "office hours", "#999999"]}
    coaching = _part(drafted(client), "coaching")
    assert _texts(coaching, "followup") == ["Office hours"]  # a candidate named by its text; the invention is dropped


def test_near_duplicates_are_dropped_from_a_draft(client, claude):
    claude.answers = {"topic": ["Charts and dashboards", "Dashboards & charts", "Something else"],
                      "takeaway": ["A chart checklist", "Checklist of charts", "A chart checklist"]}
    session = _part(drafted(client), "session")
    assert _texts(session, "topic") == ["Charts and dashboards", "Something else"]  # unordered: one is enough
    assert _texts(session, "takeaway") == ["A chart checklist", "Checklist of charts"]  # ordered: both stay


def test_revise_reruns_the_picking_on_the_same_candidates(client, claude):
    p = drafted(client)
    session = _part(p, "session")
    r = client.put(f"/api/proposals/{p['id']}/parts/{session['id']}",
                   json={"start_date": "2027-03-01", "amount": 4800})
    assert r.status_code == 200
    before = len(claude.calls)
    claude.answers = {"topic": ["Only this topic"]}
    r = client.post(f"/api/proposals/{p['id']}/revise", json={"instructions": "One topic only."})
    assert r.status_code == 200, r.text
    assert [purpose for purpose, _, _ in claude.calls[before:]] == ["curate"]  # nothing is read or searched again
    _, user = claude.last("curate")
    assert "# Revision instructions: hard constraints\nOne topic only." in user
    assert "# Current draft\nHighlights: Hands-on from the first hour | " in user and "topic: #" in user
    revised = _part(r.json(), "session")
    assert _texts(revised, "topic") == ["Only this topic"]
    assert revised["start_date"] == "2027-03-01" and revised["amount"] == 4800  # what was set on the part stays
    assert r.json()["subjects"][0]["revisions"] == ["One topic only."]
    assert client.post(f"/api/proposals/{new_proposal(client)['id']}/revise",
                       json={"instructions": "x"}).status_code == 409  # nothing drafted yet


def test_each_subject_is_drafted_on_its_own(client, claude):
    writing = {"title": "Plain language", "summary": "Editors rewrite a draft in plain language."}
    p = new_proposal(client, subjects=[{"title": "Charts", "summary": "Read the dashboard."}, writing],
                     parts=["session"])
    first, second = (s["id"] for s in p["subjects"])
    r = client.post(f"/api/proposals/{p['id']}/draft", params={"subject_id": second}).json()
    assert [s["drafted"] for s in r["subjects"]] == [False, True]
    assert [x["subject_id"] for x in r["parts"]] == [second]
    r = client.post(f"/api/proposals/{p['id']}/draft").json()  # all of them
    assert [x["subject_id"] for x in r["parts"]] == [first, second]
    by_subject = {x["subject_id"]: _texts(x, "topic") for x in r["parts"]}
    assert "Plain language" in by_subject[second] and "Plain language" not in by_subject[first]
    assert r["subjects"][1]["categories"][0]["slug"] == "writing"


def test_low_confidence_categories_open_nothing():
    picks = [{"slug": "data", "confidence": 0.9}, {"slug": "ops", "confidence": 0.3}]
    assert predicted_categories({"categories": picks}) == ["data"]
    assert predicted_categories({"categories": picks[1:]}) == ["ops"]  # the top one always counts
    assert predicted_categories({}) == []


def test_highlight_block():
    pool = [{"id": "L1", "text": "no jargon"}]
    answer = ["#L1", "hands-on from the first hour.", "#L9", "bring your own data", "a fourth"]
    assert highlight_block(answer, pool) == [  # the opener once, the unknown pick dropped, three in all
        "Hands-on from the first hour", "no jargon", "bring your own data"]


def test_the_answer_schema_is_the_profiles():
    assert list(curation.Curation.model_fields) == ["highlights", "topic", "tool", "takeaway", "followup"]
    assert curation.Curation.model_fields["tool"].description == 'ordered; "#id" or new name'
