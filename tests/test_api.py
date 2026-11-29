"""The routes the browser uses."""

from io import BytesIO

import pytest
from openpyxl import load_workbook

from tests.conftest import BRIEF, drafted, new_proposal


def test_profile_tells_the_browser_what_things_are_called(client):
    p = client.get("/api/profile").json()
    assert p["name"] == "Testwell Studio" and p["client_label"] == "Client" and p["highlights_label"] == "Goals"
    assert p["subject"]["label"] == "Workshop" and p["subject"]["summary_label"] == "Brief"
    assert [f["key"] for f in p["subject"]["fields"]] == ["audience", "requested", "notes"]
    assert p["subject"]["fields"][2] == {"key": "notes", "label": "Call notes", "hint": "", "rows": 3}
    assert [f["key"] for f in p["proposal_fields"]] == ["reference", "contact"]
    assert p["items"][2] == {"key": "takeaway", "label": "Takeaways", "searchable": False}
    assert p["parts"][0] == {"kind": "session", "label": "Workshop session", "sections": ["topic", "tool", "takeaway"],
                             "priced": True, "fixed": ["Slides and exercises", "Recording"],
                             "fixed_label": "Always included", "note": None}
    assert p["default_parts"] == ["session"] and p["parts_label"] == "Parts"
    assert client.get("/api/me").json()["is_admin"] is True  # sign-in is off: the dev user
    assert client.get("/api/status").json() == {"items": 21, "past_subjects": 8}  # catalog items; past subjects


def test_a_proposal_from_brief_to_edits(client):
    p = new_proposal(client, details={"reference": "W-9"})
    assert p["status"] == "draft" and p["client"] == "Fennel Grocers" and p["details"] == {"reference": "W-9"}
    assert p["subjects"][0]["details"] == {"audience": "30 store managers"} and not p["subjects"][0]["drafted"]
    assert p["parts"] == [] and p["parts_requested"] == ["session", "coaching"]
    listed = client.get("/api/proposals").json()
    assert [x["id"] for x in listed] == [p["id"]] and listed[0]["titles"] == ["Dashboards for store managers"]

    url = f"/api/proposals/{p['id']}"
    r = client.patch(url, json={"client": "Fennel Grocers Co.", "details": {"contact": "Sam"},
                                "client_requests": " Keep it to one day. "}).json()
    assert r["client"] == "Fennel Grocers Co." and r["client_requests"] == "Keep it to one day."
    assert r["details"] == {"reference": "W-9", "contact": "Sam"}
    assert client.patch(url, json={"details": {"reference": ""}}).json()["details"] == {"contact": "Sam"}
    assert client.patch(url, json={"details": {"budget": "x"}}).status_code == 422

    sid = p["subjects"][0]["id"]
    r = client.patch(f"{url}/subjects/{sid}", json={"title": "Dashboards", "details": {"audience": "managers"},
                                                    "highlights": ["  one ", "", "two"]}).json()
    assert r["subjects"][0]["title"] == "Dashboards" and r["subjects"][0]["highlights"] == ["one", "two"]
    assert client.patch(f"{url}/subjects/{sid}", json={"summary": " "}).status_code == 422
    assert client.patch(f"{url}/subjects/{sid}", json={"details": {"colour": "x"}}).status_code == 422

    r = client.post(f"{url}/subjects", json={"title": "A second one", "summary": "Another brief."}).json()
    assert [s["title"] for s in r["subjects"]] == ["Dashboards", "A second one"]
    second = r["subjects"][1]["id"]
    assert client.delete(f"{url}/subjects/{second}").json()["subjects"][0]["id"] == sid
    assert client.delete(f"{url}/subjects/{sid}").status_code == 409  # never the last one
    assert client.get("/api/proposals/999999").status_code == 404


@pytest.mark.parametrize("body", [
    {"subjects": []},
    {"subjects": [{"title": "t", "summary": ""}]},
    {"subjects": [{"title": "", "summary": "s"}]},
    {"subjects": [{**BRIEF, "details": {"colour": "blue"}}]},
    {"subjects": [BRIEF], "parts": ["lecture"]},
    {"subjects": [BRIEF], "details": {"budget": "x"}},
    {"subjects": [BRIEF] * 13},
    {"subjects": [{**BRIEF, "title": "x" * 301}]},
    {"subjects": [{**BRIEF, "summary": "x" * 5001}]},
    {"subjects": [BRIEF], "client": "x" * 301},
    {"subjects": [BRIEF], "client_requests": "x" * 2001},
])
def test_a_bad_brief_is_refused(client, body):
    assert client.post("/api/proposals", json=body).status_code == 422


