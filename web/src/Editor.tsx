import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { api, LIMITS, type HeaderEdit, type Part, type PartEdit, type Proposal, type Section, type Subject, type SubjectInput } from './api'
import { money } from './format'
import { proposalMarkdown } from './markdown'
import { useProfile } from './profile'
import { SectionPanel } from './SectionPanel'
import { SimilarPanel } from './SimilarPanel'
import { cleanSubject, EMPTY_SUBJECT } from './subject'
import { SubjectFields } from './SubjectFields'
import { boxCls, boxTitleCls, buttonCls, inputCls, primaryCls } from './ui'

/** "Hide history items": a per-viewer view setting, remembered in this browser (per firm) when storage is
 *  available. */
function useHideHistory(firm: string): [boolean, (v: boolean) => void] {
  const KEY = `${firm.toLowerCase().replace(/[^a-z0-9]+/g, '_')}.hideHistory`
  const [value, setValue] = useState(() => {
    try {
      return localStorage.getItem(KEY) === '1'
    } catch {
      return false
    }
  })
  const set = (v: boolean) => {
    setValue(v)
    try {
      localStorage.setItem(KEY, v ? '1' : '0')
    } catch {
      /* private window / blocked storage: the toggle still works for this visit */
    }
  }
  return [value, set]
}

function useStore() {
  const qc = useQueryClient()
  return (p: Proposal) => qc.setQueryData(['proposal', p.id], p)
}

/** After a draft or a revision, in the demo: the visitor's list of drafts and what is left of their daily drafts. */
function useDemoRefresh() {
  const qc = useQueryClient()
  return () => qc.invalidateQueries({ queryKey: ['demo'] })
}

const joinAnd = (xs: string[]) => (xs.length < 2 ? xs.join('') : `${xs.slice(0, -1).join(', ')} and ${xs.at(-1)}`)

/** A proposal: what belongs to the whole proposal in a left column that stays in view, and one tab per subject on
 *  the right. On a narrow window the column sits on top instead. */
export function Editor({ proposal }: { proposal: Proposal }) {
  const profile = useProfile()
  const [subjectId, setSubjectId] = useState(proposal.subjects[0].id)
  const [adding, setAdding] = useState(false)
  const subject = proposal.subjects.find((s) => s.id === subjectId) ?? proposal.subjects[0]
  const tab = 'px-3 py-1 -mb-px border border-b-0 rounded-t'
  // a single subject needs no tabs: its title is right below, and "Add" sits with its other actions
  const tabs = proposal.subjects.length > 1 || adding

  return (
    <div className="proposal-editor flex flex-col gap-x-8 gap-y-3 lg:flex-row lg:items-start">
      {/* lg:items-start keeps the column its own height, which is what lets it stick */}
      <aside className="proposal-panel shrink-0 lg:sticky lg:top-3 lg:w-52 lg:max-h-[calc(100vh-1.5rem)] lg:overflow-y-auto">
        <ProposalPanel proposal={proposal} />
      </aside>
      <div className="subject-column flex-1 min-w-0 space-y-2">
        <nav
          className="subject-tabs tabs flex flex-wrap gap-1 border-b border-neutral-300"
          aria-label={profile?.subject.plural}
          hidden={!tabs}
        >
          {proposal.subjects.map((s) => {
            const on = !adding && s.id === subject.id
            return (
              <button
                key={s.id}
                onClick={() => {
                  setSubjectId(s.id)
                  setAdding(false)
                }}
                aria-current={on ? 'page' : undefined}
                className={`${tab} ${on ? 'bg-white border-neutral-300 font-semibold' : 'border-transparent text-neutral-600'}`}
              >
                {s.title}
                {!s.drafted && <span className="font-normal text-amber-700"> (not drafted)</span>}
              </button>
            )
          })}
          <button
            onClick={() => setAdding(true)}
            aria-current={adding ? 'page' : undefined}
            className={`add-tab ${tab} ${adding ? 'bg-white border-neutral-300 font-semibold' : 'border-transparent text-blue-700'}`}
          >
            Add a {profile?.subject.label.toLowerCase()}
          </button>
        </nav>
        {adding ? (
          <AddSubject
            proposal={proposal}
            onDone={(id) => {
              if (id !== null) setSubjectId(id)
              setAdding(false)
            }}
          />
        ) : (
          <SubjectEditor
            key={subject.id}
            proposal={proposal}
            subject={subject}
            onAdd={tabs ? undefined : () => setAdding(true)}
          />
        )}
      </div>
    </div>
  )
}

