import { STATUS_LABELS } from '../environments.js'

export default function StateBadge({ state }) {
  return (
    <span className={`badge ${state.status.toLowerCase()}`}>
      {STATUS_LABELS[state.status]}
      {state.status === 'TARGETED' && ` (${state.tenant_count})`}
    </span>
  )
}
