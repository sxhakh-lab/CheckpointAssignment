/** Accepts IDs separated by spaces, commas or new lines, so lists can be pasted. */
export const mergeTenants = (tenants, text) => [
  ...new Set([...tenants, ...text.split(/[\s,]+/).filter(Boolean)]),
]

/** Edits a draft list. Nothing is stored until the environment is saved. */
export default function TenantEditor({ tenants, onChange, text, onTextChange, disabled }) {
  function add() {
    onChange(mergeTenants(tenants, text))
    onTextChange('')
  }

  function addOnEnter(event) {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault()
      add()
    }
  }

  return (
    <fieldset disabled={disabled}>
      <legend>Tenants ({tenants.length})</legend>
      {tenants.length > 0 && (
        <ul className="tenants">
          {tenants.map((tenant) => (
            <li key={tenant}>
              {tenant}
              <button
                type="button"
                aria-label={`Remove ${tenant}`}
                onClick={() => onChange(tenants.filter((other) => other !== tenant))}
              >
                ×
              </button>
            </li>
          ))}
        </ul>
      )}
      <div className="add-tenants">
        <textarea
          rows="1"
          aria-label="Add tenant IDs"
          placeholder="Add tenant IDs"
          spellCheck="false"
          value={text}
          onChange={(event) => onTextChange(event.target.value)}
          onKeyDown={addOnEnter}
        />
        <button type="button" onClick={add} disabled={!text.trim()}>
          Add
        </button>
      </div>
    </fieldset>
  )
}