/** A new subject for this proposal: saved, then drafted like the others. */
function AddSubject({ proposal, onDone }: { proposal: Proposal; onDone: (subjectId: number | null) => void }) {
  const store = useStore()
  const refreshDemo = useDemoRefresh()
  const [subject, setSubject] = useState<SubjectInput>(EMPTY_SUBJECT)
  const [step, setStep] = useState('')
  const ready = subject.title.trim() && subject.summary.trim()
  const add = useMutation({
    mutationFn: async () => {
      setStep('Saving…')
      const withIt = await api.addSubject(proposal.id, cleanSubject(subject))
      store(withIt)
      const id = withIt.subjects[withIt.subjects.length - 1].id
      setStep('Drafting… (~30 s)')
      try {
        store(await api.draft(proposal.id, id))
      } catch (e) {
        onDone(id) // saved but not drafted: its tab offers Draft again
        throw e
      }
      return id
    },
    onSuccess: onDone,
    onSettled: refreshDemo,
  })
  return (
    <form
      className="subject-details add-subject space-y-2 max-w-4xl"
      onSubmit={(e) => {
        e.preventDefault()
        if (ready && !add.isPending) add.mutate()
      }}
    >
      <SubjectFields subject={subject} onChange={setSubject} autoFocus />
      <div className="form-actions flex gap-3 items-center">
        <button type="submit" className={primaryCls} disabled={add.isPending || !ready}>
          {add.isPending ? step : 'Add and draft'}
        </button>
        <button type="button" className={buttonCls} disabled={add.isPending} onClick={() => onDone(null)}>
          Cancel
        </button>
        {add.error && <span className="text-red-700">{String(add.error)}</span>}
      </div>
    </form>
  )
}

/** One subject: its heading, its highlights, then a tab per part. `onAdd`: offer "Add a <subject>" here (a proposal
 *  with a single subject has no row of subject tabs to hold it). */
