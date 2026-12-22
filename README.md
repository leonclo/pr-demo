# Proposal assistant

Drafts the structured parts of a proposal from a short brief, the way the firm itself would: mostly out of its own
catalog of reusable items and out of what it wrote for similar jobs before.

A firm is a folder of configuration and data. The firm in this repo, **Aldervane Mechanical**, is a made-up commercial
HVAC contractor that answers bid requests: paste the scope of an RFP and get win themes, a scope of work, equipment,
clarifications and exclusions, reference projects and credentials, each item marked with where it comes from. All of
its data is invented.

## What this demo leaves out

This repo is the public demo of a private tool built for a real firm's proposals. The private version has an ETL
layer that is not included here, because it encodes that firm's business rules:

- **Scheduled ETL.** Scheduled jobs extract the firm's 700+ past proposals, kept as Excel files, and load them into
  Postgres.
- **Deduplication and fuzzy matching.** Along the way, records that refer to the same thing under different
  spellings are matched to one another, and duplicates are removed.

In this repo, two invented data files (`catalog.toml` and `history.jsonl`) take the place of that pipeline.
Retrieval was evaluated on 100 held-out proposals from the firm's real data, which is not published here either.

## How a draft is made

```mermaid
graph LR
    subgraph Ingest
        A["catalog.toml<br/>history.jsonl"]:::input -->|ingest| B[("Postgres<br/>items, categories<br/>past proposals")]:::store
        B -->|index| C[("Qdrant<br/>items: dense vector + BM25<br/>subjects: one vector per proposal")]:::store
    end

    subgraph Query
        D[brief]:::input --> E["<b>1 parse</b><br/>Claude"]:::step
        E --> F["<b>2 search</b><br/>similar past proposals (vectors)<br/>+ catalog items (hybrid)<br/>= candidates, each with its source"]:::step
        F --> G["<b>3 pick</b><br/>Claude"]:::step
        G --> H["review, revise, download"]:::output
    end

    C -.-> F
    B -.-> F

    classDef input fill:#f7f7f7,stroke:#999,color:#333
    classDef store fill:#eaf3ea,stroke:#6a8f6a,color:#243
    classDef step fill:#eef,stroke:#669,color:#223
    classDef output fill:#fff4e6,stroke:#c89,color:#532
```

<!-- ```
firm's data files ──ingest──▶ Postgres ──index──▶ Qdrant
 catalog.toml                  items, categories,    items:    dense vector + BM25 per item
 history.jsonl                 past proposals        subjects: one vector per past proposal

brief ─▶ 1 read ─▶ 2 search ─────────────────────────▶ 3 pick ─▶ review, revise, download
         Claude     similar past proposals (vectors)     Claude
                    + catalog items (hybrid search)
                    = candidates, each with its source
``` -->

1. **Read.** Claude reads the brief and answers in a fixed schema: the brief's categories (from the firm's taxonomy,
   with a confidence each), its themes, and what the client will judge it on (`app/draft/extraction.py`).
2. **Search.** The brief is embedded in the same shape as the past proposals, and the nearest ones are found. Per
   item type, a pool of candidates is built: the catalog's items for the brief's categories, hybrid search hits
   (dense + BM25, fused), items the similar past proposals used, and each category's staples ("used in 60% of
   Central Plant proposals"). Every candidate carries its provenance (`app/draft/retrieval.py`, `history.py`).
3. **Pick.** Claude sees the brief and the candidates and returns one ordered list per section: `#<id>` picks a
   candidate, any other text is a new item of its own, kept and marked as such. Item types can refuse new items
   (reference projects and credentials are never made up) (`app/draft/curation.py`).
4. **Review.** The draft opens in the editor: tick, reorder, remove, add from the suggestions or by searching the
   catalog, ask for a revision in words (the picking runs again on the same candidates), download as `.xlsx`.

The "Under the hood" page of the app shows the other side of this: what was loaded, what the index holds, a map of
the past proposals by their embeddings, and the prompts word for word.

## What is where

```
app/
  models.py          the schema (one baseline migration in alembic/)
  ingest.py          the firm's data files -> Postgres; `setup` loads and indexes only when the files changed
  search/            embeddings, the items index (hybrid), the past-proposals index and its map
  draft/             the four steps above, and service.py which runs them and stores the result
  firm.py            the firm's profile: what things are called, which item types and parts exist
  api.py             the routes the browser uses        admin.py, admin_edit.py   under the hood, spend, prompts
  demo/              the public demo: anonymous visitors, caps, sample drafts
firms/demo/          the demo firm: profile, categories, prompts, house rules, data   (firms/README.md)
tests/               offline suite on a second, deliberately different made-up firm (tests/firm)
web/                 React front end (built into app/static)
```

Nothing under `app/` names a domain. Item types, parts, field labels, prompt wording and data all come from the
firm's folder, and the test suite runs on a firm that shares nothing with the demo one.

## Run it locally

Needs Python 3.13, Node 24 and Docker.

```bash
cp .env.example .env            # set ANTHROPIC_API_KEY and HF_TOKEN (the embedding model is gated on Hugging Face)
make setup                      # venv, dependencies, front-end build        (Windows: tasks\setup.cmd)
make dev                        # Postgres + Qdrant, migrate, load and index the firm's data, run on :8000
```

The first `make dev` downloads the embedding model (about 1.3 GB) and embeds the demo firm's 579 items and 79 past
proposals, which takes a minute or two on a laptop. Later starts find the data unchanged and skip both.

```bash
make test                       # offline: stand-ins for Claude and the embedding model, an in-memory index
make check                      # is the firm's folder valid?
python -m app.cli --help        # setup, migrate, check, ingest, index, search, ensure-models, demo-samples
```

Sign-in is off locally (the user is "dev@localhost" and may open the admin page). For a deployment set the Google
OAuth variables in `.env.example`; `APP_ENV=production` refuses to start without them.

## Your own firm

Copy `firms/demo`, change `profile.toml`, the prompts and the two data files, point `FIRM_DIR` at the folder and run
`python -m app.cli check`, then `setup`. `firms/README.md` documents every key and both file formats.

## Deploying

`Dockerfile` builds the app; a start runs `ensure-models`, `setup` and the server, so a deployment is a database, a
Qdrant, a volume at `/models` and the variables in `.env.example`. `DEMO.md` is the runbook for the public demo.

## Limits

- One firm per deployment: the profile is read once at start. Several firms are several deployments (they can share
  a Qdrant through `QDRANT_PREFIX`).
- The engine picks lists of short items. It does not reuse paragraphs of past proposals.
- Data flows one way: the files are the source, loaded on change. Proposals drafted in the app do not become past
  proposals by themselves.
