import pytest

from app.text import drop_near, near_duplicate, normalize_text


def test_normalize_is_the_items_identity():
    assert normalize_text("  Owner Training. ") == normalize_text("owner training") == "owner training"
    assert normalize_text("Bell & Gossett’s pumps") == "bell & gossett's pumps"


@pytest.mark.parametrize("a, b, mode, same", [
    ("rooftop unit replacement", "Replacement of rooftop units", "unordered", True),
    ("rooftop unit replacement", "Replacement of rooftop units", "ordered", False),
    ("Test & balance", "test and balance", "ordered", True),
    ("chiller plant", "boiler plant", "unordered", False),
    ("the", "of", "unordered", False),  # nothing but filler: never a duplicate
])
def test_near_duplicates(a, b, mode, same):
    assert near_duplicate(a, b, mode) is same


def test_drop_near_keeps_the_first():
    assert drop_near(["Owner training", "Training of owners", "Warranty"], "unordered", text=str) == [
        "Owner training", "Warranty"]
