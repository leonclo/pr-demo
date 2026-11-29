import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Card } from './adminUi'
import { api, type PromptText } from './api'
import { when } from './format'
import { buttonCls, inputCls, primaryCls } from './ui'

/** The texts by what Claude uses them for; the key's first part (`prompts.<group>...`) picks the group. */
const GROUPS: [string, string][] = [
  ['house_rules', 'House rules'],
  ['curation', 'Picking from the candidates'],
  ['extraction', 'Reading the brief'],
]
const TRIED_BY_CURATION = ['house_rules', 'curation'] // the groups the picking reads: only these can be tried

const path = (key: string) => key.replace(/^prompts\./, '').split('.')
const group = (key: string) => path(key)[0]
const name = (key: string) => path(key).slice(1).join(' · ').replaceAll('_', ' ') || 'the rules Claude follows'

/** The wording Claude is given. Admins edit it here, with its history and a try-out; everyone else (and the demo's
 *  visitors) reads it. */
export function AdminPrompts({ readOnly }: { readOnly: boolean }) {
  const texts = useQuery({ queryKey: ['inside-texts'], queryFn: api.insideTexts })
  const [key, setKey] = useState('prompts.house_rules')
  if (texts.isLoading) return <p>Loading…</p>
  if (texts.error) return <p className="text-red-700">{String(texts.error)}</p>
  const all = texts.data!
  const open = all.find((t) => t.key === key) ?? all[0]
  return (
    <div className="space-y-2">
      <p className="text-neutral-600">
        {readOnly
          ? 'What Claude is told. The $names are filled in for each draft.'
          : 'A saved edit is used from the next draft on, and can be undone.'}
      </p>
      <div className="grid gap-3 lg:grid-cols-[17rem_1fr] items-start">
        <nav className="border border-neutral-300 rounded divide-y divide-neutral-200">
          {GROUPS.map(([slug, label]) => (
            <div key={slug} className="p-1.5">
              <div className="text-neutral-500">{label}</div>
              {all
                .filter((t) => group(t.key) === slug)
                .map((t) => (
                  <button
                    key={t.key}
                    title={t.value.slice(0, 300)}
                    onClick={() => setKey(t.key)}
                    className={`block w-full text-left px-1.5 py-0.5 rounded ${t.key === open.key ? 'bg-blue-50 font-semibold' : 'hover:bg-neutral-50'}`}
                  >
                    {name(t.key)}
                    {t.changed && <span className="font-normal text-amber-700"> · edited</span>}
                  </button>
                ))}
            </div>
          ))}
        </nav>
        {readOnly ? <Reader text={open} /> : <Editor key={`${open.key}:${open.value}`} text={open} />}
      </div>
    </div>
  )
}

const title = (text: PromptText) => `${GROUPS.find(([slug]) => slug === group(text.key))?.[1] ?? group(text.key)}: ${name(text.key)}`

function Reader({ text }: { text: PromptText }) {
  return (
    <Card title={title(text)} aside={text.placeholders.length ? `filled in: ${text.placeholders.map((p) => `$${p}`).join(', ')}` : undefined}>
      <pre className="whitespace-pre-wrap font-mono leading-snug">{text.value}</pre>
    </Card>
  )
}

