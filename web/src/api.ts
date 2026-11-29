/** An item type's key from the firm's profile: also the name of a section of a proposal part. */
export type Section = string

/** An extra field of the subject or of the proposal's header, defined by the firm (profile.toml). */
export interface FieldSpec {
  key: string
  label: string
  hint: string
  /** More than 1: a text box of this many rows. */
  rows: number
}

export interface PartKind {
  kind: string
  label: string
  sections: Section[]
  /** Has run dates and an amount. */
  priced: boolean
  /** Lines every part of this kind lists, under `fixed_label`. */
  fixed: string[]
  fixed_label: string
  note: string | null
}

/** What the firm calls things, and which fields, sections and parts it has (GET /api/profile). */
export interface Profile {
  name: string
  /** One phrase about the firm, for the public demo's pages. */
  about: string
  subject: {
    label: string
    plural: string
    title_label: string
    summary_label: string
    summary_hint: string
    fields: FieldSpec[]
  }
  client_label: string
  proposal_fields: FieldSpec[]
  highlights_label: string
  items: { key: Section; label: string; searchable: boolean }[]
  parts: PartKind[]
  parts_label: string
  default_parts: string[]
}

export interface SectionItem {
  item_id: number
  text: string
  source: string // catalog | history | llm | user
  selected: boolean
  provenance: string
}

export interface Candidate {
  id: number
  text: string
  source: string
  provenance: string
}

export interface Part {
  id: number
  subject_id: number
  kind: string
  sections: Partial<Record<Section, SectionItem[]>>
  suggestions: Partial<Record<Section, Candidate[]>>
  start_date: string | null
  end_date: string | null
  amount: number | null
}

/** What is entered about a subject: a title, a summary and the firm's own fields by key. */
export interface SubjectInput {
  title: string
  summary: string
  details: Record<string, string>
}

export interface Subject extends SubjectInput {
  id: number
  highlights: string[]
  drafted: boolean
  /** What Claude read the subject's categories to be, at its last draft. */
  categories: { slug: string; name: string; confidence: number }[]
  revisions: string[]
}

export interface Proposal {
  id: number
  client: string | null
  /** The firm's header fields by key. */
  details: Record<string, string>
  parts_requested: string[]
  /** What the client asked for: hard constraints for every subject's draft. */
  client_requests: string | null
  subjects: Subject[]
  parts: Part[]
  timings_s: Record<string, number> | null
}

/** A row of the home page's list. */
export interface ProposalSummary {
  id: number
  titles: string[]
  client: string | null
  created_by: string | null
  updated_at: string
}

export interface ProposalIn {
  subjects: SubjectInput[]
  client: string | null
  details: Record<string, string>
  parts: string[]
  client_requests?: string | null
}

export type HeaderEdit = Partial<Pick<Proposal, 'client' | 'details' | 'client_requests'>>

export interface PartEdit {
  /** The full ordered state of each section given. */
  sections?: Partial<Record<Section, { item_id: number; selected: boolean }[]>>
  start_date?: string
  end_date?: string
  amount?: number
  clear_amount?: boolean
}

/** A past subject similar to one being drafted, with what its proposal had. */
export interface SimilarSubject {
  subject_id: number
  proposal_id: number
  title: string
  client: string | null
  year: number | null
  categories: string[]
  similarity: number
  highlights: string[]
  parts: { kind: string; label: string; sections: Partial<Record<Section, { id: number; text: string; source: string }[]>> }[]
}

/** The server's limits on text fields, in characters (app/api.py). */
export const LIMITS = { line: 300, note: 2000, long: 5000 }

/** Error with a machine-readable code (demo_password, demo_challenge, demo_quota). */
export class ApiError extends Error {
  code: string
  siteKey?: string // demo_challenge: the bot check's public key
  constructor(message: string, code: string, siteKey?: string) {
    super(message)
    this.code = code
    this.siteKey = siteKey
  }
}

