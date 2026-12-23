import { useNavigate } from 'react-router-dom'
import { createFlag } from '../api.js'
import FlagForm from '../components/FlagForm.jsx'

export default function NewFlagPage() {
  const navigate = useNavigate()
  return (
    <>
      <h2>New flag</h2>
      <p>The flag starts off in every environment.</p>
      <FlagForm
        submitLabel="Create flag"
        onSubmit={async (values) => navigate(`/flags/${(await createFlag(values)).key}`)}
        onCancel={() => navigate('/')}
      />
    </>
  )
}
