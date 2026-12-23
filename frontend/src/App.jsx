import { Link, Route, Routes } from 'react-router-dom'
import FlagListPage from './pages/FlagListPage.jsx'
import FlagPage from './pages/FlagPage.jsx'
import NewFlagPage from './pages/NewFlagPage.jsx'

export default function App() {
  return (
    <main>
      <h1>
        <Link to="/">Feature flags</Link>
      </h1>
      <Routes>
        <Route path="/" element={<FlagListPage />} />
        <Route path="/flags/new" element={<NewFlagPage />} />
        <Route path="/flags/:key" element={<FlagPage />} />
        <Route path="*" element={<p>This page does not exist.</p>} />
      </Routes>
    </main>
  )
}
