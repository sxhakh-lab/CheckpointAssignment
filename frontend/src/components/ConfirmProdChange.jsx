import { STATUS_LABELS } from '../environments.js'
import ConfirmDialog from './ConfirmDialog.jsx'

export default function ConfirmProdChange({ flagKey, status, tenantCount, onConfirm, onCancel }) {
  return (
    <ConfirmDialog title="Change prod?" confirmLabel="Change prod" onConfirm={onConfirm} onCancel={onCancel}>
      <p>
        <code>{flagKey}</code> will be set to <strong>{STATUS_LABELS[status]}</strong>
        {status === 'TARGETED' && ` (${tenantCount})`} in prod.
      </p>
    </ConfirmDialog>
  )
}
