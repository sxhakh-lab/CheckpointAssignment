import { useNavigate } from 'react-router-dom'
import { createFlag } from '../api.js'
import FlagForm from '../components/FlagForm.jsx'
import { canEditFlags } from '../permissions.js'
import { useUser } from '../user.js'

export default function NewFlagPage() {
  const navigate = useNavigate()
  const user = useUser()
  if (!canEditFlags(user)) return <p>Only a developer can create flags.</p>
  return (
    <>
      <h2>New flag</h2>
      <p className="page-intro">The flag starts off in every environment.</p>
      <FlagForm
        submitLabel="Create flag"
        onSubmit={async (values) => navigate(`/flags/${(await createFlag(values)).key}`)}
        onCancel={() => navigate('/')}
      />
    </>
  )
}
