import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Card, Table } from './adminUi'
import { api, type Setting } from './api'
import { when } from './format'
import { buttonCls, inputCls } from './ui'

/** The admin page's Settings tab: what can be changed without a restart, and who changed what. */
export function AdminSettings() {
  const page = useQuery({ queryKey: ['admin-settings'], queryFn: api.adminSettings })
  if (page.isLoading) return <p>Loading…</p>
  if (page.error) return <p className="text-red-700">{String(page.error)}</p>
  const { settings, log } = page.data!
  return (
    <div className="space-y-3 max-w-5xl">
      <Card title="Settings" aside="a saved change applies at once, to everyone">
        <table className="w-full">
          <thead>
            <tr className="text-neutral-500 border-b border-neutral-200 text-left">
              {['Setting', 'Value', 'Built-in value', 'Changed', ''].map((h) => (
                <th key={h} className="font-normal px-1.5 py-0.5">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-neutral-100">
            {settings.map((s) => (
              <SettingRow key={`${s.key}=${s.value}`} setting={s} />
            ))}
          </tbody>
        </table>
        <p className="text-neutral-500">
          The built-in value comes from the environment (ANTHROPIC_MODEL). The models offered are the ones with a price
          in app/llm_prices.toml, so their spend can be shown.
        </p>
      </Card>
      <Card title="Changes" aside="settings and prompt text, newest first">
        <Table
          head={['When', 'Who', 'What', 'New value']}
          text={[1, 2, 3]}
          rows={log.map((e) => [when(e.at), e.by ?? '–', e.label, e.value ?? 'back to the built-in value'])}
          empty="nothing has been changed yet"
        />
      </Card>
    </div>
  )
}

function SettingRow({ setting }: { setting: Setting }) {
  const qc = useQueryClient()
  const [draft, setDraft] = useState(setting.value)
  const save = useMutation({
    mutationFn: (next: string | null) => api.adminSave(setting.key, next),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['admin-settings'] })
      qc.invalidateQueries({ queryKey: ['admin'] }) // the overview shows what is in force
    },
  })
  const options = [...new Set([...(setting.options ?? []), setting.value, setting.default])]
  return (
    <tr>
      <td className="px-1.5 py-1">{setting.label}</td>
      <td className="px-1.5 py-1">
        <select className={inputCls} value={draft} onChange={(e) => setDraft(e.target.value)}>
          {options.map((o) => (
            <option key={o}>{o}</option>
          ))}
        </select>
        {save.error && <p className="text-red-700">{save.error.message}</p>}
      </td>
      <td className="px-1.5 py-1 text-neutral-600">{setting.default}</td>
      <td className="px-1.5 py-1 text-neutral-600">
        {setting.changed ? `${setting.changed.by ?? 'someone'}, ${when(setting.changed.at)}` : '–'}
      </td>
      <td className="px-1.5 py-1 text-right whitespace-nowrap">
        <button className={buttonCls} disabled={save.isPending || draft === setting.value} onClick={() => save.mutate(draft)}>
          Save
        </button>
        {setting.changed && (
          <button className={`${buttonCls} ml-1`} disabled={save.isPending} onClick={() => save.mutate(null)}>
            Use built-in
          </button>
        )}
      </td>
    </tr>
  )
}
