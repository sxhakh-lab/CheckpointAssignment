import { useState } from 'react'
import { changeState, getFlag } from '../api.js'
import { STATUS_LABELS } from '../environments.js'
import { canSetState } from '../permissions.js'
import { useUser } from '../user.js'
import ConfirmProdChange from './ConfirmProdChange.jsx'
import EnvironmentName from './EnvironmentName.jsx'
import ErrorBanner from './ErrorBanner.jsx'
import RegionEditor from './RegionEditor.jsx'
import StateBadge from './StateBadge.jsx'
import TenantEditor, { mergeTenants } from './TenantEditor.jsx'

export default function EnvironmentCard({ flagKey, env, initial }) {
  const user = useUser()
  const [saved, setSaved] = useState(initial)
  const [status, setStatus] = useState(initial.status)
  const [tenants, setTenants] = useState(initial.tenants)
  const [tenantText, setTenantText] = useState('') // typed but not added yet
  const [regions, setRegions] = useState(initial.regions)
  const [confirming, setConfirming] = useState(false)
  const [busy, setBusy] = useState(false)
  const [done, setDone] = useState(false)
  const [error, setError] = useState(null)

  const draft = mergeTenants(tenants, tenantText)
  const canChange = canSetState(user, env, 'OFF') // OFF is the least restricted state
  const canSave = canSetState(user, env, status)
  const listsDisabled = busy || status === 'ON' || !canSave
  const hasTargets = draft.length > 0 || regions.length > 0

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
    setRegions(state.regions)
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
      apply(await changeState(flagKey, env, { status, tenants: draft, regions, version: saved.version }))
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
      <div className="card-header">
        <h3>
          <EnvironmentName env={env} />
        </h3>
        <span>
          <span className="visually-hidden">Now: </span>
          <StateBadge state={saved} />
        </span>
      </div>

      <label>
        State
        <select value={status} onChange={(event) => edit(setStatus)(event.target.value)} disabled={busy || !canChange}>
          {Object.entries(STATUS_LABELS).map(([value, label]) => (
            <option key={value} value={value} disabled={!canSetState(user, env, value)}>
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
        disabled={listsDisabled}
      />
      <RegionEditor regions={regions} onChange={edit(setRegions)} disabled={listsDisabled} />
      {status === 'ON' && <p className="hint">On for all tenants and regions, so the lists are not used.</p>}
      {status === 'OFF' && hasTargets && (
        <p className="hint">The lists are kept, but only used with “Targeted”.</p>
      )}
      {status === 'TARGETED' && !hasTargets && (
        <p className="message warning">No tenants or regions selected: the flag will be off for everyone.</p>
      )}

      {canChange && !canSetState(user, env, 'ON') && (
        <p className="hint">Only a manager can turn this on in {env}, or change it while it is on.</p>
      )}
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
      {(canChange || saved.updated_by) && (
        <div className="card-footer">
          {saved.updated_by && <p className="hint">Last changed by {saved.updated_by}</p>}
          {canChange && (
            <button type="submit" className="primary" disabled={busy || !canSave}>
              {busy ? 'Working…' : 'Save'}
            </button>
          )}
        </div>
      )}
      {confirming && (
        <ConfirmProdChange
          flagKey={flagKey}
          status={status}
          tenantCount={draft.length}
          regions={regions}
          onConfirm={save}
          onCancel={() => setConfirming(false)}
        />
      )}
    </form>
  )
}
