# A firm is a folder

`FIRM_DIR` points the app at one. `python -m app.cli check` reads it and says what is wrong; `python -m app.cli setup`
loads its data and builds the search index.

```
firms/<name>/
  profile.toml       what a proposal is about, the item types, the parts
  categories.toml    the taxonomy:   [slug]  name = "Display name"
  prompts.toml       what Claude is told, entry by entry
  house_rules.md     the firm's rules for a draft, part of the picking prompt
  data/
    catalog.toml     the firm's reusable items, per category
    history.jsonl    its past proposals
    samples.toml     optional, for the public demo: sample briefs and the brief that pre-fills the form
```

`firms/demo` is a complete example; `tests/firm` is a smaller one with a different shape.

## profile.toml

| Table | Keys |
|---|---|
| `[firm]` | `name`; `about` (one phrase, shown on the public demo's pages) |
| `[subject]` | What a proposal is about. `label`, `plural` ("Project", "Projects"), `title_label`, `summary_label`, `summary_hint` |
| `[[subject.field]]` | Extra fields of the subject: `key`, `label`, `hint`, `rows` (more than 1 makes a text box), `prompt` (its label when sent to Claude) |
| `[proposal]` | `client_label` ("Owner", "Client") |
| `[[proposal.field]]` | Header fields: `key`, `label`, `hint`, `private` (contact details: never sent to Claude, not collected in the public demo) |
| `[highlights]` | The bullets that open a subject's draft: `label`, `target` (how many, the opener included), `opener` (a fixed first bullet, optional), `description` (of the field in Claude's answer) |
| `[[item]]` | An item type, see below |
| `[[part]]` | A part a brief can ask for: `kind`, `label`, `sections` (item type keys), `priced` (has dates and an amount), `fixed` and `fixed_label` (lines every such part lists), `note` |
| `[parts]` | `label` (of the choice on the form), `default` (kinds ticked when none is chosen) |
| `[history]` | `recent_from`: past proposals from this year on count for staples and "used in N proposals" |

Every item type is a section of exactly one part.

### Item types

| Key | Meaning |
|---|---|
| `key` | Its name in the data files and in Claude's answer (a plain word) |
| `label`, `singular`, `plural` | The section's heading; the word in embedded text ("scope item: ..."); the word in prompt sentences |
| `description` | Of its field in Claude's answer |
| `searchable` | The catalog has lists of it, indexed for search. Without it, candidates come from past proposals only |
| `mode` | `catalog_first`: the catalog's items for the brief's categories lead the candidates. `peers`: catalog and past proposals are ranked together |
| `target` | How many to draft |
| `pool_size` | Candidates offered from past proposals, beyond the catalog's |
| `staples` | Catalog items filed under four or more categories that are always offered |
| `near_dupes` | `unordered` or `ordered`: of two items made of the same words, one is enough |
| `pinned_from` | A subject field whose comma-separated entries are always included, first (what the client named) |
| `new_items` | `false`: Claude may only pick candidates; anything it makes up is dropped |

## data/catalog.toml

One table per category, one ranked list per searchable item type. The top of a list is what the firm reaches for
first, and the rank is kept.

```toml
[k12-schools]
scope = ["Remove and dispose of existing rooftop units", "Test, adjust and balance all air systems"]
credential = ["State mechanical contractor license, unlimited"]
```

An item listed under several categories is one item: write it the same way each time.

## data/history.jsonl

One past proposal per line (wrapped here for reading).

```json
{"client": "Harlow Unified School District", "year": 2024, "details": {"solicitation": "RFP 24-07"},
 "subjects": [{"title": "Rooftop unit replacement, Harlow Middle School",
               "summary": "Replace 14 packaged rooftop units ...",
               "categories": ["k12-schools", "rooftop-units"],
               "details": {"facility": "Harlow Middle School"},
               "highlights": ["two weeks of float before teachers return"],
               "parts": [{"kind": "approach", "sections": {"scope": ["...", "..."], "equipment": ["..."]}}]}]}
```

`year`, and per subject `title` and `categories`, are required. Items are matched to the catalog's by type and text
(case and punctuation aside), so a past proposal that used a catalog item counts as a use of it. That is where
"used for ...", "used in 60% of ... proposals" and "last used 2022" come from.

`firms/demo/data/src` holds how the demo's two files were made: hand-written lists and a script that composes the
past bids from them.

## prompts.toml and house_rules.md

Every entry the app uses is in `firms/demo/prompts.toml`, with comments. `$names` are filled in by the app: an entry
must keep the ones it has. `house_rules.md` can use `$<item type key>` for each target and `$highlights_total`,
`$highlights_opener`, `$highlights_rest`. Both can be edited on the admin page without a restart; the files stay the
defaults.

## Loading

`setup` compares a fingerprint of `profile.toml`, `categories.toml` and the two data files with the last load. If it
changed: the catalog and the past proposals are replaced, items nothing names any more are removed, and the index
is rebuilt. Proposals drafted in the app are left alone. An index build that was cut short resumes where it stopped.
