import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { api } from './api'
import { ago } from './format'
import { useProfile } from './profile'
import { inputCls, primaryCls } from './ui'

/** After sign-in: start a new proposal, or open one of your own from the list (most recently changed first).
 *  `everyone` (the #/all page, linked from the admin page): every user's proposals, with who started each. */
export function Home({ everyone }: { everyone: boolean }) {
  const profile = useProfile()
  const list = useQuery({ queryKey: ['proposals', everyone], queryFn: () => api.list(everyone) })
  const [q, setQ] = useState('')
  const needle = q.trim().toLowerCase()
  const rows = (list.data ?? []).filter(
    (p) => !needle || [...p.titles, p.client, everyone ? p.created_by : null].some((x) => x?.toLowerCase().includes(needle)),
  )
  const client = profile?.client_label.toLowerCase() ?? 'client'

  return (
    <div className="space-y-4 max-w-4xl">
      <section className="flex flex-wrap gap-3 items-center">
        <a className={primaryCls} href="#/new">
          New proposal
        </a>
        <span className="text-neutral-600">
          One {profile?.subject.label.toLowerCase()} or several for the same {client}.
        </span>
      </section>

      <section className="border border-neutral-300 rounded">
        <h2 className="px-2 py-1 bg-neutral-100 border-b border-neutral-300 font-semibold flex gap-3 items-center">
          <span>{everyone ? 'Everyone’s proposals' : 'Open a proposal'}</span>
          {everyone && (
            <a className="font-normal text-blue-700 underline" href="#/">
              only mine
            </a>
          )}
          <input
            className={`${inputCls} font-normal ml-auto w-64`}
            placeholder={`Filter by title${everyone ? `, ${client} or person` : ` or ${client}`}`}
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
        </h2>
        {list.isLoading && <p className="px-2 py-1 text-neutral-500">Loading…</p>}
        {list.error && <p className="px-2 py-1 text-red-700">{String(list.error)}</p>}
        <ol className="divide-y divide-neutral-100">
          {rows.map((p) => (
            <li key={p.id}>
              <a className="flex flex-wrap gap-x-3 items-baseline px-2 py-1 hover:bg-neutral-50" href={`#/p/${p.id}`}>
                <span className="font-medium">{p.titles.join(' | ') || 'untitled'}</span>
                <span className="text-neutral-500">{p.client}</span>
                <span className="ml-auto text-neutral-500">
                  {everyone && `${p.created_by ?? 'nobody recorded'} · `}
                  {ago(p.updated_at)}
                </span>
              </a>
            </li>
          ))}
          {list.data && rows.length === 0 && (
            <li className="px-2 py-1 text-neutral-400">{needle ? 'nothing matches' : 'no proposals yet'}</li>
          )}
        </ol>
      </section>
    </div>
  )
}
