import { useState } from 'react'
import { addSetting, deleteSetting } from '../api.js'
import ConfirmDialog from '../components/ConfirmDialog.jsx'
import EnvironmentName from '../components/EnvironmentName.jsx'
import ErrorBanner from '../components/ErrorBanner.jsx'
import { canAddSettings } from '../permissions.js'
import { useSettings } from '../settings.js'
import { useUser } from '../user.js'

export default function SettingsPage() {
  const user = useUser()
  const { environments, regions } = useSettings()
  const [deleting, setDeleting] = useState(null)
  if (!canAddSettings(user)) return <p>Only a manager can manage environments and regions.</p>
  return (
    <>
      <h2>Environments and regions</h2>
      <p className="page-intro">Names can’t be changed once added.</p>
      <div className="cards">
        <AddSection
          kind="environments"
          title="Environments"
          label="New environment"
          hint="Flags start off there. Developers and managers can change them, as in dev and staging."
          items={environments.map((env) => (
            <li key={env}>
              <EnvironmentName env={env} />
              <DeleteButton name={env} onClick={() => setDeleting({ kind: 'environments', name: env })} />
            </li>
          ))}
        />
        <AddSection
          kind="regions"
          title="Regions"
          label="New region"
          hint="Flags can then be targeted at it."
          items={regions.map((region) => (
            <li key={region}>
              {region}
              <DeleteButton name={region} onClick={() => setDeleting({ kind: 'regions', name: region })} />
            </li>
          ))}
        />
      </div>
      {deleting && <DeleteDialog {...deleting} onClose={() => setDeleting(null)} />}
    </>
  )
}

function DeleteButton({ name, onClick }) {
  return (
    <button type="button" className="danger" aria-label={`Delete ${name}`} onClick={onClick}>
      Delete
    </button>
  )
}

function DeleteDialog({ kind, name, onClose }) {
  const isRegion = kind === 'regions'
  const { update } = useSettings()
  const [typed, setTyped] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)

  async function remove() {
    setBusy(true)
    try {
      update(await deleteSetting(kind, name))
      onClose()
    } catch (failure) {
      setError(failure)
      setBusy(false)
    }
  }

  return (
    <ConfirmDialog
      title={isRegion ? 'Delete this region?' : 'Delete this environment?'}
      confirmLabel="Delete"
      danger
      confirmDisabled={busy || typed !== name}
      onConfirm={remove}
      onCancel={onClose}
    >
      {isRegion ? (
        <p>
          <strong>{name}</strong> is removed from every flag, in every environment including prod. Flags targeted at it
          turn off there, and applications that send it will get errors. This can’t be undone.
        </p>
      ) : (
        <p>
          Every flag loses its state in <strong>{name}</strong>, and API keys for it are revoked. Applications using it
          will get errors. This can’t be undone.
        </p>
      )}
      {!isRegion && name === 'prod' && (
        <p className="message warning">
          prod is the only protected environment. Without it, nothing needs a manager’s approval.
        </p>
      )}
      <label>
        <span>
          Type <code>{name}</code> to confirm
        </span>
        <input value={typed} onChange={(event) => setTyped(event.target.value)} autoComplete="off" />
      </label>
      <ErrorBanner error={error} />
    </ConfirmDialog>
  )
}

function AddSection({ kind, title, label, hint, items }) {
  const { update } = useSettings()
  const [name, setName] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)

  async function submit(event) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    try {
      update(await addSetting(kind, name))
      setName('')
    } catch (failure) {
      setError(failure) // the input is kept
    }
    setBusy(false)
  }

  return (
    <form className="card" aria-label={title} onSubmit={submit}>
      <h3>{title}</h3>
      <ul className="setting-list">{items}</ul>
      <div className="add-setting">
        <label>
          {label}
          <input
            value={name}
            onChange={(event) => setName(event.target.value)}
            required
            maxLength="20"
            pattern="[a-z0-9]+(-[a-z0-9]+)*"
            title="Lowercase letters and digits, separated by single hyphens"
          />
        </label>
        <button type="submit" className="primary" disabled={busy}>
          {busy ? 'Working…' : 'Add'}
        </button>
      </div>
      <p className="hint">{hint}</p>
      <ErrorBanner error={error} />
    </form>
  )
}
