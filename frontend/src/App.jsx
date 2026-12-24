import { useEffect, useState } from 'react'
import { Link, NavLink, Route, Routes } from 'react-router-dom'
import { getMe, getSettings, goToSignIn } from './api.js'
import ErrorBanner from './components/ErrorBanner.jsx'
import UserMenu from './components/UserMenu.jsx'
import FlagListPage from './pages/FlagListPage.jsx'
import FlagPage from './pages/FlagPage.jsx'
import NewFlagPage from './pages/NewFlagPage.jsx'
import SettingsPage from './pages/SettingsPage.jsx'
import { canAddSettings } from './permissions.js'
import { SettingsContext } from './settings.js'
import { UserContext } from './user.js'

export default function App() {
  const [user, setUser] = useState(null)
  const [settings, setSettings] = useState(null)
  const [error, setError] = useState(null)

  useEffect(() => {
    async function start() {
      const me = await getMe()
      // Without a role there is nothing to show, and the settings would be refused.
      if (me.roles.length > 0) setSettings(await getSettings())
      setUser(me)
    }
    start().catch((failure) => {
      if (failure.code === 'UNAUTHENTICATED') goToSignIn()
      else setError(failure)
    })
  }, [])

  if (!user) {
    return <main>{error ? <ErrorBanner error={error} /> : <p role="status">Loading…</p>}</main>
  }

  return (
    <UserContext value={user}>
      <SettingsContext value={{ ...settings, update: setSettings }}>
        <header className="top-bar">
          <h1>
            <Link to="/">Feature flags</Link>
          </h1>
          {canAddSettings(user) && (
            <nav aria-label="Main">
              <NavLink to="/">Flags</NavLink>
              <NavLink to="/settings">Environments and regions</NavLink>
            </nav>
          )}
          <UserMenu />
        </header>
        <main>
          {user.roles.length === 0 ? (
            <p>You have no role in this service. Ask an administrator for one.</p>
          ) : (
            <Routes>
              <Route path="/" element={<FlagListPage />} />
              <Route path="/flags/new" element={<NewFlagPage />} />
              <Route path="/flags/:key" element={<FlagPage />} />
              <Route path="/settings" element={<SettingsPage />} />
              <Route path="*" element={<p>This page does not exist.</p>} />
            </Routes>
          )}
        </main>
      </SettingsContext>
    </UserContext>
  )
}