function SubjectEditor({ proposal, subject, onAdd }: { proposal: Proposal; subject: Subject; onAdd?: () => void }) {
  const store = useStore()
  const refreshDemo = useDemoRefresh()
  const profile = useProfile()
  const [active, setActive] = useState(0)
  const [details, setDetails] = useState(false)
  const parts = proposal.parts.filter((p) => p.subject_id === subject.id)
  const part = parts[Math.min(active, parts.length - 1)] as Part | undefined
  const label = (kind: string) => profile?.parts.find((x) => x.kind === kind)?.label ?? kind

  const redraft = useMutation({
    mutationFn: () => api.draft(proposal.id, subject.id),
    onSuccess: store,
    onSettled: refreshDemo,
  })
  const remove = useMutation({ mutationFn: () => api.removeSubject(proposal.id, subject.id), onSuccess: store })
  const save = useMutation({
    mutationFn: (edit: { part: Part; body: PartEdit }) => api.updatePart(proposal.id, edit.part.id, edit.body),
    scope: { id: `proposal-${proposal.id}` }, // run edits one at a time so responses can't arrive out of order
    onSuccess: store,
  })
  const saveHighlights = useMutation({
    mutationFn: (highlights: string[]) => api.updateSubject(proposal.id, subject.id, { highlights }),
    scope: { id: `proposal-${proposal.id}` },
    onSuccess: store,
  })
  const partWith = (s: Section) => parts.find((p) => s in p.sections)

  return (
    <div className="subject-editor space-y-2">
      <div className="proposal-heading flex flex-wrap items-baseline gap-x-4 gap-y-1">
        <div className="proposal-title">
          <h2 className="text-base font-semibold">{subject.title}</h2>
          {/* the categories Claude read it as (hover: how sure it was) */}
          <p className="proposal-meta text-neutral-500">
            {subject.categories
              .map((c) => (
                <span key={c.slug} title={`Read as ${c.name}, confidence ${c.confidence.toFixed(2)}`}>
                  {c.name}
                </span>
              ))
              .flatMap((x, i) => (i ? [', ', x] : [x]))}
          </p>
        </div>
        <span className="heading-actions ml-auto flex gap-2 items-baseline">
          {redraft.isPending && <span className="text-neutral-600">Drafting… (~30 s)</span>}
          <button className={buttonCls} onClick={() => setDetails(!details)} aria-expanded={details}>
            {details ? 'Hide the brief' : 'Edit the brief'}
          </button>
          {onAdd && (
            <button className={buttonCls} onClick={onAdd}>
              Add a {profile?.subject.label.toLowerCase()}
            </button>
          )}
          {/* a drafted subject is re-drafted from its details, where what the draft reads can be changed first */}
          {!part && (
            <button className={buttonCls} disabled={redraft.isPending} onClick={() => redraft.mutate()}>
              Draft
            </button>
          )}
          {proposal.subjects.length > 1 && (
            <button
              className={`${buttonCls} hover:border-red-600 hover:text-red-700`}
              disabled={remove.isPending}
              onClick={() => confirm(`Remove “${subject.title}” from this proposal?`) && remove.mutate()}
            >
              Remove
            </button>
          )}
        </span>
      </div>
      {[redraft.error, remove.error, save.error, saveHighlights.error].map(
        (e, i) => e && <p key={i} className="text-red-700">{String(e)}</p>,
      )}
      {details && (
        <SubjectDetails
          proposal={proposal}
          subject={subject}
          onClose={() => setDetails(false)}
          onRedraft={() => redraft.mutate()}
        />
      )}
      {!part ? (
        <p className="text-neutral-600">{redraft.isPending ? 'Drafting… (~30 s)' : 'Not drafted yet.'}</p>
      ) : (
        <>
          <ReviseBox proposal={proposal} subject={subject} />
          <Highlights
            key={subject.highlights.join('|')}
            label={profile?.highlights_label ?? 'Highlights'}
            value={subject.highlights}
            onSave={(v) => saveHighlights.mutate(v)}
          />
          <nav className="part-tabs tabs flex gap-1 border-b border-neutral-300" aria-label={profile?.parts_label}>
            {parts.map((p, i) => (
              <button
                key={p.id}
                onClick={() => setActive(i)}
                aria-current={p === part ? 'page' : undefined}
                className={`px-3 py-1 -mb-px border border-b-0 rounded-t ${p === part ? 'bg-white border-neutral-300 font-semibold' : 'border-transparent text-neutral-600'}`}
              >
                {label(p.kind)}
              </button>
            ))}
          </nav>
          <PartEditor key={part.id} subject={subject} part={part} onSave={(body) => save.mutate({ part, body })} />
          <SimilarPanel
            proposalId={proposal.id}
            subjectId={subject.id}
            draftKey={String(proposal.timings_s?.total ?? '')}
            inDraft={(s, id) => (partWith(s)?.sections[s] ?? []).some((i) => i.item_id === id)}
            canAdd={(s) => !!partWith(s)}
            onAdd={(s, item) => {
              const target = partWith(s)
              const current = target?.sections[s] ?? []
              if (!target || current.some((i) => i.item_id === item.id)) return
              const entries = current.map((i) => ({ item_id: i.item_id, selected: i.selected }))
              save.mutate({ part: target, body: { sections: { [s]: [...entries, { item_id: item.id, selected: true }] } } })
            }}
            onAddHighlight={(text) =>
              !subject.highlights.includes(text) && saveHighlights.mutate([...subject.highlights, text])
            }
          />
        </>
      )}
    </div>
  )
}

