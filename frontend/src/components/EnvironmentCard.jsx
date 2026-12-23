import { useState } from 'react'
import { changeState, getFlag } from '../api.js'
import { STATUS_LABELS } from '../environments.js'
import ConfirmProdChange from './ConfirmProdChange.jsx'
import ErrorBanner from './ErrorBanner.jsx'
import StateBadge from './StateBadge.jsx'
import TenantEditor, { mergeTenants } from './TenantEditor.jsx'

export default function EnvironmentCard({ flagKey, env, initial }) {
  const [saved, setSaved] = useState(initial)
  const [status, setStatus] = useState(initial.status)
  const [tenants, setTenants] = useState(initial.tenants)
  const [tenantText, setTenantText] = useState('') // typed but not added yet
  const [confirming, setConfirming] = useState(false)
  const [busy, setBusy] = useState(false)
  const [done, setDone] = useState(false)
  const [error, setError] = useState(null)

  const draft = mergeTenants(tenants, tenantText)

  function edit(setter) {
    return (value) => {
      setter(value)
      setDone(false)
      // A conflict stays visible: saving keeps failing until the card is reloaded.
      if (error?.code !== 'VERSION_CONFLICT') setError(null)
    }
  }

  function apply(state) {
    setSaved(state)
    setStatus(state.status)
    setTenants(state.tenants)
    setTenantText('')
  }

  async function run(action) {
    setBusy(true)
    setDone(false)
    try {
      await action()
      setError(null)
    } catch (failure) {
      setError(failure) // the user's input is kept
    } finally {
      setBusy(false)
    }
  }

  function save() {
    setConfirming(false)
    run(async () => {
      apply(await changeState(flagKey, env, { status, tenants: draft, version: saved.version }))
      setDone(true)
    })
  }

  function submit(event) {
    event.preventDefault()
    if (env === 'prod') setConfirming(true)
    else save()
  }

  return (
    <form className="card" aria-label={env} onSubmit={submit}>
      <h3>{env}</h3>
      <p>
        Now: <StateBadge state={saved} />
      </p>

      <label>
        State
        <select value={status} onChange={(event) => edit(setStatus)(event.target.value)} disabled={busy}>
          {Object.entries(STATUS_LABELS).map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
      </label>

      <TenantEditor
        tenants={tenants}
        onChange={edit(setTenants)}
        text={tenantText}
        onTextChange={edit(setTenantText)}
        disabled={busy || status === 'ON'}
      />
      {status === 'ON' && <p className="hint">On for all tenants, so the list is not used.</p>}
      {status === 'OFF' && draft.length > 0 && (
        <p className="hint">The list is kept, but only used with “Specific tenants”.</p>
      )}
      {status === 'TARGETED' && draft.length === 0 && (
        <p className="message warning">No tenants listed: the flag will be off for everyone.</p>
      )}

      <button type="submit" className="primary" disabled={busy}>
        {busy ? 'Working…' : 'Save'}
      </button>

      {done && (
        <p className="message success" role="status">
          Saved
        </p>
      )}
      <ErrorBanner
        error={error}
        busy={busy}
        onReload={() => run(async () => apply((await getFlag(flagKey)).environments[env]))}
      />
      {confirming && (
        <ConfirmProdChange
          flagKey={flagKey}
          status={status}
          tenantCount={draft.length}
          onConfirm={save}
          onCancel={() => setConfirming(false)}
        />
      )}
    </form>
  )
}
