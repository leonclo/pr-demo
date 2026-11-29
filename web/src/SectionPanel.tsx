import { useEffect, useState } from 'react'
import { api, LIMITS, type Candidate, type Section, type SectionItem } from './api'
import { useProfile } from './profile'
import { boxCls, boxTitleCls } from './ui'

// "Hide history items" works where the firm's catalog has a list to fall back on (searchable item types); the
// other item types only ever come from past proposals or Claude, so they always show.
const isHistory = (source: string) => source === 'history' // from past proposals, not in the catalog

type Entry = { item_id: number; selected: boolean }

/** A word after the items that are not the firm's own: written for this draft, or typed in. */
function SourceMark({ source }: { source: string }) {
  if (source === 'catalog' || source === 'history') return null
  const llm = source === 'llm'
  return (
    <span
      className="source-mark ml-1 text-neutral-400"
      title={llm ? 'Written by Claude for a draft: not in the catalog' : 'Typed in, here or in the brief'}
    >
      {llm ? 'new' : 'added'}
    </span>
  )
}

/** One section of a part: its ordered items (tick, reorder, remove), what else is on offer, and a box that
 *  searches the catalog or adds what is typed. */
export function SectionPanel(props: {
  section: Section
  items: SectionItem[]
  suggestions: Candidate[]
  categories: string[]
  hideHistory?: boolean
  onChange: (entries: Entry[]) => void
}) {
  const { section, categories, onChange } = props
  const type = useProfile()?.items.find((i) => i.key === section)
  const searchable = !!type?.searchable
  const hiding = !!props.hideHistory && searchable
  const suggestions = hiding ? props.suggestions.filter((c) => !isHistory(c.source)) : props.suggestions
  const [q, setQ] = useState('')
  const [results, setResults] = useState<Candidate[]>([])
  const [busy, setBusy] = useState(false)
  const [showAllSuggestions, setShowAllSuggestions] = useState(false)
  // Optimistic copy of the server's list: edits show immediately, the server response then replaces it.
  const [items, setItems] = useState<SectionItem[]>(props.items)
  useEffect(() => setItems(props.items), [props.items])

  const inList = new Set(items.map((i) => i.item_id))
  const selectedCount = items.filter((i) => i.selected).length
  const hidden = hiding ? items.filter((i) => isHistory(i.source)) : []
  const hiddenSelected = hidden.filter((i) => i.selected).length

  const commit = (next: SectionItem[]) => {
    setItems(next)
    onChange(next.map((i): Entry => ({ item_id: i.item_id, selected: i.selected })))
  }
  const untickHidden = () => commit(items.map((it) => (isHistory(it.source) ? { ...it, selected: false } : it)))
  const toggle = (idx: number) => commit(items.map((it, i) => (i === idx ? { ...it, selected: !it.selected } : it)))
  const remove = (idx: number) => commit(items.filter((_, i) => i !== idx))
  const move = (idx: number, d: -1 | 1) => {
    const j = idx + d
    if (j < 0 || j >= items.length) return
    const next = [...items]
    ;[next[idx], next[j]] = [next[j], next[idx]]
    commit(next)
  }
  const add = (c: Candidate) =>
    !inList.has(c.id) &&
    commit([...items, { item_id: c.id, text: c.text, source: c.source, selected: true, provenance: c.provenance ?? '' }])

  async function runSearch(text: string) {
    setQ(text)
    if (!searchable || text.trim().length < 2) return setResults([])
    const found = await api.search(section, text, categories).catch(() => [])
    setResults(hiding ? found.filter((r) => !isHistory(r.source)) : found)
  }

  async function onEnter() {
    const text = q.trim()
    if (!text) return
    const exact = results.find((r) => r.text.toLowerCase() === text.toLowerCase())
    setBusy(true)
    try {
      add(exact ?? { ...(await api.createItem(section, text)), provenance: '' })
      setQ('')
      setResults([])
    } finally {
      setBusy(false)
    }
  }

  const SHOWN = 6 // suggestions on view before "more"
  const visibleSuggestions = showAllSuggestions ? suggestions : suggestions.slice(0, SHOWN)

  return (
    <section className={`section-panel ${boxCls} flex flex-col`}>
      <h3 className={`section-title ${boxTitleCls}`}>
        <span>{type?.label ?? section}</span>
        <span className="section-count font-normal text-neutral-500" title="selected, of the items listed">
          {selectedCount === items.length ? selectedCount : `${selectedCount} of ${items.length}`}
        </span>
      </h3>

      <ol className="section-items divide-y divide-neutral-100">
        {items.map((it, idx) => hiding && isHistory(it.source) ? null : (
          <li key={it.item_id} className="flex items-center gap-1 px-2 py-0.5 group hover:bg-neutral-50">
            <input type="checkbox" checked={it.selected} onChange={() => toggle(idx)} aria-label={`include ${it.text}`} />
            <span className={`flex-1 ${it.selected ? '' : 'text-neutral-400 line-through'}`} title={it.provenance || undefined}>
              {it.text}
              <SourceMark source={it.source} />
            </span>
            <span className="item-actions opacity-0 group-hover:opacity-100 group-focus-within:opacity-100 text-neutral-500">
              <button className="px-1 hover:text-black" onClick={() => move(idx, -1)} aria-label="move up">↑</button>
              <button className="px-1 hover:text-black" onClick={() => move(idx, 1)} aria-label="move down">↓</button>
              <button className="px-1 hover:text-red-700" onClick={() => remove(idx)} aria-label="remove">×</button>
            </span>
          </li>
        ))}
        {items.length === 0 && <li className="px-2 py-1 text-neutral-400">empty</li>}
      </ol>
      {hidden.length > 0 && (
        <p className="px-2 py-0.5 text-neutral-500 border-t border-neutral-100">
          {hidden.length} history item{hidden.length > 1 ? 's' : ''} hidden
          {hiddenSelected > 0 && (
            <>
              {' '}({hiddenSelected} still selected and exported ·{' '}
              <button className="text-blue-700 underline" onClick={untickHidden}>untick them</button>)
            </>
          )}
        </p>
      )}

      {suggestions.length > 0 && (
        <div className="section-suggestions border-t border-neutral-200 p-2 flex flex-wrap gap-1">
          {visibleSuggestions.map((c) => (
            <button
              key={c.id}
              className="px-1.5 py-0.5 rounded border border-dashed border-neutral-300 text-left text-neutral-600 hover:border-blue-500 hover:text-blue-700"
              title={c.provenance || undefined}
              onClick={() => add(c)}
            >
              + {c.text}
            </button>
          ))}
          {suggestions.length > SHOWN && (
            <button className="more px-1.5 text-blue-700 underline" onClick={() => setShowAllSuggestions((v) => !v)}>
              {showAllSuggestions ? 'fewer' : `${suggestions.length - SHOWN} more`}
            </button>
          )}
        </div>
      )}

      {/* the add box is the last thing in every box (mt-auto), so the boxes of a row line theirs up; what the
          search finds opens above it, which keeps it there */}
      <div className="section-search mt-auto border-t border-neutral-200 p-2 space-y-1">
        {results.length > 0 && (
          <ul className="border border-neutral-200 rounded max-h-48 overflow-auto">
            {results.map((r) => (
              <li key={r.id}>
                <button
                  className="w-full text-left px-1.5 py-0.5 hover:bg-blue-50 disabled:text-neutral-400"
                  disabled={inList.has(r.id)}
                  onClick={() => add(r)}
                >
                  {r.text}
                </button>
              </li>
            ))}
          </ul>
        )}
        <input
          className="w-full border border-neutral-300 rounded px-1.5 py-0.5"
          aria-label={`Search or add ${type?.label.toLowerCase() ?? section}`}
          maxLength={LIMITS.line}
          placeholder={searchable ? 'Search or add' : 'Add'}
          value={q}
          disabled={busy}
          onChange={(e) => runSearch(e.target.value)}
          onKeyDown={(e) => e.key === 'Enter' && onEnter()}
        />
      </div>
    </section>
  )
}
