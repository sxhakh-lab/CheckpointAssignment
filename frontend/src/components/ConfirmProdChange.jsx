import { STATUS_LABELS } from '../environments.js'
import ConfirmDialog from './ConfirmDialog.jsx'

/** `regions` is undefined if the caller doesn't know them. */
export default function ConfirmProdChange({ flagKey, status, tenantCount, regions, onConfirm, onCancel }) {
  return (
    <ConfirmDialog title="Change prod?" confirmLabel="Change prod" onConfirm={onConfirm} onCancel={onCancel}>
      <p>
        <code>{flagKey}</code> will be set to <strong>{STATUS_LABELS[status]}</strong> in prod.
      </p>
      {status === 'TARGETED' && (
        <>
          <p>Tenants: {tenantCount}</p>
          <p>{regions ? `Regions: ${regions.join(', ') || 'none'}` : 'Any regions saved for this flag also apply.'}</p>
        </>
      )}
    </ConfirmDialog>
  )
}
