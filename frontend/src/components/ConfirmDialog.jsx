import { useEffect, useId, useRef } from 'react'

/** A modal that is open for as long as it is rendered. */
export default function ConfirmDialog({
  title,
  confirmLabel,
  confirmDisabled = false,
  danger = false,
  onConfirm,
  onCancel,
  children,
}) {
  const dialog = useRef(null)
  const titleId = useId()

  useEffect(() => {
    const element = dialog.current
    element.showModal()
    return () => element.close()
  }, [])

  function cancel(event) {
    event.preventDefault() // the parent closes the dialog by not rendering it
    onCancel()
  }

  return (
    <dialog ref={dialog} aria-labelledby={titleId} onCancel={cancel}>
      <h2 id={titleId}>{title}</h2>
      {children}
      <div className="actions">
        <button type="button" onClick={onCancel}>
          Cancel
        </button>
        <button type="button" className={danger ? 'danger-solid' : 'primary'} onClick={onConfirm} disabled={confirmDisabled}>
          {confirmLabel}
        </button>
      </div>
    </dialog>
  )
}
