/** Small shared pieces of the form UI. The plain class names next to the Tailwind ones (`field`, `button`) style
 *  nothing by themselves: the demo's skin hooks on them (index.css, under `.demo-home`). */

export const inputCls = 'border border-neutral-300 rounded px-1.5 py-0.5'
/** A list with a title bar (a section's items, a part's fixed lines). */
export const boxCls = 'border border-neutral-300 rounded'
export const boxTitleCls = 'px-2 py-1 bg-neutral-100 border-b border-neutral-300 font-semibold flex justify-between'
export const buttonCls =
  'button px-2 py-0.5 rounded border border-neutral-300 hover:border-blue-600 disabled:text-neutral-400 disabled:hover:border-neutral-300'
export const primaryCls = 'button-primary px-3 py-1 rounded bg-blue-700 text-white disabled:bg-neutral-400'

/** A labelled field. What a field is for goes in its placeholder, not next to its label. */
export function Field(props: { label: string; children: React.ReactNode; span?: string }) {
  return (
    <label className={`field flex flex-col gap-0.5 ${props.span ?? ''}`}>
      <span className="text-neutral-600">{props.label}</span>
      {props.children}
    </label>
  )
}
