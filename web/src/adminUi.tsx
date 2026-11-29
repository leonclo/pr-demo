/** Pieces the admin page's tabs share. */

export function Card(props: { title: string; aside?: React.ReactNode; children: React.ReactNode }) {
  return (
    <section className="border border-neutral-300 rounded">
      <h2 className="px-2 py-1 bg-neutral-100 border-b border-neutral-300 font-semibold flex flex-wrap gap-3 items-baseline">
        <span>{props.title}</span>
        <span className="ml-auto font-normal text-neutral-600">{props.aside}</span>
      </h2>
      <div className="p-2 space-y-2">{props.children}</div>
    </section>
  )
}

/** A plain table; the first column is text, the others are right-aligned figures unless `text` names them. */
export function Table(props: { head: string[]; rows: React.ReactNode[][]; text?: number[]; empty?: string }) {
  const left = new Set([0, ...(props.text ?? [])])
  if (!props.rows.length) return <p className="text-neutral-500">{props.empty ?? 'nothing yet'}</p>
  return (
    <div className="overflow-x-auto">
      <table className="w-full">
        <thead>
          <tr className="text-neutral-500 border-b border-neutral-200">
            {props.head.map((h, i) => (
              <th key={h} className={`font-normal px-1.5 py-0.5 ${left.has(i) ? 'text-left' : 'text-right'}`}>
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-neutral-100">
          {props.rows.map((row, r) => (
            <tr key={r}>
              {row.map((cell, i) => (
                <td key={i} className={`px-1.5 py-0.5 ${left.has(i) ? '' : 'text-right tabular-nums'}`}>
                  {cell}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

/** A link: outside pages open in a new tab, pages of the app (`#/...`) in this one. */
export function Out({ href, children }: { href: string; children: React.ReactNode }) {
  return (
    <a className="text-blue-700 underline" href={href} target={href.startsWith('#') ? undefined : '_blank'} rel="noreferrer">
      {children}
    </a>
  )
}