/** The brief as it was entered. Saving changes nothing in the draft until it is re-drafted. */
function SubjectDetails(props: { proposal: Proposal; subject: Subject; onClose: () => void; onRedraft: () => void }) {
  const store = useStore()
  const { subject } = props
  const [draft, setDraft] = useState<SubjectInput>({
    title: subject.title,
    summary: subject.summary,
    details: { ...subject.details },
  })
  const ready = draft.title.trim() && draft.summary.trim()
  const save = useMutation({
    mutationFn: (_redraft: boolean) => api.updateSubject(props.proposal.id, subject.id, cleanSubject(draft)),
    onSuccess: (p, redraft) => {
      store(p)
      props.onClose()
      if (redraft) props.onRedraft()
    },
  })
  return (
    <form
      className="subject-details border border-neutral-300 rounded p-2 space-y-2 max-w-4xl ml-auto"
      onSubmit={(e) => {
        e.preventDefault()
        if (ready) save.mutate(false)
      }}
    >
      <SubjectFields subject={draft} onChange={setDraft} />
      <div className="form-actions flex flex-wrap gap-x-3 gap-y-1 items-center">
        <button type="submit" className={buttonCls} disabled={save.isPending || !ready}>
          Save
        </button>
        <button
          type="button"
          className={primaryCls}
          disabled={save.isPending || !ready}
          onClick={() =>
            confirm(`Re-draft replaces the current selections for “${draft.title}”. Continue?`) && save.mutate(true)
          }
        >
          Save and re-draft
        </button>
        {save.error && <span className="text-red-700">{String(save.error)}</span>}
      </div>
    </form>
  )
}

/** One part: its dates and amount, its sections, and the lines every part of its kind lists. */
function PartEditor(props: { subject: Subject; part: Part; onSave: (body: PartEdit) => void }) {
  const { subject, part, onSave } = props
  const profile = useProfile()
  const [hideHistory, setHideHistory] = useHideHistory(profile?.name ?? '')
  const kind = profile?.parts.find((p) => p.kind === part.kind)
  const categories = subject.categories.map((c) => c.slug)
  // hiding works for the item types with a catalog list to fall back on (searchable ones)
  const hideable = (profile?.items ?? []).filter((t) => t.key in part.sections && t.searchable)

  return (
    <>
      {kind?.note && <p className="part-note px-2 py-1 rounded bg-amber-100 text-amber-800">{kind.note}</p>}
      {(kind?.priced || hideable.length > 0) && (
        <div className="part-bar flex flex-wrap gap-x-4 gap-y-2 items-end">
          {kind?.priced && (
            <>
              <label className="field flex flex-col gap-0.5">
                <span className="text-neutral-600">Start</span>
                <DateField key={part.start_date} value={part.start_date} onSave={(start_date) => onSave({ start_date })} />
              </label>
              <label className="field flex flex-col gap-0.5">
                <span className="text-neutral-600">End</span>
                <DateField key={part.end_date} value={part.end_date} onSave={(end_date) => onSave({ end_date })} />
              </label>
              <label className="field flex flex-col gap-0.5">
                <span className="text-neutral-600">Amount</span>
                <AmountField
                  key={part.amount}
                  value={part.amount}
                  onSave={(v) => onSave(v === null ? { clear_amount: true } : { amount: v })}
                />
              </label>
            </>
          )}
          {hideable.length > 0 && (
            <label
              className="history-toggle ml-auto flex items-center gap-1.5 text-neutral-700"
              title={`Leaves only the catalog's ${joinAnd(hideable.map((t) => t.label.toLowerCase()))}. Hidden items stay selected until you untick them.`}
            >
              <input type="checkbox" checked={hideHistory} onChange={(e) => setHideHistory(e.target.checked)} />
              Hide items from past proposals
            </label>
          )}
        </div>
      )}
      <div className="section-grid grid gap-2 lg:grid-cols-2 xl:grid-cols-3">
        {(Object.keys(part.sections) as Section[]).map((s) => (
          <SectionPanel
            key={s}
            section={s}
            items={part.sections[s] ?? []}
            suggestions={part.suggestions[s] ?? []}
            categories={categories}
            hideHistory={hideHistory}
            onChange={(entries) => onSave({ sections: { [s]: entries } })}
          />
        ))}
        {kind && kind.fixed.length > 0 && (
          <section className={`section-panel ${boxCls}`}>
            <h3 className={`section-title ${boxTitleCls}`}>{kind.fixed_label}</h3>
            <ol className="section-items divide-y divide-neutral-100">
              {kind.fixed.map((line) => (
                <li key={line} className="px-2 py-0.5">
                  {line}
                </li>
              ))}
            </ol>
          </section>
        )}
      </div>
    </>
  )
}

