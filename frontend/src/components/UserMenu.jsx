import { useState } from 'react'
import { signOut } from '../api.js'
import { useUser } from '../user.js'
import ErrorBanner from './ErrorBanner.jsx'

const ROLE_LABELS = { manager: 'Manager', developer: 'Developer', product_user: 'Product user' }

export default function UserMenu() {
  const user = useUser()
  const [error, setError] = useState(null)
  return (
    <div className="user-menu">
      <span className="user-name">
        {user.name}
        <span className="hint">{user.roles.map((role) => ROLE_LABELS[role]).join(', ') || 'No role'}</span>
      </span>
      <button type="button" onClick={() => signOut().catch(setError)}>
        Sign out
      </button>
      <ErrorBanner error={error} />
    </div>
  )
}
