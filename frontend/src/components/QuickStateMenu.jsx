import { useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { changeState, getFlag } from '../api.js'
import { STATUS_LABELS } from '../environments.js'
import { canSetState } from '../permissions.js'
import { useUser } from '../user.js'
import ConfirmProdChange from './ConfirmProdChange.jsx'
import ErrorBanner from './ErrorBanner.jsx'
import StateBadge from './StateBadge.jsx'

/** A state badge that opens a menu for changing the state in place. */
export default function QuickStateMenu({ flagKey, env, state, onChange }) {
  const navigate = useNavigate()
  const user = useUser()
  const trigger = useRef(null)
  const [open, setOpen] = useState(false)
  const [confirming, setConfirming] = useState(null) // the status waiting for confirmation
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)

  async function run(action) {
    setBusy(true)
    setError(null)
    try {
      onChange(await action())
    } catch (failure) {
      setError(failure)
    } finally {
      setBusy(false)
    }
  }

  function apply(status) {
    setConfirming(null)
    run(() => changeState(flagKey, env, { status, version: state.version }))
  }

  function choose(status) {
    setOpen(false)
    if (status === state.status) return
    if (status === 'TARGETED' && state.tenant_count === 0 && !state.regions?.length) {
      navigate(`/flags/${flagKey}`) // nothing known to reuse, so check or enter the targets there
    } else if (env === 'prod') {
      setConfirming(status)
    } else {
      apply(status)
    }
  }

  function closeOnEscape(event) {
    if (open && event.key === 'Escape') {
      setOpen(false)
      trigger.current.focus()
    }
  }

  function closeOnLeave(event) {
    if (!event.currentTarget.contains(event.relatedTarget)) setOpen(false)
  }

  const choices = Object.entries(STATUS_LABELS).filter(
    ([status]) => status === state.status || canSetState(user, env, status),
  )
  if (choices.length === 1 && !error) return <StateBadge state={state} /> // nothing to change to

  return (
    <div className="quick-state" onKeyDown={closeOnEscape} onBlur={closeOnLeave}>
      <button
        ref={trigger}
        type="button"
        className="badge-button"
        aria-label={`${flagKey} in ${env}: ${STATUS_LABELS[state.status]}. Change`}
        aria-expanded={open}
        disabled={busy}
        onClick={() => setOpen(!open)}
      >
        <StateBadge state={state} />
      </button>
      {open && (
        <div className="menu">
          {choices.map(([status, label]) => (
            <button key={status} type="button" aria-pressed={status === state.status} onClick={() => choose(status)}>
              {label}
            </button>
          ))}
        </div>
      )}
      <ErrorBanner
        error={error}
        busy={busy}
        onReload={() => run(async () => (await getFlag(flagKey)).environments[env])}
      />
      {confirming && (
        <ConfirmProdChange
          flagKey={flagKey}
          status={confirming}
          tenantCount={state.tenant_count}
          regions={state.regions}
          onConfirm={() => apply(confirming)}
          onCancel={() => setConfirming(null)}
        />
      )}
    </div>
  )
}
