import { useEffect, useState } from 'react'
import { Link, Route, Routes } from 'react-router-dom'
import { getMe, goToSignIn } from './api.js'
import ErrorBanner from './components/ErrorBanner.jsx'
import UserMenu from './components/UserMenu.jsx'
import FlagListPage from './pages/FlagListPage.jsx'
import FlagPage from './pages/FlagPage.jsx'
import NewFlagPage from './pages/NewFlagPage.jsx'
import { UserContext } from './user.js'

export default function App() {
  const [user, setUser] = useState(null)
  const [error, setError] = useState(null)

  useEffect(() => {
    getMe().then(setUser, (failure) => {
      if (failure.code === 'UNAUTHENTICATED') goToSignIn()
      else setError(failure)
    })
  }, [])

  if (!user) {
    return <main>{error ? <ErrorBanner error={error} /> : <p role="status">Loading…</p>}</main>
  }

  return (
    <UserContext value={user}>
      <main>
        <div className="top-bar">
          <h1>
            <Link to="/">Feature flags</Link>
          </h1>
          <UserMenu />
        </div>
        {user.roles.length === 0 ? (
          <p>You have no role in this service. Ask an administrator for one.</p>
        ) : (
          <Routes>
            <Route path="/" element={<FlagListPage />} />
            <Route path="/flags/new" element={<NewFlagPage />} />
            <Route path="/flags/:key" element={<FlagPage />} />
            <Route path="*" element={<p>This page does not exist.</p>} />
          </Routes>
        )}
      </main>
    </UserContext>
  )
}
