import { useQuery } from '@tanstack/react-query'
import { Card, Out, Table } from './adminUi'
import { type AdminData, api } from './api'
import { count, day, money, when } from './format'

const PURPOSES: Record<string, string> = { extract: 'reading the brief', curate: 'picking from the candidates' }

const millions = (n: number) => `${(n / 1_000_000).toFixed(2)}M`

/** The admin page's first tab: who drafts, what Claude costs, and the variables in force. Read-only. */
export function AdminOverview() {
  const admin = useQuery({ queryKey: ['admin'], queryFn: api.admin })
  if (admin.isLoading) return <p>Loading…</p>
  if (admin.error) return <p className="text-red-700">{String(admin.error)}</p>
  const d = admin.data!
  return (
    <div className="space-y-3">
      <div className="grid gap-3 xl:grid-cols-2 items-start">
        <Card title="Proposals" aside={<Out href="#/all">everyone’s list</Out>}>
          <Table
            head={['Started by', 'Proposals', 'Last change']}
            rows={d.proposals.map((r) => [r.who ?? 'nobody recorded', r.proposals, when(r.last_change)])}
            empty="no proposals yet"
          />
        </Card>
        <Spend spend={d.spend} />
      </div>
      <Settings rows={d.settings} />
    </div>
  )
}

function Spend({ spend }: { spend: AdminData['spend'] }) {
  return (
    <Card title="Claude spend" aside={spend.since ? `since ${day(spend.since)}` : undefined}>
      <p>
        <b>{money(spend.this_month)}</b> this month · <b>{money(spend.total)}</b> in all
        {spend.per_proposal !== null && (
          <>
            {' '}
            · about <b>{money(spend.per_proposal)}</b> per proposal
          </>
        )}
      </p>
      {spend.unpriced_models.length > 0 && (
        <p className="px-2 py-1 rounded bg-amber-100 text-amber-800">
          No price listed for {spend.unpriced_models.join(', ')}: its calls count as $0 until it is added to
          app/llm_prices.toml.
        </p>
      )}
      <Table
        head={['Month', 'Calls', 'Tokens in', 'Tokens out', 'Cost']}
        rows={spend.months.map((m) => [m.month, count(m.calls), millions(m.input_tokens), millions(m.output_tokens), money(m.cost)])}
        empty="no Claude calls logged yet"
      />
      <Table
        head={['Spent on', 'Calls', 'Cost']}
        rows={spend.purposes.map((p) => [PURPOSES[p.purpose] ?? p.purpose, count(p.calls), money(p.cost)])}
        empty=""
      />
      <Table
        head={['For whom', 'Proposals', 'Calls', 'Cost']}
        rows={spend.people.map((p) => [p.who, p.proposals, count(p.calls), money(p.cost)])}
        empty=""
      />
      <p className="text-neutral-500">
        Worked out from the tokens of every call and the prices in app/llm_prices.toml. The Claude Console has the
        actual bill.
      </p>
    </Card>
  )
}

function Settings({ rows }: { rows: AdminData['settings'] }) {
  const tone = (value: string) =>
    value === 'not set' || value === 'nobody' || value === 'sign-in off'
      ? 'text-amber-700'
      : value === 'set' || value === 'sign-in on'
        ? 'text-green-700'
        : ''
  return (
    <Card title="Variables in force" aside="set in the environment; a change needs a restart">
      <Table
        head={['Variable', 'Now', 'What it does']}
        text={[1, 2]}
        rows={rows.map((r) => [
          <code key="name">{r.name}</code>,
          <span key="value" className={tone(r.value)}>
            {r.value}
          </span>,
          <span key="note" className="text-neutral-600">
            {r.note}
          </span>,
        ])}
      />
    </Card>
  )
}
