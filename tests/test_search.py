"""Vectors out: what is embedded, and what the two indexes return."""

from sqlalchemy import select

from app.models import Item, Proposal, Subject
from app.search import items, subjects


def _item(db, text: str) -> Item:
    return db.scalar(select(Item).where(Item.text == text))


def test_an_item_is_embedded_with_its_type_and_categories(db, loaded):
    pair = _item(db, "Pair exercises")
    used_in = items.history_categories(db, [pair.id])[pair.id]
    assert used_in == {"data", "ops"}  # the categories of the past subjects that used it
    catalog = {link.category.slug for link in pair.category_links}
    assert items.dense_text(pair, catalog | used_in) == (
        "topic: Pair exercises (categories: Data & Analytics, Design, Leadership, Operations, Writing)")
    assert items.dense_text(_item(db, "Spreadsheets"), set()) == "tool: Spreadsheets"


def test_only_catalog_and_history_items_of_searchable_types_are_indexed(db, loaded, index):
    indexed = {p.id for p in index.scroll("test_items", limit=200)[0]}
    assert _item(db, "Reading a chart").id in indexed and _item(db, "Pivot tables for everyone").id in indexed
    assert _item(db, "A one-page chart checklist").id not in indexed  # takeaways: no catalog, not searched
    payload = index.retrieve("test_items", [_item(db, "Pair exercises").id])[0].payload
    assert payload["kind"] == "topic" and payload["source"] == "catalog"
    assert payload["catalog_categories"] == ["data", "design", "leadership", "writing"]
    assert payload["categories"] == ["data", "design", "leadership", "ops", "writing"]


def test_search_stays_within_an_item_type_and_boosts_the_categories(loaded):
    hits = items.search("topic", "reading a chart")
    assert hits[0].text == "Reading a chart" and {h.kind for h in hits} == {"topic"}
    assert "Spreadsheets" in [h.text for h in items.search("tool", "spreadsheets")]
    # the same query, with and without the categories: in-category items rise, the best match stays reachable
    feedback = [h.text for h in items.search("topic", "feedback and editing", categories=["writing"])][:3]
    assert "Editing your own draft" in feedback and "Giving feedback" in feedback


def test_reindex_resumes_and_a_changed_item_is_embedded_again(db, loaded, index):
    assert items.index_dirty(db) == 0  # nothing changed: nothing embedded
    item = _item(db, "Reading a chart")
    item.text, item.index_dirty = "Reading a chart well", True
    db.commit()
    assert items.index_dirty(db) == 1
    assert index.retrieve("test_items", [item.id])[0].payload["text"] == "Reading a chart well"
    assert subjects.reindex(db, resume=True) == 0
    index.delete("test_subjects", points_selector=[db.scalar(select(Subject.id).limit(1))])
    assert subjects.reindex(db, resume=True) == 1  # only the missing one


def test_a_past_subject_is_embedded_as_what_its_proposal_had(db, loaded):
    from sqlalchemy.orm import selectinload

    from app.models import Part, PartItem

    subject = db.scalar(select(Subject).where(Subject.title == "Charts for the sales team"))
    parts = db.scalars(select(Part).where(Part.subject_id == subject.id)
                       .options(selectinload(Part.items).selectinload(PartItem.item))).all()
    text = subjects.subject_text(subject, "Brindle Foods", parts)
    assert text.splitlines() == [
        "Workshop: Charts for the sales team",
        "Client: Brindle Foods",
        "Categories: Data & Analytics",
        "Summary: Sales managers want to read the weekly dashboards without help.",
        "Goals: Hands-on from the first hour; everyone leaves able to read the weekly dashboard",
        "Topics: Reading a chart; Asking a question of data; Pair exercises",
        "Tools: Spreadsheets",
        "Takeaways: A one-page chart checklist; Three questions to ask of any number",
        "Follow-ups: Office hours",
    ]
    assert "pat@brindle.test" not in text and "W-101" not in text  # header fields stay out of the index


def test_similar_past_subjects(db, loaded, index):
    found = subjects.similar_subjects("Workshop: reading charts and dashboards for managers", k=3,
                                      categories=["data"])
    assert all("data" in s.categories for s in found) and found[0].year >= 2024
    assert found[0].label == f"{found[0].title} ({found[0].client}, {found[0].year})"
    # fewer than k share the category: the rest is filled from everything
    assert len(subjects.similar_subjects("plain language", k=4, categories=["writing"])) == 4
    brindle = set(db.scalars(select(Proposal.id).where(Proposal.client == "Brindle Foods")))
    without = subjects.similar_subjects("charts for the sales team", k=8, exclude_proposal_ids=brindle)
    assert not {s.proposal_id for s in without} & brindle
    content = subjects.subject_content(db, found[0].subject_id)
    assert content["highlights"] and content["parts"][0]["label"] == "Workshop session"
    assert {"id", "text", "source"} == set(content["parts"][0]["sections"]["topic"][0])
    payload = index.retrieve("test_subjects", [found[0].subject_id])[0].payload
    assert set(payload) == {"subject_id", "proposal_id", "title", "client", "categories", "year", "kinds",
                            "embedding_model"}


def test_the_map_places_every_past_subject(loaded):
    picture = subjects.subject_map()
    assert len(picture["points"]) == 8 and all(0 <= p["x"] <= 1 and 0 <= p["y"] <= 1 for p in picture["points"])
    assert picture["categories"][0] == {"slug": "data", "name": "Data & Analytics", "count": 6}
