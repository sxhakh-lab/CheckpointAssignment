import { useState } from 'react'
import ErrorBanner from './ErrorBanner.jsx'

/** Creates a flag, or edits `flag` if given. `onSubmit` receives the field values. */
export default function FlagForm({ flag, submitLabel, onSubmit, onCancel, onReload }) {
  const [values, setValues] = useState({
    ...(flag ? {} : { key: '' }),
    name: flag?.name ?? '',
    description: flag?.description ?? '',
    owner: flag?.owner ?? '',
  })
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)

  const field = (name) => ({
    value: values[name],
    onChange: (event) => setValues({ ...values, [name]: event.target.value }),
  })

  async function run(action) {
    setBusy(true)
    try {
      await action()
    } catch (failure) {
      setError(failure)
      setBusy(false)
    }
  }

  function submit(event) {
    event.preventDefault()
    run(() => onSubmit(values))
  }

  return (
    <form className="card flag-form" aria-label={submitLabel} onSubmit={submit}>
      {!flag && (
        <label>
          Key
          <input
            {...field('key')}
            required
            maxLength="64"
            pattern="[a-z0-9]+(-[a-z0-9]+)*"
            title="Lowercase letters and digits, separated by single hyphens"
            placeholder="new-checkout"
          />
          <span className="hint">Used in code. It can’t be changed later.</span>
        </label>
      )}
      <label>
        Name
        <input {...field('name')} required maxLength="100" />
      </label>
      <label>
        Description
        <textarea {...field('description')} rows="3" maxLength="500" />
      </label>
      <label>
        Owner
        <input {...field('owner')} maxLength="100" />
      </label>
      <ErrorBanner error={error} busy={busy} onReload={onReload && (() => run(onReload))} />
      <div className="actions">
        <button type="button" onClick={onCancel} disabled={busy}>
          Cancel
        </button>
        <button type="submit" className="primary" disabled={busy}>
          {submitLabel}
        </button>
      </div>
    </form>
  )
}
