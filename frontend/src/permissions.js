// Mirrors backend/app/permissions.py. The server enforces these rules; the UI only
// avoids offering actions that would be refused.

export const canEditFlags = (user) => user.roles.includes('developer')

export const canAddSettings = (user) => user.roles.includes('manager')

/** May the user leave `env` in this status? Changing the tenant list counts too. */
export function canSetState(user, env, status) {
  if (user.roles.includes('manager')) return true
  return user.roles.includes('developer') && (env !== 'prod' || status === 'OFF')
}
