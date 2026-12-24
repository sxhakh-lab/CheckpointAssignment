import { useState } from 'react'
import { getHistory } from '../api.js'
import { STATUS_LABELS } from '../environments.js'
import ErrorBanner from './ErrorBanner.jsx'

const ACTIONS = {
  FLAG_CREATED: 'Created the flag',
  FLAG_UPDATED: 'Edited the details',
  FLAG_DELETED: 'Deleted the flag',
  STATE_CHANGED: 'Changed',
  ENVIRONMENT_DELETED: 'Deleted the environment',
}

const list = (items) => items?.join(', ') || 'none'

/** One line per thing that changed. */
function describe({ action, before, after, tenants_added: added, tenants_removed: removed }) {
  const lines = []
  if (action === 'STATE_CHANGED') {
    if (before.status !== after.status) {
      lines.push(`State: ${STATUS_LABELS[before.status]} → ${STATUS_LABELS[after.status]}`)
    }
    if (list(before.regions) !== list(after.regions)) {
      lines.push(`Regions: ${list(before.regions)} → ${list(after.regions)}`)
    }
    if (added.length) lines.push(`Tenants added: ${list(added)}`)
    if (removed.length) lines.push(`Tenants removed: ${list(removed)}`)
  } else if (action === 'ENVIRONMENT_DELETED') {
    lines.push(`State was: ${STATUS_LABELS[before.status]}`)
    if (before.regions.length) lines.push(`Regions were: ${list(before.regions)}`)
    if (removed.length) lines.push(`Tenants removed: ${list(removed)}`)
  } else if (action === 'FLAG_UPDATED') {
    for (const field of Object.keys(after)) {
      lines.push(`${field}: “${before[field]}” → “${after[field]}”`)
    }
  } else {
    const snapshot = after ?? before
    lines.push(`Name: ${snapshot.name}`)
    for (const [env, state] of Object.entries(snapshot.environments)) {
      const parts = [STATUS_LABELS[state.status]]
      const tenants = state.tenants_added ?? state.tenants_removed
      if (tenants) parts.push(`tenants ${list(tenants)}`)
      if (state.regions.length) parts.push(`regions ${list(state.regions)}`)
      lines.push(`${env}: ${parts.join(', ')}`)
    }
  }
  return lines
}

/** The audit log of one flag, loaded when it is opened. */
export default function FlagHistory({ flagKey }) {
  const [open, setOpen] = useState(false)
  const [entries, setEntries] = useState([])
  const [cursor, setCursor] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)

  async function load(after) {
    setBusy(true)
    setError(null)
    try {
      const page = await getHistory(flagKey, after)
      setEntries((current) => (after ? [...current, ...page.items] : page.items))
      setCursor(page.next_cursor)
    } catch (failure) {
      setError(failure)
    }
    setBusy(false)
  }

  function toggle() {
    setOpen(!open)
    if (!open) load(null) // read again each time, to include changes made since
  }

  return (
    <section className="history" aria-label="History">
      <button type="button" aria-expanded={open} onClick={toggle} disabled={busy}>
        {open ? 'Hide history' : 'Show history'}
      </button>
      {open && (
        <>
          <ErrorBanner error={error} />
          {busy && <p role="status">Loading…</p>}
          {!busy && !error && entries.length === 0 && <p>No changes have been recorded.</p>}
          {entries.length > 0 && (
            <ol>
              {entries.map((entry) => (
                <li key={entry.id}>
                  <p className="history-title">
                    <span>
                      <strong>{entry.actor}</strong> · {ACTIONS[entry.action] ?? entry.action}
                      {entry.env && ` ${entry.env}`}
                    </span>
                    <time className="hint" dateTime={entry.timestamp}>
                      {new Date(entry.timestamp).toLocaleString()}
                    </time>
                  </p>
                  <ul>
                    {describe(entry).map((line) => (
                      <li key={line}>{line}</li>
                    ))}
                  </ul>
                </li>
              ))}
            </ol>
          )}
          {cursor && !busy && (
            <button type="button" onClick={() => load(cursor)}>
              Load older
            </button>
          )}
        </>
      )}
    </section>
  )
}
