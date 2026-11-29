"""What can be changed on the admin page, stored by app/overrides.py: the Claude model that drafts, and the prompt
text (the house rules and every entry of prompts.toml).

Each has a default (the file, or an environment variable); a value saved here takes its place at once, is checked
before it is saved, and can be set back. Every change is kept, with who made it. The prompt text can be read by
anyone who can open the "under the hood" page; saving and trying edits is for admins.
"""

import re
from dataclasses import asdict, dataclass
from string import Template
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app import overrides
from app.admin import inside, llm_prices, require_admin
from app.config import get_settings
from app.db import get_session
from app.firm import FIRM
from app.prompts import files as prompt_files

router = APIRouter(prefix="/api/admin", dependencies=[Depends(require_admin)])
SessionDep = Annotated[Session, Depends(get_session)]
UserDep = Annotated[dict, Depends(require_admin)]


@dataclass(frozen=True)
class Setting:
    key: str
    label: str
    kind: str  # choice
    default: object
    options: list[str] | None = None  # the values to pick from


def settings() -> list[Setting]:
    # a model the app has a price for (app/llm_prices.toml), so its spend can be shown
    return [Setting("anthropic_model", "Claude model for drafts", "choice", get_settings().anthropic_model,
                    sorted(llm_prices()))]


def texts() -> dict[str, str]:
    """Every editable piece of prompt text by key, as the files have it. The `settings` tables of prompts.toml are
    switches for the code, not wording, and are left out."""
    out: dict[str, str] = {}

    def walk(table: dict, path: tuple[str, ...]) -> None:
        for name, entry in table.items():
            if isinstance(entry, dict):
                if name != "settings":
                    walk(entry, (*path, name))
            else:
                out[".".join((*path, name))] = entry

    walk(prompt_files(), ("prompts",))
    return out


def placeholders(text: str) -> list[str]:
    """The $names the app fills in. HTML comments don't count: they are notes for whoever edits the text and never
    reach Claude."""
    return sorted(set(Template(re.sub(r"<!--.*?-->", "", text, flags=re.S)).get_identifiers()))


def problem(key: str, value) -> str | None:
    """Why `value` can't be saved for `key`, in words for the page; None when it can. A value of None (back to the
    default) is fine for anything editable."""
    default = texts().get(key)
    setting = next((s for s in settings() if s.key == key), None)
    if default is None and setting is None:
        return "This can't be changed here."
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        return "The text can't be empty." if default is not None else "Choose a value."
    if default is not None:
        missing = sorted(set(placeholders(default)) - set(placeholders(value)))
        added = sorted(set(placeholders(value)) - set(placeholders(default)))
        return " ".join([
            *([f"Missing {', '.join(f'${p}' for p in missing)}: the app fills in every $name of the built-in text, so "
               "none can be dropped."] if missing else []),
            *([f"The app has no value for {', '.join(f'${p}' for p in added)}. To write a plain dollar sign before a "
               "word, double it ($$word)."] if added else [])]) or None
    if setting.options is not None and value not in setting.options:
        return f"Choose one of: {', '.join(setting.options)}."
    return None


def _change(row) -> dict | None:
    """Who last changed a key and when; None while it is at its default."""
    if row is None or row.value is None:
        return None
    return {"by": row.edited_by, "at": row.edited_at.isoformat()}


@router.get("/settings")
def get_settings_page(session: SessionDep) -> dict:
    """The settings with their value in force, and the latest changes to anything editable (settings and texts)."""
    newest, values = overrides.newest(session), overrides.current()
    listed = settings()
    labels = {s.key: s.label for s in listed} | {key: key.removeprefix("prompts.") for key in texts()}
    return {
        "settings": [{**asdict(s), "value": values.get(s.key, s.default), "changed": _change(newest.get(s.key))}
                     for s in listed],
        # a text's value is long: the log only says that it was edited
        "log": [{"label": labels.get(row.key, row.key), "at": row.edited_at.isoformat(), "by": row.edited_by,
                 "value": None if row.value is None else "edited" if row.key in texts() else row.value}
                for row in overrides.history(session, limit=30)],
    }


@inside.get("/texts")
def get_texts(session: SessionDep) -> list[dict]:
    """The prompt text in force (read-only here: what Claude is told, for anyone curious)."""
    newest, values = overrides.newest(session), overrides.current()
    return [{"key": key, "default": default, "value": values.get(key, default),
             "placeholders": placeholders(default), "changed": _change(newest.get(key))}
            for key, default in texts().items()]


@router.get("/history")
def get_history(key: str, session: SessionDep) -> list[dict]:
    """Every saved version of one key, newest first (value None: it was set back to its default)."""
    return [{"id": row.id, "value": row.value, "by": row.edited_by, "at": row.edited_at.isoformat()}
            for row in overrides.history(session, key)]


class Change(BaseModel):
    key: str
    value: Any = None  # None: back to the default


@router.put("/overrides")
def put_override(body: Change, session: SessionDep, user: UserDep) -> dict:
    if why := problem(body.key, body.value):
        raise HTTPException(422, why)
    overrides.save(session, body.key, body.value, user.get("email"))
    return {"ok": True}


class Trial(BaseModel):
    key: str
    value: str
    proposal_id: int


@router.post("/texts/try")
def try_text(body: Trial, session: SessionDep) -> dict:
    """A drafted subject as it stands, and as `value` in place of the saved text would draft it. The subject's
    picking runs once more on what its draft retrieved (one Claude call); nothing is saved."""
    from app.draft.service import load_proposal, subject_parts, try_curation
    from app.llm import LLMError

    if why := problem(body.key, body.value):
        raise HTTPException(422, why)
    proposal = load_proposal(session, body.proposal_id)
    subject = next((s for s in proposal.subjects if "candidates" in (s.draft or {})), None) if proposal else None
    if subject is None:
        raise HTTPException(409, "Pick a proposal that has been drafted.")

    def block(highlights: list[str], sections: dict[str, list[str]]) -> str:
        lines = [f"{FIRM.highlights.label}:", *(f"- {x}" for x in highlights)]
        for t in FIRM.items:
            if sections.get(t.key):
                lines += ["", f"{t.label}:", *(f"- {x}" for x in sections[t.key])]
        return "\n".join(lines)

    selected: dict[str, list[str]] = {}
    for part in subject_parts(proposal, subject):
        for pi in part.items:
            if pi.selected:
                selected.setdefault(pi.section, []).append(pi.item.text)
    before = block(list(subject.highlights or []), selected)
    try:
        with overrides.trying({body.key: body.value}):
            curated = try_curation(session, proposal, subject)
        wanted = {s for kind in proposal.parts_requested for s in FIRM.sections_for(kind)}
        after = block(curated.highlights, {s: [it.text for it in items] for s, items in curated.chosen.items()
                                           if s in wanted})
    except LLMError as e:
        raise HTTPException(502, str(e)) from e
    finally:
        session.rollback()  # the new items the picking added to the session
    return {"title": subject.title, "before": before, "after": after}
