// Mirrors backend/app/permissions.py. The server enforces these rules; the UI only
// avoids offering actions that would be refused.

export const canEditFlags = (user) => user.roles.includes('developer')

/** May the user leave `env` in this status? Changing the tenant list counts too. */
export function canSetState(user, env, status) {
  if (env !== 'prod') return user.roles.includes('developer')
  if (user.roles.includes('manager')) return true
  return user.roles.includes('developer') && status === 'OFF'
}
