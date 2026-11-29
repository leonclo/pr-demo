import { useQuery } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { Admin } from './Admin'
import { api, ApiError } from './api'
import { DemoChallenge, DemoHome, DemoUnlock, Mark } from './Demo'
import { Editor } from './Editor'
import { Home } from './Home'
import { useDemo } from './profile'
import { ProposalForm } from './ProposalForm'

/** `#/` home (new, or open one of your own), `#/all` home with everyone's proposals (linked from the admin page),
 *  `#/new` the new-proposal form, `#/p/<id>` a proposal, `#/inside[/<tab>]` under the hood (read-only, for
 *  everyone), `#/admin[/<tab>]` the same plus what is for ADMIN_EMAILS. The public demo has its own home page,
 *  which holds the form. */
type Route =
  | { page: 'home'; everyone: boolean }
  | { page: 'new' }
  | { page: 'inside'; tab: string; admin: boolean }
  | { page: 'proposal'; id: number }

function routeFromHash(): Route {
  const hash = window.location.hash
  const id = Number(/^#\/p\/(\d+)/.exec(hash)?.[1])
  if (id) return { page: 'proposal', id }
  if (hash.startsWith('#/new')) return { page: 'new' }
  const inside = /^#\/(admin|inside)(?:\/(\w*))?/.exec(hash)
  if (inside) return { page: 'inside', tab: inside[2] ?? '', admin: inside[1] === 'admin' }
  return { page: 'home', everyone: hash.startsWith('#/all') }
}

export default function App() {
  const [route, setRoute] = useState<Route>(routeFromHash)
  useEffect(() => {
    const onHash = () => setRoute(routeFromHash())
    window.addEventListener('hashchange', onHash)
    return () => window.removeEventListener('hashchange', onHash)
  }, [])
  const proposalId = route.page === 'proposal' ? route.id : null

  const proposal = useQuery({
    queryKey: ['proposal', proposalId],
    queryFn: () => api.get(proposalId!),
    enabled: proposalId !== null,
  })
  // what things are called comes from the firm's profile; in the demo this first call is also where a gate answers
  const profileQ = useQuery({ queryKey: ['profile'], queryFn: api.profile, staleTime: Infinity, retry: false })
  const profile = profileQ.data
  const me = useQuery({ queryKey: ['me'], queryFn: api.me, staleTime: Infinity })
  const demo = useDemo()
  useEffect(() => {
    if (profile) document.title = `${profile.name} proposals`
  }, [profile])
  if (profileQ.error instanceof ApiError && profileQ.error.code === 'demo_password') return <DemoUnlock />
  if (profileQ.error instanceof ApiError && profileQ.error.code === 'demo_challenge') {
    return <DemoChallenge siteKey={profileQ.error.siteKey!} />
  }
  if (!profile || me.isPending) return null // `me` says whether this is the demo: wait, so its skin never flashes in

  const page =
    route.page === 'proposal' ? (
      proposal.isLoading ? (
        <p className="result-message" role="status">Loading proposal…</p>
      ) : proposal.error ? (
        <p className="result-message text-red-700" role="alert">{String(proposal.error)}</p>
      ) : (
        <Editor key={proposal.data!.id} proposal={proposal.data!} />
      )
    ) : route.page === 'inside' ? (
      <div className="inside-page">
        <Admin tab={route.tab} admin={route.admin && !!me.data?.is_admin} />
      </div>
    ) : demo ? (
      <DemoHome profile={profile} />
    ) : route.page === 'home' ? (
      <Home everyone={route.everyone} />
    ) : (
      <ProposalForm onDone={(p) => (window.location.hash = `#/p/${p.id}`)} />
    )

  if (demo) {
    return (
      <div className={`demo-home${route.page === 'home' || route.page === 'new' ? '' : ' demo-results'}`}>
        <header className="app-header">
          <a className="brand" href="#/">
            <Mark className="brand-mark" />
            <span className="brand-name">{profile.name}</span>
            <span className="brand-product">proposal assistant</span>
          </a>
          <nav className="header-nav" aria-label="Pages">
            <a href="#/" aria-current={route.page === 'home' || route.page === 'new' ? 'page' : undefined}>
              Proposals
            </a>
            <a href="#/inside" aria-current={route.page === 'inside' ? 'page' : undefined}>
              Under the hood
            </a>
            <span className="demo-tag" title={`${profile.name} is made up. Its data is invented.`}>
              Demo
            </span>
          </nav>
        </header>
        {page}
      </div>
    )
  }
  return (
    <div className="max-w-[1400px] mx-auto p-3 space-y-3">
      <header className="flex items-baseline gap-3">
        <h1 className="text-base font-semibold">
          <a href="#/">{profile.name} proposals</a>
        </h1>
        {route.page !== 'home' && (
          <a className="text-blue-700 underline" href="#/">
            your proposals
          </a>
        )}
        {route.page === 'proposal' && (
          <a className="text-blue-700 underline" href="#/new">
            new
          </a>
        )}
        <span className="ml-auto text-neutral-500">
          {route.page === 'proposal' && 'changes are saved automatically · '}
          <a className="mr-2 text-blue-700 underline" href={me.data?.is_admin ? '#/admin' : '#/inside'}>
            {me.data?.is_admin ? 'admin' : 'under the hood'}
          </a>
          {me.data?.email}
          {me.data?.auth_enabled && (
            <button
              className="ml-2 text-blue-700 underline"
              onClick={() => api.logout().then(() => (window.location.href = '/auth/login'))}
            >
              sign out
            </button>
          )}
        </span>
      </header>
      {page}
    </div>
  )
}
