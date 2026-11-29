"""Data in: the firm's files become rows, and loading them again is the same as loading them once."""

from sqlalchemy import func, select

from app import ingest
from app.config import get_settings
from app.models import Category, Ingest, Item, ItemCategory, Part, PartItem, Proposal, Subject
from tests.conftest import drafted


def _count(db, model, *where):
    return db.scalar(select(func.count()).select_from(model).where(*where))


def test_catalog_and_past_proposals_are_loaded(db):
    counts = ingest.ingest(db)
    assert counts["categories"] == _count(db, Category) == 5
    assert counts["past_proposals"] == 7 and counts["past_subjects"] == _count(db, Subject) == 8
    # one item per (type, text), however many lists and past proposals name it
    pair = db.scalars(select(Item).where(Item.text == "Pair exercises")).all()
    assert len(pair) == 1 and pair[0].kind == "topic" and pair[0].source == "catalog"
    assert _count(db, ItemCategory, ItemCategory.item_id == pair[0].id) == 4
    assert _count(db, PartItem, PartItem.item_id == pair[0].id) == 2
    # the catalog's rank is kept: the first entry of a list is position 1
    top = db.scalars(select(Item.text).join(ItemCategory).join(Category)
                     .where(Category.slug == "data", Item.kind == "tool", ItemCategory.position == 1)).all()
    assert top == ["Spreadsheets"]
    # an item only past proposals name; a type with no catalog at all
    assert db.scalar(select(Item.source).where(Item.text == "Pivot tables for everyone")) == "history"
    assert set(db.scalars(select(Item.source).where(Item.kind == "takeaway"))) == {"history"}
    two = db.scalar(select(Proposal).where(Proposal.client == "Elm Street Press"))
    assert [s.title for s in two.subjects] == ["Plain language for editors", "Feedback for editors"]
    assert two.year == 2025 and two.status == "historical" and two.parts_requested == ["session"]
    first = db.scalar(select(Subject).where(Subject.title == "Charts for the sales team"))
    assert first.highlights[0] == "Hands-on from the first hour" and first.details == {"audience": "12 sales managers"}
    assert first.proposal.details["contact"] == "pat@brindle.test"


def test_loading_twice_changes_nothing(db):
    first = ingest.ingest(db)
    items = dict(db.execute(select(Item.text, Item.id)).all())
    assert ingest.ingest(db) == first
    assert dict(db.execute(select(Item.text, Item.id)).all()) == items  # the same rows, not new ones
    assert _count(db, Ingest) == 2 and _count(db, Part) == 9


def test_what_the_files_no_longer_name_goes_and_drafts_stay(client, db, monkeypatch):
    p = drafted(client)
    typed = client.post("/api/items", json={"section": "topic", "text": "Our own topic"}).json()
    history = [h for h in ingest.read_history() if h["client"] != "Dunmore Clinic"]
    monkeypatch.setattr(ingest, "read_history", lambda: history)
    ingest.ingest(db)
    assert _count(db, Item, Item.text == "Pivot tables for everyone") == 0  # only the removed proposal named it
    assert _count(db, Item, Item.text == "A glossary of terms") == 0
    assert _count(db, Item, Item.id == typed["id"]) == 1  # a user's item is not the files' to remove
    again = client.get(f"/api/proposals/{p['id']}").json()
    assert again["parts"] == p["parts"] and again["subjects"] == p["subjects"]


def test_problems_are_named(db):
    catalog = {"data": {"topic": ["x"], "takeaway": ["no catalog for this type"]}, "sales": {"topic": ["y"]}}
    history = [{"client": "c", "year": 2025, "subjects": [
        {"title": "t", "categories": ["data", "sales"],
         "parts": [{"kind": "session", "sections": {"followup": ["z"]}}, {"kind": "lecture", "sections": {}}]}]},
        {"client": "c", "subjects": []}]
    found = "\n".join(ingest.problems(catalog, history))
    for expected in ("[data] takeaway is not a searchable item type", "[sales] is not a category",
                     "line 1: unknown categories ['sales']", "part session does not carry ['followup']",
                     "unknown part kind 'lecture'", "line 2: needs a year"):
        assert expected in found
    assert ingest.problems(ingest.read_catalog(), ingest.read_history()) == []


def test_setup_loads_once_and_again_only_when_the_files_change(db, index, monkeypatch):
    assert ingest.setup(db).startswith("loaded")
    assert index.count("test_items").count == _count(db, Item, Item.kind.in_(("topic", "tool", "followup")))
    assert index.count("test_subjects").count == 8
    assert ingest.setup(db) == "data unchanged" and _count(db, Ingest) == 1
    monkeypatch.setattr(ingest, "fingerprint", lambda: "other files")
    assert ingest.setup(db).startswith("loaded") and _count(db, Ingest) == 2


def test_setup_finishes_an_index_an_earlier_start_left_undone(db, index):
    ingest.ingest(db)  # loaded, and the start ran out of time before anything was embedded
    assert not index.collection_exists("test_items")
    searchable = _count(db, Item, Item.kind != "takeaway")  # takeaways have no catalog: they are not searched
    assert ingest.setup(db) == f"data unchanged; finished its index: {searchable} items, 8 past subjects"
    assert _count(db, Item, Item.index_dirty, Item.kind != "takeaway") == 0
    assert ingest.setup(db) == "data unchanged"


def test_in_the_demo_new_data_clears_the_drafts_made_from_the_old(client, db, monkeypatch):
    p = drafted(client)
    monkeypatch.setattr(ingest, "fingerprint", lambda: "other files")
    ingest.setup(db)
    assert client.get(f"/api/proposals/{p['id']}").status_code == 200  # a firm's own deployment keeps its drafts
    monkeypatch.setattr(get_settings(), "demo_mode", True)
    monkeypatch.setattr(ingest, "fingerprint", lambda: "newer files")
    ingest.setup(db)
    assert _count(db, Proposal, Proposal.status != "historical") == 0
