"""Values changed on the admin page, in place of their defaults from the firm's files and environment variables.

A key is a dotted path: `prompts.curation.system`, `prompts.house_rules`, `anthropic_model`. Its value is the
newest `overrides` row of that key (None = back to the default); the older rows are its history. What may be changed,
and how each value is checked, is app/admin_edit.py's business: this module only stores and looks up.

The web app is one process: it reads the values on first use and again after each save. Other processes (the CLI)
read them when they first need one.
"""

import copy
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Override

_saved: dict[str, object] | None = None  # newest value per key; None until first use
_trial: ContextVar[dict[str, object] | None] = ContextVar("overrides_trial", default=None)


def newest(session: Session) -> dict[str, Override]:
    """The newest row per key, including keys set back to their default (value None)."""
    rows = session.scalars(select(Override).distinct(Override.key).order_by(Override.key, Override.id.desc()))
    return {row.key: row for row in rows}


def reload(session: Session) -> None:
    global _saved
    _saved = {key: row.value for key, row in newest(session).items() if row.value is not None}


def current() -> dict[str, object]:
    """Every changed value by key: the saved ones, with the values being tried out (`trying`) on top."""
    if _saved is None:
        from app.db import SessionLocal

        with SessionLocal() as session:
            reload(session)
    return {**_saved, **(_trial.get() or {})}


def get(key: str, default):
    return current().get(key, default)


def patched(prefix: str, base: dict) -> dict:
    """A copy of `base` (a config file as loaded) with each changed value under `prefix.` set at its dotted path."""
    out = copy.deepcopy(base)
    for key, value in current().items():
        if key.startswith(f"{prefix}."):
            *tables, leaf = key[len(prefix) + 1:].split(".")
            node = out
            for table in tables:
                node = node.setdefault(table, {})
            node[leaf] = value
    return out


def save(session: Session, key: str, value, edited_by: str | None) -> None:
    """A new value for `key` (None: back to its default)."""
    session.add(Override(key=key, value=value, edited_by=edited_by))
    session.commit()
    reload(session)


def history(session: Session, key: str | None = None, limit: int = 50) -> list[Override]:
    """The saved rows of one key, or of every key, newest first."""
    rows = select(Override).order_by(Override.id.desc()).limit(limit)
    return list(session.scalars(rows.where(Override.key == key) if key else rows))


@contextmanager
def trying(values: dict[str, object]) -> Iterator[None]:
    """Use `values` in place of the saved ones inside the block (this thread only), without saving anything."""
    token = _trial.set(values)
    try:
        yield
    finally:
        _trial.reset(token)
