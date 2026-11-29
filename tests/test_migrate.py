"""`migrate` against a database made by an earlier, incompatible schema: the public demo's is rebuilt (it holds only
invented data and day-old drafts); anything else is left for its operator."""

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url

from app import cli
from app.config import get_settings


@pytest.fixture
def old_database(monkeypatch):
    """A throwaway database that an earlier version left at a revision this one doesn't know."""
    from app import db as app_db
    from app.search import items

    url = make_url(get_settings().database_url)
    name = f"{url.database}_migrate_test"
    admin = create_engine(url, isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text(f'drop database if exists "{name}"'))
        c.execute(text(f'create database "{name}"'))
    engine = create_engine(url.set(database=name))
    with engine.begin() as c:
        c.execute(text("create table alembic_version (version_num varchar(32) primary key)"))
        c.execute(text("insert into alembic_version values ('0000unknown')"))
        c.execute(text("create table old_things (id int primary key)"))
    monkeypatch.setattr(app_db, "engine", engine)
    monkeypatch.setattr(items, "get_qdrant", lambda: (_ for _ in ()).throw(ConnectionError("no index in this test")))
    yield engine
    engine.dispose()
    with admin.connect() as c:
        c.execute(text(f'drop database "{name}" with (force)'))


def test_an_unknown_schema_stops_the_migration(old_database):
    with pytest.raises(SystemExit, match="earlier, incompatible schema"):
        cli.cmd_migrate()
    assert inspect(old_database).has_table("old_things")  # untouched


def test_the_demo_rebuilds_a_database_from_an_earlier_schema(old_database, monkeypatch, capsys):
    monkeypatch.setattr(get_settings(), "demo_mode", True)
    cli.cmd_migrate()
    tables = set(inspect(old_database).get_table_names())
    assert "old_things" not in tables and {"subjects", "parts", "items", "ingests"} <= tables
    with old_database.connect() as c:
        assert c.scalar(text("select version_num from alembic_version")) == "0001"
    assert "rebuilding it" in capsys.readouterr().out
    cli.cmd_migrate()  # and a second start has nothing to do
