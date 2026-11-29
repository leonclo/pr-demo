"""Command-line entry points: `python -m app.cli <command>`.

    setup            every start of a deployment: migrate, then load and index the firm's data if its files changed
    migrate          bring the database schema up to date
    check            read the firm's folder (profile, categories, data files) and say what is wrong with it
    ingest           load the firm's data files into Postgres (catalog and past proposals)
    index            embed what is not in the search index yet; --full rebuilds both collections
    search           try the items index: python -m app.cli search "<item type>:<text>" --categories <slug>,<slug>
    ensure-models    make sure the embedding models are on disk (downloads them on a first start)
    demo-samples     demo only: draft the sample briefs again
"""

import argparse
import logging
import sys


def cmd_migrate(_args=None) -> None:
    from alembic import command
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    from sqlalchemy import inspect, text

    from app.config import ROOT, get_settings
    from app.db import engine

    config = Config(str(ROOT / "alembic.ini"))
    # A database from before this schema's baseline can't be migrated. The public demo's holds only invented data
    # and visitors' day-old drafts, so there it is rebuilt; anywhere else that is the operator's call.
    known = {r.revision for r in ScriptDirectory.from_config(config).walk_revisions()}
    with engine.begin() as conn:
        has_version = inspect(conn).has_table("alembic_version")
        current = conn.scalar(text("select version_num from alembic_version")) if has_version else None
        if current is not None and current not in known:
            if not get_settings().demo_mode:
                sys.exit(f"this database is at revision {current}, which this version does not know. It was made by "
                         "an earlier, incompatible schema: point DATABASE_URL at an empty database.")
            print(f"demo: the database is from an earlier schema ({current}): rebuilding it", flush=True)
            conn.execute(text("drop schema public cascade"))
            conn.execute(text("create schema public"))
            _drop_collections(get_settings().qdrant_prefix)
    command.upgrade(config, "head")


def _drop_collections(prefix: str) -> None:
    """The search index of an earlier schema, including the collection name it used for past proposals."""
    from app.search.items import get_qdrant

    try:
        client = get_qdrant()
        for name in (f"{prefix}items", f"{prefix}subjects", f"{prefix}proposals"):
            if client.collection_exists(name):
                client.delete_collection(name)
    except Exception as e:  # the next data load rebuilds what it needs anyway
        print(f"could not clear the old search index: {e}", flush=True)


def cmd_check(_args=None) -> None:
    from app import ingest
    from app.firm import FIRM  # reading the profile raises on what is wrong with it

    found = ingest.problems(ingest.read_catalog(), ingest.read_history())
    if found:
        sys.exit("\n".join(found))
    print(f"{FIRM.name}: {len(FIRM.items)} item types, {len(FIRM.parts)} parts, {len(FIRM.categories)} categories; "
          f"{len(ingest.read_history())} past proposals. The data files can be loaded.")


def cmd_ingest(_args=None) -> None:
    from app import ingest
    from app.db import SessionLocal
    from app.search import items, subjects

    items.drop()  # the index is rebuilt from the new data: run `index` next
    subjects.drop()
    with SessionLocal() as s:
        print(ingest.ingest(s))


def cmd_index(args) -> None:
    from app import ingest
    from app.db import SessionLocal
    from app.search import items, subjects

    with SessionLocal() as s:
        done = (items.reindex(s), subjects.reindex(s)) if args.full else ingest.index(s)
    print(f"indexed {done[0]} items, {done[1]} past subjects")


def cmd_setup(_args=None) -> None:
    from app import ingest
    from app.db import SessionLocal

    cmd_migrate()
    with SessionLocal() as s:
        print(ingest.setup(s), flush=True)


def cmd_search(args) -> None:
    from app.search.items import search

    kind, _, query = (args.query or "").partition(":")
    for hit in search(kind.strip(), query.strip(), categories=args.categories.split(",") if args.categories else None,
                      k=15):
        print(f"{hit.score:.3f}  {hit.text}  [{', '.join(hit.categories)}]")


def cmd_ensure_models(_args=None) -> None:
    """Make sure the embedding + BM25 models are on disk (HF_HOME / FASTEMBED_CACHE_PATH); download if missing.

    A first start on a fresh volume downloads about 1.3 GB using HF_TOKEN; later starts find them on the volume.
    """
    import os

    from huggingface_hub import snapshot_download
    from huggingface_hub.errors import LocalEntryNotFoundError

    from app.config import get_settings

    s = get_settings()
    if s.embeddings_provider != "gemma":
        print(f"EMBEDDINGS_PROVIDER={s.embeddings_provider}: no local dense model needed")
    else:
        try:
            snapshot_download(s.embeddings_model, local_files_only=True)
            print(f"{s.embeddings_model}: present")
        except LocalEntryNotFoundError:
            if not s.hf_token:
                sys.exit(f"{s.embeddings_model} is not on disk and HF_TOKEN is not set: cannot download it")
            print(f"{s.embeddings_model}: downloading (first start)...", flush=True)
            snapshot_download(s.embeddings_model, token=s.hf_token,
                              ignore_patterns=["*.onnx", "onnx/*", "*.gguf", "*.bin", "*.h5", "*.msgpack"])
    from fastembed import SparseTextEmbedding

    SparseTextEmbedding("Qdrant/bm25", cache_dir=os.environ.get("FASTEMBED_CACHE_PATH"))  # tiny; fetched if missing
    print("Qdrant/bm25: present")


def cmd_demo_samples(_args=None) -> None:
    from app.db import SessionLocal
    from app.demo.samples import draft_samples

    with SessionLocal() as s:
        for line in draft_samples(s):
            print(line)


COMMANDS = {
    "check": cmd_check,
    "demo-samples": cmd_demo_samples,
    "ensure-models": cmd_ensure_models,
    "index": cmd_index,
    "ingest": cmd_ingest,
    "migrate": cmd_migrate,
    "search": cmd_search,
    "setup": cmd_setup,
}


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    parser = argparse.ArgumentParser(prog="app.cli", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=sorted(COMMANDS))
    parser.add_argument("query", nargs="?", help="search: '<item type>:<query text>'")
    parser.add_argument("--categories", help="search: comma-separated category slugs to boost")
    parser.add_argument("--full", action="store_true", help="index: rebuild both collections from scratch")
    args = parser.parse_args(argv)
    COMMANDS[args.command](args)


if __name__ == "__main__":
    main()
