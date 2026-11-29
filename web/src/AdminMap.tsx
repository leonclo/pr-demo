import { useQuery } from '@tanstack/react-query'
import { useMemo, useState } from 'react'
import { Card } from './adminUi'
import { api, type SubjectMap } from './api'
import { count } from './format'
import { useProfile } from './profile'

// One category is picked out in a single hue and every other point is grey: a dozen or more categories can't each
// have a colour that stays tellable apart on a scatter. The highlight is checked against the white page
// (contrast >= 3:1).
const HIGHLIGHT = '#2f5d50'
const OTHERS = '#c5ccc8'
const W = 1000
const H = 620
const PAD = 14
const R = 4 // 8px dots, each with a 2px white ring so overlapping dots stay separate
const REACH = 24 // the pointer picks up the nearest dot within this distance

type Point = SubjectMap['points'][number]

/** The past proposals as a map: the ones the search index sees as alike sit close together. */
export function AdminMap() {
  const map = useQuery({ queryKey: ['inside-map'], queryFn: api.insideMap, staleTime: Infinity })
  if (map.isLoading) return <p>Laying out the past proposals…</p>
  if (map.error) return <p className="text-red-700">{String(map.error)}</p>
  if (!map.data!.points.length) return <p className="text-neutral-500">The search index holds no past proposals yet.</p>
  return <Picture map={map.data!} />
}

function Picture({ map }: { map: SubjectMap }) {
  const profile = useProfile()
  const [slug, setSlug] = useState(map.categories[0]?.slug ?? '')
  const [hover, setHover] = useState<number | null>(null)
  const names = useMemo(() => new Map(map.categories.map((c) => [c.slug, c.name])), [map])
  const dots = useMemo(
    () => map.points.map((p) => ({ ...p, cx: PAD + p.x * (W - 2 * PAD), cy: PAD + p.y * (H - 2 * PAD) })),
    [map],
  )
  const picked = dots.filter((p) => p.categories.includes(slug))
  const category = map.categories.find((c) => c.slug === slug)
  const noun = profile?.subject.plural.toLowerCase() ?? 'subjects'

  const nearest = (e: React.MouseEvent<SVGSVGElement>) => {
    const box = e.currentTarget.getBoundingClientRect()
    const x = ((e.clientX - box.left) / box.width) * W
    const y = ((e.clientY - box.top) / box.height) * H
    let best: number | null = null
    let reach = REACH ** 2
    dots.forEach((p, i) => {
      const d = (p.cx - x) ** 2 + (p.cy - y) ** 2
      if (d < reach) [best, reach] = [i, d]
    })
    setHover(best)
  }
  const at = hover === null ? null : dots[hover]

  return (
    <div className="space-y-2">
      <p className="text-neutral-600">
        Each dot is one of the past {noun}, placed by its embedding. Close dots are ones the search sees as alike.
      </p>
      <div className="grid gap-3 lg:grid-cols-[1fr_18rem] items-start">
        <Card
          title={`${count(dots.length)} past ${noun}`}
          aside={
            <span className="flex gap-3 items-center">
              <Key color={HIGHLIGHT} label={`${category?.name ?? 'no category picked'} (${count(picked.length)})`} />
              <Key color={OTHERS} label="all others" />
            </span>
          }
        >
          <div className="relative">
            <svg
              viewBox={`0 0 ${W} ${H}`}
              className="w-full block"
              role="img"
              aria-label={`Map of ${dots.length} past ${noun}; ${picked.length} in ${category?.name ?? ''} highlighted`}
              onMouseMove={nearest}
              onMouseLeave={() => setHover(null)}
            >
              {/* grey first, so the highlighted category is never hidden under the others */}
              {[false, true].map((on) =>
                dots.map(
                  (p, i) =>
                    p.categories.includes(slug) === on && (
                      <circle key={i} cx={p.cx} cy={p.cy} r={R} fill={on ? HIGHLIGHT : OTHERS} stroke="#fff"
                        strokeWidth={4} paintOrder="stroke" />
                    ),
                ),
              )}
              {at && (
                <circle cx={at.cx} cy={at.cy} r={R + 2} fill={at.categories.includes(slug) ? HIGHLIGHT : OTHERS}
                  stroke="#0b0b0b" strokeWidth={1.5} />
              )}
            </svg>
            {at && <Tip point={at} names={names} left={at.cx / W} top={at.cy / H} />}
          </div>
          <details>
            <summary className="cursor-pointer text-neutral-600">The {count(picked.length)} highlighted, as a list</summary>
            <ul className="columns-2 xl:columns-3 gap-4 pt-1">
              {picked.map((p, i) => (
                <li key={i}>
                  {p.title}
                  <span className="text-neutral-500">
                    {p.client ? ` · ${p.client}` : ''}
                    {p.year ? ` (${p.year})` : ''}
                  </span>
                </li>
              ))}
            </ul>
          </details>
        </Card>
        <Card title="Highlight a category">
          <ul>
            {map.categories.map((c) => (
              <li key={c.slug}>
                <button
                  onClick={() => setSlug(c.slug)}
                  className={`flex w-full gap-1.5 items-center text-left px-1 rounded ${c.slug === slug ? 'bg-blue-50 font-semibold' : 'hover:bg-neutral-50'}`}
                >
                  <Dot color={c.slug === slug ? HIGHLIGHT : OTHERS} />
                  <span className="flex-1">{c.name}</span>
                  <span className="tabular-nums text-neutral-500 font-normal">{count(c.count)}</span>
                </button>
              </li>
            ))}
          </ul>
        </Card>
      </div>
    </div>
  )
}

const Dot = ({ color }: { color: string }) => (
  <span className="inline-block w-2 h-2 rounded-full shrink-0" style={{ background: color }} />
)

const Key = ({ color, label }: { color: string; label: string }) => (
  <span className="flex gap-1.5 items-center">
    <Dot color={color} />
    {label}
  </span>
)

/** The hovered point, beside its dot; it flips to the other side near the right and bottom edges. */
function Tip(props: { point: Point; names: Map<string, string>; left: number; top: number }) {
  const { point, left, top } = props
  return (
    <div
      className="absolute z-10 pointer-events-none max-w-xs px-2 py-1 rounded border border-neutral-300 bg-white shadow"
      style={{
        left: `${left * 100}%`,
        top: `${top * 100}%`,
        transform: `translate(${left > 0.6 ? 'calc(-100% - 12px)' : '12px'}, ${top > 0.7 ? 'calc(-100% - 8px)' : '8px'})`,
      }}
    >
      <div className="font-semibold">{point.title}</div>
      <div className="text-neutral-600">{[point.client, point.year].filter(Boolean).join(' · ')}</div>
      <div className="text-neutral-600">{point.categories.map((c) => props.names.get(c) ?? c).join(', ')}</div>
    </div>
  )
}
