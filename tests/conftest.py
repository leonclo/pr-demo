"""The suite runs offline against a small made-up firm (tests/firm), a throwaway `<db>_test` database next to the
dev one (needs the compose Postgres) and an in-memory search index. Claude and the embedding model are stand-ins."""

import hashlib
import os
import re

os.environ["FIRM_DIR"] = "tests/firm"  # before the app is imported: the firm is read once, at import
os.environ["DEMO_MODE"] = "false"
os.environ["QDRANT_PREFIX"] = "test_"

import pytest  # noqa: E402
from qdrant_client import models as qm  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.db import Base  # noqa: E402

DIM = 96


def _words(s: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", s.lower())


def _slot(word: str, size: int) -> int:
    return int(hashlib.md5(word.encode()).hexdigest(), 16) % size


class FakeEmbedder:
    """Bag-of-words vectors: texts sharing words are close. Deterministic, no model."""

    name, dim = "fake@96", DIM

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        out = []
        for t in texts:
            v = [0.0] * DIM
            for w in _words(t):
                v[_slot(w, DIM)] += 1.0
            norm = sum(x * x for x in v) ** 0.5 or 1.0
            out.append([x / norm for x in v])
        return out

    embed_queries = embed_documents


def _sparse(s: str) -> qm.SparseVector:
    counts: dict[int, float] = {}
    for w in _words(s):
        counts[_slot(w, 50_000)] = counts.get(_slot(w, 50_000), 0.0) + 1.0
    return qm.SparseVector(indices=list(counts), values=list(counts.values()))


@pytest.fixture(scope="session")
def test_engine():
    from app import models  # noqa: F401

    url = make_url(get_settings().database_url)
    test_url = url.set(database=f"{url.database}_test")
    admin = create_engine(url, isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as c:
            if not c.scalar(text("select 1 from pg_database where datname = :n"), {"n": test_url.database}):
                c.execute(text(f'create database "{test_url.database}"'))
    except Exception as e:  # pragma: no cover
        pytest.skip(f"Postgres not available: {e}")
    engine = create_engine(test_url)
    with engine.begin() as c:  # reset everything, including tables this checkout's models don't know about
        c.execute(text("drop schema public cascade; create schema public"))
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def db(test_engine, monkeypatch):
    """A session on the empty test database. The app's own sessions (Claude call log, overrides) use it too."""
    from app import db as app_db
    from app import llm, overrides
    from app.demo import visitors

    with Session(test_engine, expire_on_commit=False) as s:
        for t in reversed(Base.metadata.sorted_tables):
            s.execute(t.delete())
        s.commit()
        factory = lambda: Session(test_engine, expire_on_commit=False)  # noqa: E731
        for module in (app_db, llm):
            monkeypatch.setattr(module, "SessionLocal", factory)
        monkeypatch.setattr(overrides, "_saved", {})  # start from the firm's files
        monkeypatch.setattr(visitors, "start_cleanup", lambda *a, **k: None)
        yield s


@pytest.fixture
def index(monkeypatch):
    """An in-memory search index with stand-in embeddings."""
    from qdrant_client import QdrantClient

    from app.search import items, subjects

    client = QdrantClient(":memory:")
    for module in (items, subjects):
        monkeypatch.setattr(module, "get_qdrant", lambda: client)
        monkeypatch.setattr(module, "get_embedder", lambda: FakeEmbedder())
    monkeypatch.setattr(items, "sparse_documents", lambda texts: [_sparse(t) for t in texts])
    monkeypatch.setattr(items, "sparse_query", _sparse)
    subjects._subject_map.cache_clear()
    return client


@pytest.fixture
def loaded(db, index):
    """The test firm's catalog and past proposals, loaded and indexed."""
    from app import ingest

    counts = ingest.ingest(db)
    ingest.index(db)
    return counts


class FakeClaude:
    """Answers both calls from the prompt it was given: categories by the words of the brief, and for the picking
    the first candidates of each pool. `calls` keeps every (purpose, system, user) for tests to read; `answers`
    overrides a field of the next answers."""

    WORDS = {"data": ("dashboard", "chart", "report", "data", "numbers", "spreadsheet"),
             "writing": ("language", "editor", "draft", "writing"), "leadership": ("feedback", "meeting", "leads"),
             "design": ("sketch", "design"), "ops": ("runbook", "checklist")}

    def __init__(self):
        self.calls: list[tuple[str, str, str]] = []
        self.answers: dict[str, list[str]] = {}

    def __call__(self, purpose, system, user, output, *, proposal_id=None, **_):
        from app.db import SessionLocal
        from app.models import LLMCall

        self.calls.append((purpose, system, user))
        with SessionLocal() as s:  # the caps and the spend figures read llm_calls
            s.add(LLMCall(purpose=purpose, proposal_id=proposal_id, model="claude-sonnet-5-5", prompt_hash="x",
                          latency_ms=1, input_tokens=1000, output_tokens=100, cache_read_tokens=0))
            s.commit()
        if purpose == "extract":
            brief = user.split("Request:")[-1].lower()
            picked = [c for c, words in self.WORDS.items() if any(w in brief for w in words)][:2] or ["data"]
            return output(categories=[{"slug": c, "confidence": 0.9 - 0.3 * i} for i, c in enumerate(picked)],
                          themes=["reading charts"], priorities=["hands-on practice"],
                          suggested_highlights=["everyone can read the dashboard"])
        pools: dict[str, list[str]] = {}
        heading = None
        for line in user.splitlines():
            if m := re.match(r"## (.+) candidates", line):
                heading = m.group(1)
            elif heading and (m := re.match(r"(#L?\d+) ", line)):
                pools.setdefault(heading, []).append(m.group(1))
        from app.firm import FIRM

        answer = {"highlights": pools.get("GOAL", [])[:2],
                  **{t.key: pools.get(t.label.upper(), [])[: t.target] for t in FIRM.items}}
        return output(**{**answer, **self.answers})

    def last(self, purpose: str) -> tuple[str, str]:
        return next((system, user) for p, system, user in reversed(self.calls) if p == purpose)


@pytest.fixture
def claude(monkeypatch):
    from app.draft import curation, extraction

    fake = FakeClaude()
    monkeypatch.setattr(curation, "structured", fake)
    monkeypatch.setattr(extraction, "structured", fake)
    return fake


@pytest.fixture
def client(db, loaded, claude):
    """The app with sign-in off (the dev user, who is an admin), on the loaded test database."""
    from fastapi.testclient import TestClient

    from app.db import get_session
    from app.main import app

    app.dependency_overrides[get_session] = lambda: db
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def demo(monkeypatch):
    """The public demo's mode: anonymous visitors."""
    monkeypatch.setattr(get_settings(), "demo_mode", True)


BRIEF = {"title": "Dashboards for store managers",
         "summary": "Store managers get a weekly dashboard and mostly ignore it. They should read the charts.",
         "details": {"audience": "30 store managers"}}


def new_proposal(client, **over) -> dict:
    body = {"subjects": [BRIEF], "client": "Fennel Grocers", "parts": ["session", "coaching"], **over}
    r = client.post("/api/proposals", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def drafted(client, **over) -> dict:
    p = new_proposal(client, **over)
    r = client.post(f"/api/proposals/{p['id']}/draft")
    assert r.status_code == 200, r.text
    return r.json()
