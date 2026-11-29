import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { api, type DemoDraft, type Profile } from './api'
import { ProposalForm } from './ProposalForm'
import { showTurnstile } from './turnstile'
import { inputCls, primaryCls } from './ui'

/** The public demo (DEMO_MODE): its home page and the two gates (bot check, shared password). The proposal pages
 *  themselves are the app's own, in the demo's skin (index.css). */

/** The product's mark: a page with a target on it (also public/favicon.svg). */
export function Mark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 32 32" className={className} fill="none" strokeWidth={2} strokeLinecap="round"
      strokeLinejoin="round" aria-hidden>
      <path className="mark-page" d="M8 5h11l5 5v17H8z" />
      <path className="mark-page" d="M19 5v5h5" />
      <circle className="mark-target" cx="16.5" cy="19.5" r="3.6" />
    </svg>
  )
}

/** The demo's home page: what it does in a line, then the two ways in side by side. */
export function DemoHome({ profile }: { profile: Profile }) {
  return (
    <main className="home">
      <section className="hero">
        <h1>Paste a brief. Get a first draft.</h1>
        <p>
          {profile.name} is {profile.about || 'a made-up firm'}. Its catalog and past proposals are invented.
        </p>
      </section>
      <div className="home-columns">
        <DemoDrafts />
        <DemoForm />
      </div>
      <DemoFooter />
    </main>
  )
}

/** The first way in: open a finished proposal (the visitor's own copy of a sample; no waiting, no draft spent).
 *  The visitor's own drafts follow. */
function DemoDrafts() {
  const { data, isPending } = useQuery({ queryKey: ['demo', 'drafts'], queryFn: api.demoDrafts })
  const drafts = data ?? []
  const groups: [string, DemoDraft[]][] = [
    ['Open an example', drafts.filter((d) => d.sample)],
    ['Your drafts', drafts.filter((d) => !d.sample)],
  ]
  return (
    <div className="home-drafts">
      {groups.map(([label, rows], i) =>
        rows.length > 0 || i === 0 ? (
          <section key={label}>
            <h2>{label}</h2>
            {rows.length > 0 ? (
              <ul className="rows">
                {rows.map((d) => (
                  <li key={d.id}>
                    <a href={`#/p/${d.id}`}>
                      <span className="row-title">
                        {d.title}
                        {d.more > 0 && ` + ${d.more} more`}
                      </span>
                      <span className="row-meta">{d.drafted ? d.client : 'not drafted yet'}</span>
                    </a>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="rows-empty">{isPending ? 'Loading…' : 'The examples are being drafted. Reload in a minute.'}</p>
            )}
          </section>
        ) : null,
      )}
    </div>
  )
}

/** The second way in: the form, filled in with the starter brief once it has loaded (empty if the firm has none). */
function DemoForm() {
  const starter = useQuery({ queryKey: ['demo', 'starter'], queryFn: api.demoStarter, staleTime: Infinity, retry: false })
  return (
    <section className="home-form">
      <h2>Or draft your own</h2>
      {!starter.isPending && (
        <ProposalForm starter={starter.data?.subjects ? starter.data : undefined}
          onDone={(p) => (window.location.hash = `#/p/${p.id}`)} />
      )}
    </section>
  )
}

/** How a draft is made, a line per step, and the small print. */
function DemoFooter() {
  const status = useQuery({ queryKey: ['demo', 'status'], queryFn: api.demoStatus }).data
  const steps = [
    'Claude reads the brief.',
    'Search finds similar past proposals and catalog items.',
    'Claude picks from them and keeps each item’s source.',
    'You edit, revise and download.',
  ]
  return (
    <footer className="home-footer">
      <ol className="steps">
        {steps.map((step) => (
          <li key={step}>{step}</li>
        ))}
      </ol>
      <p className="fine-print">
        FastAPI, Postgres, Qdrant, EmbeddingGemma with BM25, Claude and React.
        {status && ` Drafts are deleted after ${status.retention_hours} hours.`}
      </p>
    </footer>
  )
}

/** The bot check (TURNSTILE_SITE_KEY): most people pass it without clicking, and the session cookie remembers them. */
export function DemoChallenge({ siteKey }: { siteKey: string }) {
  const qc = useQueryClient()
  const box = useRef<HTMLDivElement>(null)
  const [blocked, setBlocked] = useState(false)
  const { mutate: pass, error } = useMutation({ mutationFn: api.demoChallenge, onSuccess: () => qc.resetQueries() })
  useEffect(() => {
    const shown = showTurnstile(box.current!, siteKey, (token) => pass(token), () => setBlocked(true))
    shown.catch(() => setBlocked(true))
    return () => {
      shown.then((remove) => remove(), () => {})
    }
  }, [siteKey, pass])
  const problem = error?.message ?? (blocked && 'The check couldn’t run. An ad blocker may be stopping it.')
  return (
    <div className="demo-home demo-gate">
      <main>
        <h1>Checking you’re not a bot</h1>
        <p>This takes a few seconds.</p>
        <div ref={box} className="gate-widget" />
        {problem && (
          <>
            <p className="gate-error" role="alert">{problem}</p>
            <button className={primaryCls} onClick={() => window.location.reload()}>Try again</button>
          </>
        )}
      </main>
    </div>
  )
}

export function DemoUnlock() {
  const qc = useQueryClient()
  const [password, setPassword] = useState('')
  const unlock = useMutation({ mutationFn: () => api.demoUnlock(password), onSuccess: () => qc.resetQueries() })
  return (
    <div className="demo-home demo-gate">
      <form
        onSubmit={(e) => {
          e.preventDefault()
          unlock.mutate()
        }}
      >
        <h1>Enter the demo’s password</h1>
        <input
          className={inputCls}
          type="password"
          aria-label="Password"
          value={password}
          autoFocus
          onChange={(e) => setPassword(e.target.value)}
        />
        <button type="submit" className={primaryCls} disabled={!password || unlock.isPending}>
          Open the demo
        </button>
        {unlock.error && <p className="gate-error" role="alert">{String(unlock.error)}</p>}
      </form>
    </div>
  )
}