async function req<T>(method: string, url: string, body?: unknown): Promise<T> {
  const r = await fetch(url, {
    method,
    headers: body ? { 'Content-Type': 'application/json' } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  })
  if (r.status === 401) {
    const detail = await r.json().then((j) => j.detail, () => null)
    if (detail && typeof detail === 'object' && (detail.code === 'demo_password' || detail.code === 'demo_challenge')) {
      throw new ApiError(detail.message, detail.code, detail.site_key)
    }
    // session missing or expired: sign in, then come back here
    window.location.href = `/auth/login?${new URLSearchParams({ next: location.pathname + location.hash })}`
    throw new Error('sign in required')
  }
  if (!r.ok) {
    const detail = await r.json().then((j) => j.detail, () => r.statusText)
    if (Array.isArray(detail)) throw new Error(detail.map((d) => d.msg).join('; ')) // a field over its limit
    if (detail && typeof detail === 'object' && 'code' in detail) throw new ApiError(detail.message, detail.code)
    throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail))
  }
  return r.json()
}

export interface Me {
  email: string
  name: string
  auth_enabled: boolean
  /** Listed in ADMIN_EMAILS (or sign-in is off): may open the admin page. Never a demo visitor. */
  is_admin: boolean
  demo: boolean // the public demo: anonymous visitor, capped drafts
}

export interface DemoStatus {
  drafts_left: number
  drafts_per_visitor: number
  retention_hours: number
}

export interface DemoDraft {
  id: number
  title: string
  client: string | null
  summary: string | null
  /** Further subjects of the proposal beyond the one named. */
  more: number
  sample: boolean
  drafted: boolean
  created_at: string
}

interface SpendRow {
  calls: number
  input_tokens: number
  output_tokens: number
  cost: number
}

/** What the firm's data files loaded and what of it the search index holds (GET /api/inside). */
export interface InsideData {
  items: { key: Section; label: string; searchable: boolean; catalog?: number; history?: number; llm?: number; user?: number }[]
  categories: number
  past_subjects: number
  index: { items: number; past_subjects: number } | null
  embedding_model: string
  loads: { at: string; counts: { catalog_items: number; past_proposals: number; past_subjects: number } }[]
}

/** The admin page's own figures (GET /api/admin). */
export interface AdminData {
  proposals: { who: string | null; proposals: number; last_change: string | null }[]
  spend: {
    months: (SpendRow & { month: string })[]
    purposes: (SpendRow & { purpose: string })[]
    people: (SpendRow & { who: string; proposals: number })[]
    per_proposal: number | null
    this_month: number
    total: number
    since: string | null
    unpriced_models: string[]
  }
  settings: { name: string; value: string; note: string }[]
}

export interface PastSubject {
  subject_id: number
  proposal_id: number
  title: string
  client: string | null
  year: number | null
  categories: string[]
  similarity: number
}

/** Who last changed something on the admin page, and when; null while it is at its default. */
export type Changed = { by: string | null; at: string } | null

/** A setting the admin page can change (app/admin_edit.py). */
export interface Setting {
  key: string
  label: string
  kind: 'choice'
  options: string[] | null
  default: string
  value: string
  changed: Changed
}

export interface SettingsPage {
  settings: Setting[]
  /** The latest changes to settings and prompt text; value null = set back to the default. */
  log: { label: string; at: string; by: string | null; value: string | null }[]
}

/** A piece of prompt text: the house rules, or an entry of the firm's prompts.toml. */
export interface PromptText {
  key: string
  default: string
  value: string
  /** The $names the app fills in: an edit must keep exactly these. */
  placeholders: string[]
  changed: Changed
}

export interface TextVersion {
  id: number
  /** null: this version set the text back to the built-in one. */
  value: string | null
  by: string | null
  at: string
}

export interface SubjectMap {
  /** x, y in 0..1; subjects the search index sees as similar sit close together. */
  points: { x: number; y: number; title: string; client: string | null; year: number | null; categories: string[] }[]
  /** Most common first. */
  categories: { slug: string; name: string; count: number }[]
}

const query = (params: Record<string, string>) => new URLSearchParams(params).toString()