/** The bullets that open a subject's draft, one per line. */
function Highlights(props: { label: string; value: string[]; onSave: (v: string[]) => void }) {
  const [text, setText] = useState(props.value.join('\n'))
  return (
    <label className="highlights block">
      <span className="text-neutral-600">{props.label}</span>
      <textarea
        className={`${inputCls} w-full block`}
        maxLength={20 * LIMITS.line}
        rows={Math.max(3, text.split('\n').length + 1)}
        value={text}
        onChange={(e) => setText(e.target.value)}
        onBlur={() => text !== props.value.join('\n') && props.onSave(text.split('\n'))}
      />
    </label>
  )
}

/** A dollar amount; empty clears it. */
function AmountField(props: { value: number | null; onSave: (v: number | null) => void }) {
  const initial = props.value === null ? '' : props.value.toFixed(2)
  return (
    <span className="flex items-center whitespace-nowrap">
      <span className="text-neutral-600 mr-1">$</span>
      <input
        className={`${inputCls} w-28`}
        inputMode="decimal"
        defaultValue={initial}
        onBlur={(e) => {
          const raw = e.target.value.replace(/[$,\s]/g, '')
          if (raw === initial) return
          const n = Number(raw)
          if (raw === '') props.onSave(null)
          else if (Number.isFinite(n) && n >= 0) props.onSave(n)
        }}
      />
    </span>
  )
}

function DateField({ value, onSave }: { value: string | null; onSave: (v: string) => void }) {
  return (
    <input
      type="date"
      className={inputCls}
      defaultValue={value ?? ''}
      onBlur={(e) => e.target.value !== (value ?? '') && onSave(e.target.value)}
    />
  )
}

/** What belongs to the whole proposal, in the left column: the header fields, the download and Copy, the total
 *  across all parts and the client's requests. */
