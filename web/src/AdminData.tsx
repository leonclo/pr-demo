import { useMutation, useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Card, Table } from './adminUi'
import { api, LIMITS } from './api'
import { count, when } from './format'
import { useProfile } from './profile'
import { buttonCls, inputCls } from './ui'

/** What the firm's data files loaded, what of it is in the search index, and a search over the past proposals by
 *  meaning. Read-only. */
export function AdminData() {
  const data = useQuery({ queryKey: ['inside'], queryFn: api.inside })
  if (data.isLoading) return <p>Loading…</p>
  if (data.error) return <p className="text-red-700">{String(data.error)}</p>
  const d = data.data!
  return (
    <div className="grid gap-3 xl:grid-cols-2 items-start">
      <Card
        title="Data"
        aside={d.loads[0] ? `loaded ${when(d.loads[0].at)}` : 'nothing loaded yet'}
      >
        <p>
          <b>{count(d.past_subjects)}</b> past proposals and a catalog in <b>{count(d.categories)}</b> categories.
        </p>
        <Table
          head={['Item type', 'In the catalog', 'Only in past proposals', 'Written in drafts']}
          rows={d.items.map((t) => [
            t.label,
            t.searchable ? count(t.catalog ?? 0) : 'no catalog',
            count(t.history ?? 0),
            count((t.llm ?? 0) + (t.user ?? 0)),
          ])}
        />
      </Card>
      <Card title="Search index" aside={d.embedding_model}>
        {d.index ? (
          <p>
            <b>{count(d.index.items)}</b> items (a dense and a BM25 vector each) and{' '}
            <b>{count(d.index.past_subjects)}</b> past proposals (one vector each).
          </p>
        ) : (
          <p className="text-amber-700">The search index is not reachable.</p>
        )}
        <PastSearch />
      </Card>
    </div>
  )
}

function PastSearch() {
  const profile = useProfile()
  const [text, setText] = useState('')
  const search = useMutation({ mutationFn: api.insideSimilar })
  return (
    <div className="space-y-2 border-t border-neutral-200 pt-2">
      <div className="font-semibold">Search past proposals by meaning</div>
      <form
        className="flex gap-2"
        onSubmit={(e) => {
          e.preventDefault()
          if (text.trim()) search.mutate(text)
        }}
      >
        <input
          className={`${inputCls} flex-1`}
          maxLength={LIMITS.line}
          placeholder="Describe one in a few words"
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
        <button className={buttonCls} disabled={search.isPending || !text.trim()}>
          {search.isPending ? 'Searching…' : 'Search'}
        </button>
      </form>
      {search.error && <p className="text-red-700">{String(search.error)}</p>}
      {search.data && (
        <Table
          head={[`Past ${profile?.subject.label.toLowerCase() ?? 'subject'}`, profile?.client_label ?? 'Client', 'Year', 'Categories', 'Match']}
          text={[1, 3]}
          rows={search.data.map((s) => [
            s.title,
            s.client ?? '–',
            s.year ?? '–',
            s.categories.join(', '),
            `${Math.round(s.similarity * 100)}%`,
          ])}
          empty="nothing found"
        />
      )}
    </div>
  )
}
