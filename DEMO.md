# The public demo

A deployment of this app in demo mode on the made-up firm in `firms/demo`, **Aldervane Mechanical**, so the product
can be tried by anyone with the link.

## What the demo is

- **The firm** (`firms/demo/`): a made-up commercial HVAC contractor answering bid requests. Six item types (scope
  of work, equipment and manufacturers, clarifications and exclusions, reference projects, licenses and
  certifications, maintenance tasks) in three parts (technical approach, qualifications, maintenance plan), 18
  categories, its own prompt wording and house rules.
- **Its data** (`firms/demo/data/`), all invented: a catalog of ranked lists per category, 79 past bids for invented
  owners in invented towns, three sample briefs and a starter brief that pre-fills the form. Real names appear only
  as equipment manufacturers, product lines and industry credentials.
- **The pipeline is the real one**: read the brief, search the index, pick from the candidates, review, revise.
- **Visitors** are anonymous, behind an optional bot check or shared password. The home page leads with a finished
  sample; each visitor sees only their own drafts plus a copy of each sample. Past proposals and other visitors'
  drafts are out of reach. Drafts and revisions are capped per visitor (6 a day, one per project drafted) and in
  total (60 a day); visitor drafts are deleted after 24 hours.
- **Under the hood** is open to visitors, read-only: what the index holds, a search over the past bids by meaning,
  the map of the past bids, and the prompts.
- **Off in the demo**: sign-in, the admin page (use, spend, settings, editing the prompts), contact fields, API docs.

## Run it locally

Compose Postgres and Qdrant as usual, then (bash, from the repo root):

```bash
export DEMO_MODE=true QDRANT_PREFIX=demo_ HF_HUB_OFFLINE=1
python -m app.cli setup              # migrate, load and index the demo firm's data (a minute or two; then a no-op)
(cd web && npm run build)
uvicorn app.main:app --port 8010     # http://localhost:8010; the samples are drafted in the background (needs
                                     # ANTHROPIC_API_KEY; about two minutes), or: python -m app.cli demo-samples
```

## Deploy on Railway

1. **New project** → Deploy from GitHub repo → this repo and the branch to deploy.
2. Add **Postgres** to the project, and a Qdrant: a Qdrant service in the same project (Railway's template, with a
   volume) or a Qdrant Cloud cluster.
3. On the app service:
   - Variables:
     - `RAILWAY_DOCKERFILE_PATH=Dockerfile.demo` (it sets `DEMO_MODE=true`, `FIRM_DIR=firms/demo`, `QDRANT_PREFIX=demo_`)
     - `DATABASE_URL=${{Postgres.DATABASE_URL}}`
     - `QDRANT_URL`, and `QDRANT_API_KEY` if it has one
     - `ANTHROPIC_API_KEY`: a key in its own workspace, with a monthly spend limit on that workspace in the Claude
       Console. Limits are per workspace, not per key, and the Default workspace can't have one.
     - `HF_TOKEN`: downloads the embedding model on the first start
     - `SESSION_SECRET`: a long random string
     - `PUBLIC_BASE_URL=https://<its domain>`
     - `TURNSTILE_SITE_KEY`, `TURNSTILE_SECRET_KEY`: the bot check, see below
     - optional: `DEMO_DAILY_DRAFTS` (60), `DEMO_VISITOR_DRAFTS` (6), `DEMO_RETENTION_HOURS` (24), `DEMO_PASSWORD`
       (a shared password instead of the bot check; it wins if both are set)
   - A **volume** mounted at `/models` (3 GB).
   - Memory: 2 GB (the embedding model runs in process).
   - Healthcheck path `/api/health`, timeout **600 s**: the first start downloads the model, then loads and indexes
     the data.
   - A public domain (Settings → Networking).
4. Every start, in order: the models (downloaded if missing), `setup` (migrate; load and index the data if its files
   changed), the server, then the sample drafts in the background if there are none (about two minutes; they
   appear on the home page when done). If they fail (no key yet), run `python -m app.cli demo-samples` once the key
   is set.
   - If a start runs out of healthcheck time while indexing, redeploy: every finished batch is kept, and `setup`
     embeds only the rest (`data unchanged; finished its index: …`).
   - The log line `embedding on N CPU threads (…)` shows the threads torch uses, capped at the container's CPU
     quota.

**Changing the data.** Edit the files under `firms/demo` and deploy. `setup` sees that they changed, replaces the
catalog and the past bids, rebuilds the index, clears the visitors' drafts and the samples, and the samples are
drafted again.

**A database from an earlier version.** If the database was made by a schema this version doesn't know, `setup`
rebuilds it (and clears the old search collections) instead of failing. This happens only in demo mode, where the
database holds nothing but invented data and day-old drafts.

**The bot check.** A new visitor passes Cloudflare Turnstile once; most people don't have to click anything. Until then
the app's API answers 401, so crawlers and scripts can't start drafts, make sample copies or run searches. The session
cookie remembers the pass for 14 days.

1. Cloudflare dashboard → Turnstile → Add widget (free; works without any other Cloudflare service).
2. Hostname: the demo's domain with no `https://`, e.g. `<name>.up.railway.app`. Widget mode: Managed.
3. Set both keys on Railway. With only one set, the deploy refuses to start and the previous one stays live.
4. Check it in a private window: a browser that already has a session cookie skips the check.

Visitors whose browser blocks `challenges.cloudflare.com` (some ad blockers) see a message and can't get in. If
Cloudflare is down, nobody new can get in; set `DEMO_PASSWORD` to open the demo without it.

To try it locally, use Cloudflare's test keys, which work on localhost: `TURNSTILE_SITE_KEY=1x00000000000000000000AA`
with `TURNSTILE_SECRET_KEY=1x0000000000000000000000000000000AA` always passes;
`TURNSTILE_SECRET_KEY=2x0000000000000000000000000000000AA` always fails.

**Cost.** Each project drafted is two Claude calls (reading, picking), and each revision is one picking call. The
daily cap bounds the number of calls; limits in `app/api.py` bound their size (300 characters for a one-line field,
2,000 for client requests and revision notes, 5,000 for a summary or a text box, 60 items per section, 12 projects
per proposal). The cost per draft has not been measured on this firm's data yet: look at the admin page's spend
figures after the first drafts, and set a monthly spend limit on the demo's workspace either way.
