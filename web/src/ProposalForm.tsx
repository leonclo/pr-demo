import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { api, LIMITS, type Proposal, type ProposalIn, type SubjectInput } from './api'
import { useDemo, useProfile } from './profile'
import { cleanSubject, EMPTY_SUBJECT } from './subject'
import { SubjectFields } from './SubjectFields'
import { buttonCls, Field, inputCls, primaryCls } from './ui'

/** A new proposal: who it is for, what the client asked for, the parts wanted, and one or more subjects. Creating
 *  it drafts the subjects one after the other. `starter` (the demo's home page) pre-fills the form, so a visitor
 *  can draft without typing anything; there the subject comes first and the optional parts are folded away. */
export function ProposalForm({ onDone, starter }: { onDone: (p: Proposal) => void; starter?: Partial<ProposalIn> }) {
  const profile = useProfile()
  const demo = useDemo()
  const qc = useQueryClient()
  const [subjects, setSubjects] = useState<SubjectInput[]>(() => starter?.subjects ?? [EMPTY_SUBJECT])
  const [client, setClient] = useState(starter?.client ?? '')
  const [details, setDetails] = useState<Record<string, string>>(starter?.details ?? {})
  const [requests, setRequests] = useState('')
  const [picked, setParts] = useState<string[] | null>(starter?.parts ?? null)
  const parts = picked ?? profile?.default_parts ?? []
  const [progress, setProgress] = useState('')
  // a proposal that was created but whose drafting stopped part-way: it can be opened and finished there
  const [created, setCreated] = useState<Proposal | null>(null)
  const one = profile?.subject.label.toLowerCase() ?? 'subject'
  const several = profile?.subject.plural.toLowerCase() ?? 'subjects'

  const create = useMutation({
    mutationFn: async () => {
      setCreated(null)
      let p = await api.create({
        subjects: subjects.map(cleanSubject),
        client: client.trim() || null,
        details: Object.fromEntries(Object.entries(details).filter(([, v]) => v.trim())),
        parts,
        client_requests: requests.trim() || null,
      })
      setCreated(p)
      const ids = p.subjects.map((s) => s.id)
      for (const [i, id] of ids.entries()) {
        setProgress(ids.length > 1 ? `Drafting ${i + 1} of ${ids.length}: ${p.subjects[i].title}…` : 'Drafting… (~30 s)')
        p = await api.draft(p.id, id)
        setCreated(p)
      }
      return p
    },
    onSuccess: (p) => {
      qc.setQueryData(['proposal', p.id], p)
      onDone(p)
    },
    onSettled: () => qc.invalidateQueries({ queryKey: ['demo'] }), // the visitor's drafts and what is left of them
  })
  const setSubject = (i: number, s: SubjectInput) => setSubjects(subjects.map((x, j) => (j === i ? s : x)))
  const ready = subjects.every((s) => s.title.trim() && s.summary.trim()) && parts.length > 0

  const clientField = (
    <Field label={profile?.client_label ?? 'Client'} span="col-span-2">
      <input
        className={inputCls}
        maxLength={LIMITS.line}
        value={client}
        onChange={(e) => setClient(e.target.value)}
        autoFocus={!demo}
      />
    </Field>
  )
  const headerFields = (
    <>
      {(profile?.proposal_fields ?? []).map((f) => (
        <Field key={f.key} label={f.label} span="col-span-2">
          <input
            className={inputCls}
            maxLength={LIMITS.line}
            placeholder={f.hint}
            value={details[f.key] ?? ''}
            onChange={(e) => setDetails({ ...details, [f.key]: e.target.value })}
          />
        </Field>
      ))}
      <Field label="Client requests" span="col-span-full">
        <textarea
          className={`${inputCls} h-16`}
          maxLength={LIMITS.note}
          placeholder="What the client asked for. The draft treats it as rules."
          value={requests}
          onChange={(e) => setRequests(e.target.value)}
        />
      </Field>
    </>
  )
  const partOptions = (
    <fieldset className="part-options col-span-full flex flex-wrap gap-3 items-center">
      <legend className={demo ? 'part-legend' : 'sr-only'}>{profile?.parts_label}</legend>
      {!demo && <span className="text-neutral-600">{profile?.parts_label}</span>}
      {(profile?.parts ?? []).map(({ kind, label }) => (
        <label key={kind} className="flex gap-1 items-center">
          <input
            type="checkbox"
            checked={parts.includes(kind)}
            onChange={(e) => setParts(e.target.checked ? [...parts, kind] : parts.filter((k) => k !== kind))}
          />
          {label}
        </label>
      ))}
    </fieldset>
  )
  // the demo's form asks for what a draft needs and folds the rest away
  const about = (
    <div className="form-grid grid grid-cols-4 gap-2">
      {clientField}
      {demo ? (
        <>
          {partOptions}
          <details className="more-fields col-span-full">
            <summary>More about this proposal</summary>
            <div className="grid grid-cols-4 gap-2 pt-2">{headerFields}</div>
          </details>
        </>
      ) : (
        <>
          {headerFields}
          {partOptions}
        </>
      )}
    </div>
  )
  const subjectBoxes = subjects.map((subject, i) => (
    <section key={i} className="subject-box border border-neutral-300 rounded">
      <h3 className="px-2 py-1 bg-neutral-100 border-b border-neutral-300 font-semibold flex justify-between">
        <span>{subjects.length > 1 ? `${profile?.subject.label} ${i + 1}` : profile?.subject.label}</span>
        {subjects.length > 1 && (
          <button
            type="button"
            className="font-normal text-neutral-500 hover:text-red-700"
            onClick={() => setSubjects(subjects.filter((_, j) => j !== i))}
          >
            remove
          </button>
        )}
      </h3>
      <div className="p-2">
        <SubjectFields subject={subject} onChange={(s) => setSubject(i, s)} compact={demo} />
      </div>
    </section>
  ))

  return (
    <form
      className="proposal-form space-y-3 max-w-4xl"
      onSubmit={(e) => {
        e.preventDefault()
        if (ready && !create.isPending) create.mutate()
      }}
    >
      {!demo && <h2 className="text-base font-semibold">New proposal</h2>}
      {demo && subjectBoxes}
      {about}
      {!demo && subjectBoxes}

      <div className="form-actions flex flex-wrap gap-3 items-center">
        <button type="submit" disabled={create.isPending || !ready} className={primaryCls}>
          {create.isPending ? (
            progress || 'Creating…'
          ) : subjects.length > 1 ? (
            `Draft ${subjects.length} ${several}`
          ) : (
            'Draft proposal'
          )}
        </button>
        <button
          type="button"
          className={buttonCls}
          disabled={create.isPending}
          onClick={() => setSubjects([...subjects, EMPTY_SUBJECT])}
        >
          Add another {one}
        </button>
        {!create.isPending && !create.error && starter?.subjects && subjects.length === 1 && (
          <span className="form-note text-neutral-500">Filled in with an example</span>
        )}
      </div>
      {create.error && (
        <p className="text-red-700" role="alert">
          {String(create.error)}
          {created && (
            <>
              {' '}
              The proposal was saved:{' '}
              <a className="text-blue-700 underline" href={`#/p/${created.id}`}>
                open it
              </a>{' '}
              to draft the rest.
            </>
          )}
        </p>
      )}
    </form>
  )
}
