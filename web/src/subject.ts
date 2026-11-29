import type { SubjectInput } from './api'

export const EMPTY_SUBJECT: SubjectInput = { title: '', summary: '', details: {} }

/** Trimmed, and without the fields left empty: "not filled in" never reaches Claude as an empty field. */
export function cleanSubject(s: SubjectInput): SubjectInput {
  const details = Object.fromEntries(
    Object.entries(s.details)
      .map(([k, v]) => [k, v.trim()])
      .filter(([, v]) => v),
  )
  return { title: s.title.trim(), summary: s.summary.trim(), details }
}
