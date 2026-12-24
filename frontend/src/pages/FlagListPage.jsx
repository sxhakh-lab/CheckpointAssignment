import { useEffect, useRef, useState } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { listFlags } from '../api.js'
import ErrorBanner from '../components/ErrorBanner.jsx'
import FlagTable from '../components/FlagTable.jsx'
import { canEditFlags } from '../permissions.js'
import { useUser } from '../user.js'

const SEARCH_DELAY_MS = 300

export default function FlagListPage() {
  // The list is eventually consistent, so it may briefly contain a flag that was just deleted.
  const deletedKey = useLocation().state?.deletedKey
  const user = useUser()
  const [input, setInput] = useState('')
  const [search, setSearch] = useState('')
  const [flags, setFlags] = useState(null)
  const [cursor, setCursor] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const latestRequest = useRef(0)

  useEffect(() => {
    const timer = setTimeout(() => setSearch(input.trim()), SEARCH_DELAY_MS)
    return () => clearTimeout(timer)
  }, [input])

  async function load(after) {
    const request = ++latestRequest.current
    setLoading(true)
    setError(null)
    try {
      const page = await listFlags({ search, cursor: after })
      if (request !== latestRequest.current) return // a newer request replaced this one
      setFlags((current) => (after ? [...current, ...page.items] : page.items))
      setCursor(page.next_cursor)
    } catch (failure) {
      if (request !== latestRequest.current) return
      setError(failure)
    }
    setLoading(false)
  }

  useEffect(() => {
    load(null)
    return () => {
      latestRequest.current++
    }
  }, [search])

  function updateState(key, env, state) {
    setFlags((current) =>
      current.map((flag) =>
        flag.key === key ? { ...flag, environments: { ...flag.environments, [env]: state } } : flag,
      ),
    )
  }

  const visible = flags?.filter((flag) => flag.key !== deletedKey)

  return (
    <>
      <div className="toolbar">
        <h2>Flags</h2>
        {canEditFlags(user) && (
          <Link className="button primary" to="/flags/new">
            + Create flag
          </Link>
        )}
      </div>
      <div className="search">
        <input
          type="search"
          aria-label="Search by key"
          placeholder="Search by key"
          maxLength="64"
          value={input}
          onChange={(event) => setInput(event.target.value)}
        />
      </div>
      <ErrorBanner error={error} />
      {visible?.length > 0 && <FlagTable flags={visible} onStateChange={updateState} />}
      {visible?.length === 0 && !loading && !error && (
        <p className="empty">{search ? 'No flags match your search.' : 'There are no flags yet.'}</p>
      )}
      {loading && <p role="status">Loading…</p>}
      {cursor && !loading && (
        <button type="button" onClick={() => load(cursor)}>
          Load more
        </button>
      )}
    </>
  )
}
