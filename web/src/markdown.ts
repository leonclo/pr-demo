import type { Profile, Proposal, Section } from './api'
import { money } from './format'

/** The saved proposal as Markdown, for pasting into a chat or a document: the header, the client's requests, then
 *  each subject with its brief, its highlights and its parts (selected items only, as in the spreadsheet). */
export function proposalMarkdown(p: Proposal, profile: Profile): string {
  const partKind = (kind: string) => profile.parts.find((x) => x.kind === kind)
  const section = (s: Section) => profile.items.find((i) => i.key === s)?.label ?? s
  const out: string[] = [`# ${p.subjects.map((s) => s.title).join(' | ')}`, '']
  const field = (name: string, value: string | null | undefined) => {
    if (value) out.push(`- ${name}: ${value}`)
  }
  const list = (name: string, items: string[]) => {
    if (items.length) out.push('', `**${name}**`, '', ...items.map((x) => `- ${x}`))
  }

  field(profile.client_label, p.client)
  for (const f of profile.proposal_fields) field(f.label, p.details[f.key])
  const amounts = p.parts.map((x) => x.amount).filter((a): a is number => a !== null)
  if (amounts.length) field('Total', money(amounts.reduce((a, b) => a + b, 0)))
  if (p.client_requests) out.push('', '## Client requests', '', p.client_requests)

  for (const subject of p.subjects) {
    out.push('', `## ${subject.title}`, '')
    field('Categories', subject.categories.map((c) => c.name).join(', '))
    for (const f of profile.subject.fields.filter((x) => x.rows <= 1)) field(f.label, subject.details[f.key])
    out.push('', `**${profile.subject.summary_label}**`, '', subject.summary)
    for (const f of profile.subject.fields.filter((x) => x.rows > 1)) {
      if (subject.details[f.key]) out.push('', `**${f.label}**`, '', subject.details[f.key])
    }
    list(profile.highlights_label, subject.highlights)
    const parts = p.parts.filter((x) => x.subject_id === subject.id)
    if (!parts.length) out.push('', '_Not drafted yet._')
    for (const part of parts) {
      const kind = partKind(part.kind)
      out.push('', `### ${kind?.label ?? part.kind}`, '')
      if (part.start_date || part.end_date) field('Dates', `${part.start_date ?? '?'} to ${part.end_date ?? '?'}`)
      if (part.amount !== null) field('Amount', money(part.amount))
      for (const s of Object.keys(part.sections) as Section[]) {
        list(section(s), (part.sections[s] ?? []).filter((i) => i.selected).map((i) => i.text))
      }
      if (kind?.fixed.length) list(kind.fixed_label, kind.fixed)
    }
  }
  return `${out.join('\n')}\n`
}