def test_editing_a_part(client):
    p = drafted(client)
    session = p["parts"][0]
    url = f"/api/proposals/{p['id']}/parts/{session['id']}"
    topics = session["sections"]["topic"]
    reordered = [{"item_id": topics[1]["item_id"], "selected": False}, {"item_id": topics[0]["item_id"]}]
    r = client.put(url, json={"sections": {"topic": reordered}, "end_date": "2027-04-01", "amount": 1200.5}).json()
    after = r["parts"][0]
    assert [(x["item_id"], x["selected"]) for x in after["sections"]["topic"]] == [
        (topics[1]["item_id"], False), (topics[0]["item_id"], True)]
    assert after["sections"]["tool"] == session["sections"]["tool"]  # only the section sent changes
    assert after["end_date"] == "2027-04-01" and after["amount"] == 1200.5
    # what was taken out is offered again
    assert topics[2]["text"] in [c["text"] for c in after["suggestions"]["topic"]]
    assert client.put(url, json={"clear_amount": True, "end_date": ""}).json()["parts"][0]["amount"] is None

    typed = client.post("/api/items", json={"section": "topic", "text": "Our own topic"}).json()
    assert typed["source"] == "user"
    again = client.post("/api/items", json={"section": "topic", "text": " our own TOPIC "}).json()
    assert again["id"] == typed["id"]  # the same item, however it is typed
    r = client.put(url, json={"sections": {"topic": [{"item_id": typed["id"]}]}}).json()
    assert [x["text"] for x in r["parts"][0]["sections"]["topic"]] == ["Our own topic"]
    tool = session["sections"]["tool"][0]["item_id"]
    assert client.put(url, json={"sections": {"topic": [{"item_id": tool}]}}).status_code == 422  # a tool is no topic
    assert client.put(url, json={"sections": {"followup": []}}).status_code == 422  # not this part's section
    assert client.put(url, json={"amount": -1}).status_code == 422
    assert client.post("/api/items", json={"section": "nope", "text": "x"}).status_code == 422
    assert client.put(f"/api/proposals/{p['id']}/parts/999999", json={}).status_code == 404


def test_catalog_search_and_similar_past_subjects(client):
    found = client.get("/api/catalog/search", params={"section": "topic", "q": "reading a chart"}).json()
    assert found[0]["text"] == "Reading a chart" and set(found[0]) == {"id", "text", "source"}
    assert client.get("/api/catalog/search", params={"section": "takeaway", "q": "x"}).status_code == 422
    p = drafted(client)
    similar = client.get(f"/api/proposals/{p['id']}/similar").json()
    assert 0 < len(similar) <= 5 and similar[0]["categories"] == ["data"]
    assert similar[0]["highlights"] and similar[0]["parts"][0]["sections"]["topic"][0]["text"]
    fresh = new_proposal(client)  # before a draft: searched on the brief alone
    assert client.get(f"/api/proposals/{fresh['id']}/similar").json()


def test_the_spreadsheet_download(client):
    brief2 = {"title": "Plain language", "summary": "Editors rewrite a draft in plain language."}
    p = new_proposal(client, subjects=[BRIEF, brief2], details={"reference": "W-9", "contact": "Sam"})
    url = f"/api/proposals/{p['id']}"
    assert client.get(f"{url}/export.xlsx").status_code == 409  # nothing drafted
    p = client.post(f"{url}/draft").json()
    first = p["parts"][0]
    off = [{"item_id": x["item_id"], "selected": i > 0} for i, x in enumerate(first["sections"]["topic"])]
    client.put(f"{url}/parts/{first['id']}", json={"sections": {"topic": off}, "start_date": "2027-03-01",
                                                  "end_date": "2027-03-02", "amount": 4800})
    r = client.get(f"{url}/export.xlsx")
    assert r.status_code == 200 and "Testwell Studio proposal - Dashboards for store managers and 1 more.xlsx" in (
        r.headers["content-disposition"])
    rows = list(load_workbook(BytesIO(r.content)).active.values)
    assert rows[0] == ("Testwell Studio proposal", "Dashboards for store managers · Plain language")
    assert rows[1:4] == [("Client", "Fennel Grocers"), ("Reference #", "W-9"), ("Contact", "Sam")]
    labels = [label for label, _ in rows]
    one, two = labels.index("Dashboards for store managers"), labels.index("Plain language")
    assert rows[one + 1] == ("Audience", "30 store managers")
    block = rows[one:two]
    assert ("Goals", "Hands-on from the first hour") in block and ("Workshop session", None) in block
    assert ("Dates", "2027-03-01 to 2027-03-02") in block and ("Amount", "$4,800.00") in block
    topics = [v for label, v in block[[label for label, _ in block].index("Topics"):][:3]]
    assert first["sections"]["topic"][0]["text"] not in topics  # an unticked item is not exported
    assert ("Always included", "Slides and exercises") in block and ("Follow-up coaching", None) in block
    assert ("Workshop session", None) in rows[two:]
