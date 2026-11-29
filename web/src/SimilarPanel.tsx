import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { api, type Section, type SimilarSubject } from './api'
import { itemLabel, useProfile } from './profile'

/** The past subjects most similar to this one; expand one to pick items of its proposal into the draft. */
export function SimilarPanel(props: {
  proposalId: number
  subjectId: number
  draftKey: string // refetch after a (re-)draft
  inDraft: (section: Section, itemId: number) => boolean
  canAdd: (section: Section) => boolean
  onAdd: (section: Section, item: { id: number; text: string; source: string }) => void
  onAddHighlight: (text: string) => void
}) {
  const profile = useProfile()
  const similar = useQuery({
    queryKey: ['similar', props.proposalId, props.subjectId, props.draftKey],
    queryFn: () => api.similar(props.proposalId, props.subjectId),
  })
  const [open, setOpen] = useState<number | null>(null)
  const names = profile?.subject.plural.toLowerCase() ?? 'subjects'

  return (
    <section className="similar-panel border border-neutral-300 rounded">
      <h3 className="px-2 py-1 bg-neutral-100 border-b border-neutral-300 font-semibold">Similar past {names}</h3>
      {similar.isLoading && <p className="px-2 py-1 text-neutral-500">Loading…</p>}
      {similar.error && <p className="px-2 py-1 text-red-700">{String(similar.error)}</p>}
      <ol className="divide-y divide-neutral-200">
        {similar.data?.map((s) => (
          <li key={s.subject_id}>
            <button
              className="similar-subject w-full text-left px-2 py-1 hover:bg-neutral-50 flex gap-2 items-baseline"
              onClick={() => setOpen(open === s.subject_id ? null : s.subject_id)}
              aria-expanded={open === s.subject_id}
            >
              <span className="text-neutral-400 w-3">{open === s.subject_id ? '▾' : '▸'}</span>
              <span className="font-medium">{s.title}</span>
              <span className="text-neutral-500">{[s.client, s.year].filter(Boolean).join(', ')}</span>
              <span className="similarity ml-auto text-neutral-400" title="How close it is to this brief (cosine similarity)">
                {s.similarity.toFixed(2)}
              </span>
            </button>
            {open === s.subject_id && <PastContent subject={s} {...props} />}
          </li>
        ))}
        {similar.data?.length === 0 && <li className="px-2 py-1 text-neutral-400">no past proposals indexed</li>}
      </ol>
    </section>
  )
}

function PastContent({
  subject,
  inDraft,
  canAdd,
  onAdd,
  onAddHighlight,
}: { subject: SimilarSubject } & Pick<
  Parameters<typeof SimilarPanel>[0],
  'inDraft' | 'canAdd' | 'onAdd' | 'onAddHighlight'
>) {
  const profile = useProfile()
  return (
    <div className="past-content px-6 pb-2 space-y-2">
      {subject.highlights.length > 0 && (
        <div>
          <span className="text-neutral-500">{profile?.highlights_label}: </span>
          {subject.highlights.map((h) => (
            <Chip key={h} text={h} onAdd={() => onAddHighlight(h)} />
          ))}
        </div>
      )}
      {subject.parts.map((part, i) => (
        <div key={i} className="space-y-1">
          <div className="font-semibold text-neutral-700">{part.label}</div>
          {(Object.keys(part.sections) as Section[]).map((s) => (
            <div key={s}>
              <span className="text-neutral-500">{itemLabel(profile, s)}: </span>
              {part.sections[s]!.map((it) => (
                <Chip key={it.id} text={it.text} added={inDraft(s, it.id)} disabled={!canAdd(s)} onAdd={() => onAdd(s, it)} />
              ))}
            </div>
          ))}
        </div>
      ))}
    </div>
  )
}

function Chip(props: { text: string; onAdd: () => void; added?: boolean; disabled?: boolean }) {
  const off = props.added || props.disabled
  return (
    <button
      className={`mr-1 mb-1 px-1.5 rounded border text-left ${
        props.added
          ? 'border-green-600 text-green-700'
          : 'border-neutral-300 hover:border-blue-500 hover:text-blue-700 disabled:text-neutral-400 disabled:hover:border-neutral-300'
      }`}
      disabled={off}
      title={props.added ? 'already in this draft' : props.disabled ? 'this proposal has no such section' : 'add to the draft'}
      onClick={props.onAdd}
    >
      {props.added ? '✓ ' : '+ '}
      {props.text}
    </button>
  )
}