function ProposalPanel({ proposal }: { proposal: Proposal }) {
  const store = useStore()
  const profile = useProfile()
  const [copied, setCopied] = useState('')
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(proposalMarkdown(proposal, profile!))
      setCopied('Copied')
    } catch {
      setCopied('Copy failed')
    }
    setTimeout(() => setCopied(''), 2000)
  }
  const update = useMutation({ mutationFn: (body: HeaderEdit) => api.update(proposal.id, body), onSuccess: store })
  const amounts = proposal.parts.map((p) => p.amount).filter((a): a is number => a !== null)
  const undrafted = proposal.subjects.filter((s) => !s.drafted).length
  const field = (label: string, value: string, onSave: (v: string) => void) => (
    <label key={label} className="field flex flex-col gap-0.5 w-44 lg:w-auto">
      <span className="text-neutral-600">{label}</span>
      <input
        className={inputCls}
        maxLength={LIMITS.line}
        defaultValue={value}
        onBlur={(e) => e.target.value !== value && onSave(e.target.value)}
      />
    </label>
  )
  return (
    // a wrapping row on a narrow window (the column sits on top there), one field under the other in the column
    <div className="flex flex-wrap gap-2 items-end lg:flex-col lg:flex-nowrap lg:items-stretch">
      {field(profile?.client_label ?? 'Client', proposal.client ?? '', (client) => update.mutate({ client }))}
      {(profile?.proposal_fields ?? []).map((f) =>
        field(f.label, proposal.details[f.key] ?? '', (v) => update.mutate({ details: { [f.key]: v } })),
      )}
      <div className="panel-actions flex flex-wrap gap-1.5 lg:flex-col lg:pt-1">
        {proposal.parts.length > 0 ? (
          <a
            className="export-button px-3 py-1 rounded text-center text-white bg-green-700"
            href={api.xlsxUrl(proposal.id)}
            title={undrafted ? `${undrafted} not drafted yet: missing from the spreadsheet` : undefined}
            download
          >
            Download .xlsx
          </a>
        ) : (
          <button className="export-button px-3 py-1 rounded text-center text-white bg-neutral-400" disabled>
            Download .xlsx
          </button>
        )}
        <button className={`${buttonCls} py-1`} onClick={copy}>
          {copied || 'Copy as Markdown'}
        </button>
      </div>
      {update.error && <p className="w-full text-red-700">{String(update.error)}</p>}
      {amounts.length > 0 && (
        <p className="text-neutral-600" title="The sum of the amounts entered on the parts">
          Total {money(amounts.reduce((a, b) => a + b, 0))}
        </p>
      )}
      <ClientRequests key={proposal.client_requests ?? ''} proposal={proposal} />
    </div>
  )
}

/** What the client asked for, for the whole proposal. Claude reads it as rules the next time a subject is drafted
 *  or revised. */
function ClientRequests({ proposal }: { proposal: Proposal }) {
  const store = useStore()
  const saved = proposal.client_requests ?? ''
  const [text, setText] = useState(saved)
  const update = useMutation({ mutationFn: () => api.update(proposal.id, { client_requests: text }), onSuccess: store })
  return (
    <label className="field block w-full">
      <span className="block text-neutral-600">Client requests</span>
      <textarea
        className={`${inputCls} w-full block`}
        maxLength={LIMITS.note}
        rows={Math.max(3, text.split('\n').length + 1)}
        value={text}
        placeholder="Rules for the next draft or revision"
        onChange={(e) => setText(e.target.value)}
        onBlur={() => text.trim() !== saved && update.mutate()}
      />
      {update.error && <span className="text-red-700">{String(update.error)}</span>}
    </label>
  )
}

/** "Revise with instructions": re-runs this subject's picking with the note as a hard constraint. */
function ReviseBox({ proposal, subject }: { proposal: Proposal; subject: Subject }) {
  const store = useStore()
  const refreshDemo = useDemoRefresh()
  const [text, setText] = useState('')
  const revise = useMutation({
    mutationFn: () => api.revise(proposal.id, text, subject.id),
    onSuccess: (p) => {
      store(p)
      setText('')
    },
    onSettled: refreshDemo,
  })
  return (
    <form
      className="revise-form flex gap-2 items-start"
      onSubmit={(e) => {
        e.preventDefault()
        if (text.trim()) revise.mutate()
      }}
    >
      <textarea
        className={`${inputCls} flex-1`}
        aria-label="Revision instructions"
        maxLength={LIMITS.note}
        rows={1}
        placeholder="Ask for a change, e.g. “lead with the schedule”"
        value={text}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => e.key === 'Enter' && (e.ctrlKey || e.metaKey) && text.trim() && revise.mutate()}
      />
      <button type="submit" className={buttonCls} disabled={revise.isPending || !text.trim()}>
        {revise.isPending ? 'Revising…' : 'Revise'}
      </button>
      {revise.error && <span className="text-red-700">{String(revise.error)}</span>}
      {subject.revisions.length > 0 && (
        <span className="text-neutral-500 self-center" title={subject.revisions.join('\n')}>
          {subject.revisions.length} revision{subject.revisions.length > 1 ? 's' : ''}
        </span>
      )}
    </form>
  )
}
