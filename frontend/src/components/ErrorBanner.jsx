/** Shows an ApiError. On a version conflict it offers a reload, if one is possible. */
export default function ErrorBanner({ error, onReload, busy = false }) {
  if (!error) return null
  return (
    <div className="message error" role="alert">
      <p>{error.message}</p>
      {error.code === 'VALIDATION_ERROR' &&
        Object.entries(error.details).map(([field, problem]) => (
          <p key={field}>
            {field}: {problem}
          </p>
        ))}
      {error.code === 'VERSION_CONFLICT' && onReload && (
        <>
          <p>Your change was not saved. Reloading replaces it with the current state.</p>
          <button type="button" onClick={onReload} disabled={busy}>
            Reload
          </button>
        </>
      )}
    </div>
  )
}
