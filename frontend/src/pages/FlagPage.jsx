import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { deleteFlag, editFlag, getFlag } from '../api.js'
import ConfirmDialog from '../components/ConfirmDialog.jsx'
import EnvironmentCard from '../components/EnvironmentCard.jsx'
import ErrorBanner from '../components/ErrorBanner.jsx'
import FlagForm from '../components/FlagForm.jsx'
import FlagHistory from '../components/FlagHistory.jsx'
import { canEditFlags } from '../permissions.js'
import { useSettings } from '../settings.js'
import { useUser } from '../user.js'

export default function FlagPage() {
  const { key } = useParams()
  return (
    <>
      <Link className="back" to="/">
        ← All flags
      </Link>
      <FlagDetails key={key} flagKey={key} />
    </>
  )
}

function FlagDetails({ flagKey }) {
  const user = useUser()
  const { environments } = useSettings()
  const [flag, setFlag] = useState(null)
  const [error, setError] = useState(null)
  const [editing, setEditing] = useState(false)
  const [deleting, setDeleting] = useState(false)

  useEffect(() => {
    let ignore = false
    getFlag(flagKey).then(
      (result) => ignore || setFlag(result),
      (failure) => ignore || setError(failure),
    )
    return () => {
      ignore = true
    }
  }, [flagKey])

  if (error) {
    return (
      <>
        <ErrorBanner error={error} />
        {/* The history of a deleted flag is kept. */}
        {error.code === 'FLAG_NOT_FOUND' && <FlagHistory flagKey={flagKey} />}
      </>
    )
  }
  if (!flag) return <p role="status">Loading…</p>

  return (
    <>
      {editing ? (
        <FlagForm
          key={flag.version} // a reload starts again from the current values
          flag={flag}
          submitLabel="Save details"
          onSubmit={async (values) => {
            setFlag(await editFlag(flagKey, { ...values, version: flag.version }))
            setEditing(false)
          }}
          onReload={async () => setFlag(await getFlag(flagKey))}
          onCancel={() => setEditing(false)}
        />
      ) : (
        <header className="flag-header">
          <div>
            <h2>{flag.name}</h2>
            <div className="flag-meta">
              <code className="flag-key">{flag.key}</code>
              {flag.owner && <span>Owner: {flag.owner}</span>}
            </div>
            {flag.description && <p>{flag.description}</p>}
          </div>
          {canEditFlags(user) && (
            <div className="actions">
              <button type="button" onClick={() => setEditing(true)}>
                Edit
              </button>
              <button type="button" className="danger" onClick={() => setDeleting(true)}>
                Delete
              </button>
            </div>
          )}
        </header>
      )}
      <div className="cards">
        {environments.filter((env) => flag.environments[env]).map((env) => (
          <EnvironmentCard key={env} flagKey={flagKey} env={env} initial={flag.environments[env]} />
        ))}
      </div>
      <FlagHistory flagKey={flagKey} />
      {deleting && <DeleteDialog flagKey={flagKey} onCancel={() => setDeleting(false)} />}
    </>
  )
}

function DeleteDialog({ flagKey, onCancel }) {
  const navigate = useNavigate()
  const [typed, setTyped] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)

  async function remove() {
    setBusy(true)
    try {
      await deleteFlag(flagKey)
      navigate('/', { state: { deletedKey: flagKey } })
    } catch (failure) {
      setError(failure)
      setBusy(false)
    }
  }

  return (
    <ConfirmDialog
      title="Delete this flag?"
      confirmLabel="Delete"
      danger
      confirmDisabled={busy || typed !== flagKey}
      onConfirm={remove}
      onCancel={onCancel}
    >
      <p>This removes the flag from every environment and can’t be undone.</p>
      <label>
        <span>
          Type <code>{flagKey}</code> to confirm
        </span>
        <input value={typed} onChange={(event) => setTyped(event.target.value)} autoComplete="off" />
      </label>
      <ErrorBanner error={error} />
    </ConfirmDialog>
  )
}