export const api = {
  me: () => req<Me>('GET', '/api/me'),
  profile: () => req<Profile>('GET', '/api/profile'),
  status: () => req<{ items: number; past_subjects: number }>('GET', '/api/status'),
  logout: () => req<{ ok: boolean }>('POST', '/auth/logout'),

  /** The signed-in user's own proposals; `everyone`: all of them (the #/all page). */
  list: (everyone: boolean) => req<ProposalSummary[]>('GET', `/api/proposals${everyone ? '?scope=all' : ''}`),
  get: (id: number) => req<Proposal>('GET', `/api/proposals/${id}`),
  create: (p: ProposalIn) => req<Proposal>('POST', '/api/proposals', p),
  update: (id: number, body: HeaderEdit) => req<Proposal>('PATCH', `/api/proposals/${id}`, body),
  /** Drafts one subject (the browser drafts one by one to show progress). */
  draft: (id: number, subjectId: number) => req<Proposal>('POST', `/api/proposals/${id}/draft?subject_id=${subjectId}`),
  revise: (id: number, instructions: string, subjectId: number) =>
    req<Proposal>('POST', `/api/proposals/${id}/revise`, { instructions, subject_id: subjectId }),
  addSubject: (id: number, subject: SubjectInput) => req<Proposal>('POST', `/api/proposals/${id}/subjects`, subject),
  updateSubject: (id: number, subjectId: number, body: Partial<SubjectInput> & { highlights?: string[] }) =>
    req<Proposal>('PATCH', `/api/proposals/${id}/subjects/${subjectId}`, body),
  removeSubject: (id: number, subjectId: number) => req<Proposal>('DELETE', `/api/proposals/${id}/subjects/${subjectId}`),
  updatePart: (id: number, partId: number, body: PartEdit) =>
    req<Proposal>('PUT', `/api/proposals/${id}/parts/${partId}`, body),
  similar: (id: number, subjectId: number) =>
    req<SimilarSubject[]>('GET', `/api/proposals/${id}/similar?subject_id=${subjectId}`),
  xlsxUrl: (id: number) => `/api/proposals/${id}/export.xlsx`,

  search: (section: Section, q: string, categories: string[]) =>
    req<Candidate[]>(
      'GET',
      `/api/catalog/search?${query({ section, q, ...(categories.length ? { categories: categories.join(',') } : {}) })}`,
    ),
  createItem: (section: Section, text: string) => req<Candidate>('POST', '/api/items', { section, text }),

  /** Under the hood: readable by anyone signed in, and by demo visitors. */
  inside: () => req<InsideData>('GET', '/api/inside'),
  insideSimilar: (q: string) => req<PastSubject[]>('GET', `/api/inside/similar?${query({ q })}`),
  insideMap: () => req<SubjectMap>('GET', '/api/inside/map'),
  insideTexts: () => req<PromptText[]>('GET', '/api/inside/texts'),

  admin: () => req<AdminData>('GET', '/api/admin'),
  adminSettings: () => req<SettingsPage>('GET', '/api/admin/settings'),
  adminHistory: (key: string) => req<TextVersion[]>('GET', `/api/admin/history?${query({ key })}`),
  /** Save a setting or a prompt text; null puts its default back. */
  adminSave: (key: string, value: string | null) => req<{ ok: boolean }>('PUT', '/api/admin/overrides', { key, value }),
  /** A drafted subject as it stands and as the edited text would draft it (one Claude call, nothing saved). */
  adminTry: (key: string, value: string, proposalId: number) =>
    req<{ title: string; before: string; after: string }>('POST', '/api/admin/texts/try', {
      key,
      value,
      proposal_id: proposalId,
    }),

  demoStatus: () => req<DemoStatus>('GET', '/api/demo/status'),
  demoDrafts: () => req<DemoDraft[]>('GET', '/api/demo/drafts'),
  /** The brief the demo's form opens with; an empty object when the firm has none. */
  demoStarter: () => req<Partial<ProposalIn>>('GET', '/api/demo/starter'),
  demoUnlock: (password: string) => req<{ ok: boolean }>('POST', '/auth/demo/unlock', { password }),
  demoChallenge: (token: string) => req<{ ok: boolean }>('POST', '/auth/demo/challenge', { token }),
}
