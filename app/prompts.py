"""Prompt text: the firm's wording, kept out of the code.

FIRM_DIR/prompts.toml holds the entries (`render("curation.subject", subject=...)` returns one with its $placeholders
filled); FIRM_DIR/house_rules.md is the entry `house_rules`. An entry edited on the admin page (app/overrides.py,
key `prompts.<path>`) takes the place of the file's. Text is looked up when a call is made, never at import.
"""

import tomllib
from functools import lru_cache
from string import Template

from app import overrides
from app.config import firm_path


@lru_cache
def files() -> dict:
    """The entries as the files have them."""
    with open(firm_path("prompts.toml"), "rb") as f:
        return {**tomllib.load(f), "house_rules": firm_path("house_rules.md").read_text(encoding="utf-8")}


def prompts() -> dict:
    return overrides.patched("prompts", files())


def text(path: str):
    """'curation.system' -> the entry (a string, or a table of them)."""
    node = prompts()
    for part in path.split("."):
        node = node[part]
    return node


def render(path: str, **values) -> str:
    return Template(text(path)).safe_substitute(**values)
