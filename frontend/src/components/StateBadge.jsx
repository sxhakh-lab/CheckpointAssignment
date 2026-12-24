import { STATUS_LABELS } from '../environments.js'

/** Who a targeted flag reaches, or '' if unknown: the list API doesn't include `regions`. */
function describeTargets({ tenant_count: count, regions }) {
  const targets = [...(regions ?? [])]
  if (count > 0) targets.unshift(`${count} ${count === 1 ? 'tenant' : 'tenants'}`)
  if (targets.length > 0) return ` (${targets.join(', ')})`
  return regions ? ' (nobody)' : ''
}

export default function StateBadge({ state }) {
  return (
    <span className={`badge ${state.status.toLowerCase()}`}>
      {STATUS_LABELS[state.status]}
      {state.status === 'TARGETED' && describeTargets(state)}
    </span>
  )
}
