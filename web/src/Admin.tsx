import { AdminData } from './AdminData'
import { AdminMap } from './AdminMap'
import { AdminOverview } from './AdminOverview'
import { AdminPrompts } from './AdminPrompts'
import { AdminSettings } from './AdminSettings'

/** Under the hood. `#/inside` and its tabs are open to everyone who can use the app (and to the demo's visitors):
 *  what the search index holds, the map of the past proposals, and the prompt text, read-only. `#/admin` adds what
 *  is for the people in ADMIN_EMAILS: use and spend, settings, and editing the prompt text. */
export function Admin({ tab, admin }: { tab: string; admin: boolean }) {
  const base = admin ? '#/admin' : '#/inside'
  const tabs: [string, string][] = [
    ...(admin ? ([['', 'Overview']] as [string, string][]) : []),
    [admin ? 'data' : '', 'Data & search index'],
    ['map', 'Map'],
    ['prompts', 'Prompts'],
    ...(admin ? ([['settings', 'Settings']] as [string, string][]) : []),
  ]
  const current = tabs.some(([slug]) => slug === tab) ? tab : ''
  const page = admin && current === '' ? 'overview' : current || 'data'
  return (
    <div className="inside space-y-3">
      <nav className="tabs flex flex-wrap gap-1 border-b border-neutral-300">
        {tabs.map(([slug, label]) => (
          <a
            key={slug}
            href={slug ? `${base}/${slug}` : base}
            aria-current={slug === current ? 'page' : undefined}
            className={`px-3 py-1 -mb-px border border-b-0 rounded-t ${slug === current ? 'bg-white border-neutral-300 font-semibold' : 'border-transparent text-neutral-600'}`}
          >
            {label}
          </a>
        ))}
      </nav>
      {page === 'overview' ? (
        <AdminOverview />
      ) : page === 'settings' ? (
        <AdminSettings />
      ) : page === 'prompts' ? (
        <AdminPrompts readOnly={!admin} />
      ) : page === 'map' ? (
        <AdminMap />
      ) : (
        <AdminData />
      )}
    </div>
  )
}