function Editor({ text }: { text: PromptText }) {
  const qc = useQueryClient()
  const [draft, setText] = useState(text.value)
  const versions = useQuery({ queryKey: ['admin-history', text.key], queryFn: () => api.adminHistory(text.key) })
  const save = useMutation({
    mutationFn: (value: string | null) => api.adminSave(text.key, value),
    onSuccess: () =>
      ['inside-texts', 'admin-settings', 'admin-history'].forEach((k) => qc.invalidateQueries({ queryKey: [k] })),
  })
  const setDraft = (value: string) => {
    setText(value)
    save.reset() // a refusal belonged to the text as it was
  }
  // the server checks this too; here it shows while typing
  const missing = text.placeholders.filter((p) => !new RegExp(`\\$\\{?${p}(?![A-Za-z0-9_])`).test(draft))
  return (
    <Card
      title={title(text)}
      aside={text.changed ? `edited by ${text.changed.by ?? 'someone'}, ${when(text.changed.at)}` : 'built-in text'}
    >
      <textarea
        className={`${inputCls} w-full block font-mono leading-snug`}
        rows={Math.min(32, Math.max(4, draft.split('\n').length + 1))}
        value={draft}
        spellCheck={false}
        onChange={(e) => setDraft(e.target.value)}
      />
      {text.placeholders.length > 0 && (
        <p className={missing.length ? 'text-amber-700' : 'text-neutral-500'}>
          {missing.length
            ? `Missing: ${missing.map((p) => `$${p}`).join(', ')}. The app fills these in, so they have to stay.`
            : `Keep ${text.placeholders.map((p) => `$${p}`).join(', ')}: the app fills ${text.placeholders.length > 1 ? 'these' : 'this'} in.`}
        </p>
      )}
      <div className="flex flex-wrap gap-2 items-center">
        <button className={primaryCls} disabled={save.isPending || draft === text.value} onClick={() => save.mutate(draft)}>
          Save
        </button>
        {draft !== text.value && (
          <button className={buttonCls} onClick={() => setDraft(text.value)}>
            Discard my edits
          </button>
        )}
        {text.changed && (
          <button
            className={buttonCls}
            disabled={save.isPending}
            onClick={() => confirm('Go back to the built-in text? Your version stays in the history.') && save.mutate(null)}
          >
            Back to the built-in text
          </button>
        )}
        {(versions.data?.length ?? 0) > 0 && (
          <select
            className={`${inputCls} ml-auto`}
            value=""
            onChange={(e) => {
              const version = versions.data!.find((v) => String(v.id) === e.target.value)
              if (version) setDraft(version.value ?? text.default)
            }}
          >
            <option value="">Earlier versions…</option>
            {versions.data!.map((v) => (
              <option key={v.id} value={v.id}>
                {when(v.at)} · {v.by ?? 'someone'}
                {v.value === null ? ' · back to built-in' : ''}
              </option>
            ))}
          </select>
        )}
      </div>
      {save.error && <p className="text-red-700">{save.error.message}</p>}
      {(versions.data?.length ?? 0) > 0 && (
        <p className="text-neutral-500">Picking an earlier version puts it in the box; Save makes it the one in use.</p>
      )}
      {TRIED_BY_CURATION.includes(group(text.key)) && <TryOut textKey={text.key} draft={draft} />}
    </Card>
  )
}

/** One drafted proposal as it stands, next to what the text in the box would draft. Saves nothing. */
function TryOut({ textKey, draft }: { textKey: string; draft: string }) {
  const proposals = useQuery({ queryKey: ['proposals', true], queryFn: () => api.list(true) })
  const [proposalId, setProposalId] = useState<number | null>(null)
  const run = useMutation({ mutationFn: (id: number) => api.adminTry(textKey, draft, id) })
  const chosen = proposalId ?? proposals.data?.[0]?.id ?? null
  return (
    <div className="border-t border-neutral-200 pt-2 space-y-2">
      <div className="flex flex-wrap gap-2 items-center">
        <span className="font-semibold">Try it on a drafted proposal</span>
        <select className={`${inputCls} max-w-md`} value={chosen ?? ''} onChange={(e) => setProposalId(Number(e.target.value))}>
          {(proposals.data ?? []).map((p) => (
            <option key={p.id} value={p.id}>
              {p.titles.join(' | ') || 'untitled'}
            </option>
          ))}
        </select>
        <button className={buttonCls} disabled={run.isPending || chosen === null} onClick={() => run.mutate(chosen!)}>
          {run.isPending ? 'Drafting… (~30 s)' : 'Draft with the text in the box'}
        </button>
        <span className="text-neutral-500">One Claude call. Nothing is saved.</span>
      </div>
      {run.error && <p className="text-red-700">{run.error.message}</p>}
      {run.data && (
        <div className="grid gap-2 md:grid-cols-2">
          {[
            [`“${run.data.title}” as it stands`, run.data.before],
            ['With the text in the box', run.data.after],
          ].map(([heading, block]) => (
            <div key={heading}>
              <div className="text-neutral-500">{heading}</div>
              <pre className="whitespace-pre-wrap font-sans border border-neutral-200 rounded p-2 bg-neutral-50">{block}</pre>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
