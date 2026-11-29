import { type FieldSpec, LIMITS, type SubjectInput } from './api'
import { useProfile } from './profile'
import { Field, inputCls } from './ui'

/** What is entered about one subject: its title and its summary, then the firm's own fields (profile.toml).
 *  `compact` (the demo's home form) folds the firm's fields away: a title and a summary are enough to draft. */
export function SubjectFields(props: {
  subject: SubjectInput
  onChange: (s: SubjectInput) => void
  autoFocus?: boolean
  compact?: boolean
}) {
  const spec = useProfile()?.subject
  const { subject } = props
  if (!spec) return null
  const detail = (key: string) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) =>
    props.onChange({ ...subject, details: { ...subject.details, [key]: e.target.value } })
  const extra = (f: FieldSpec) => (
    <Field key={f.key} label={f.label} span={f.rows > 1 ? 'col-span-full' : 'col-span-2'}>
      {f.rows > 1 ? (
        <textarea
          className={inputCls}
          rows={f.rows}
          maxLength={LIMITS.long}
          placeholder={f.hint}
          value={subject.details[f.key] ?? ''}
          onChange={detail(f.key)}
        />
      ) : (
        <input
          className={inputCls}
          maxLength={LIMITS.line}
          placeholder={f.hint}
          value={subject.details[f.key] ?? ''}
          onChange={detail(f.key)}
        />
      )}
    </Field>
  )
  // one-line fields first, then the text boxes
  const extras = [...spec.fields.filter((f) => f.rows <= 1), ...spec.fields.filter((f) => f.rows > 1)].map(extra)
  return (
    <div className="subject-fields grid grid-cols-4 gap-2">
      <Field label={spec.title_label} span="col-span-full">
        <input
          className={inputCls}
          required
          maxLength={LIMITS.line}
          value={subject.title}
          onChange={(e) => props.onChange({ ...subject, title: e.target.value })}
          autoFocus={props.autoFocus}
        />
      </Field>
      <Field label={spec.summary_label} span="col-span-full">
        <textarea
          className={`${inputCls} h-28`}
          required
          maxLength={LIMITS.long}
          placeholder={spec.summary_hint}
          value={subject.summary}
          onChange={(e) => props.onChange({ ...subject, summary: e.target.value })}
        />
      </Field>
      {props.compact && extras.length > 0 ? (
        <details className="more-fields col-span-full">
          <summary>More about this {spec.label.toLowerCase()}</summary>
          <div className="grid grid-cols-4 gap-2 pt-2">{extras}</div>
        </details>
      ) : (
        extras
      )}
    </div>
  )
}
