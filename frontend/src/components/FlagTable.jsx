import { Link } from 'react-router-dom'
import { useSettings } from '../settings.js'
import EnvironmentName from './EnvironmentName.jsx'
import QuickStateMenu from './QuickStateMenu.jsx'

export default function FlagTable({ flags, onStateChange }) {
  const { environments } = useSettings()
  return (
    <div className="table-scroll">
      {/* Wide enough to stay readable with many environments. */}
      <table className="flag-table" style={{ minWidth: `${16 + environments.length * 8}rem` }}>
        <thead>
          <tr>
            <th scope="col">Flag</th>
            {environments.map((env) => (
              <th key={env} scope="col">
                <EnvironmentName env={env} />
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {flags.map((flag) => (
            <tr key={flag.key}>
              <th scope="row">
                <Link to={`/flags/${flag.key}`}>{flag.name}</Link>
                <div className="flag-meta">
                  <code className="flag-key">{flag.key}</code>
                  {flag.owner && <span>{flag.owner}</span>}
                </div>
              </th>
              {environments.map((env) => (
                <td key={env}>
                  {flag.environments[env] && (
                    <>
                      <EnvironmentName env={env} /> {/* only shown on small screens, which have no headings */}
                      <QuickStateMenu
                        flagKey={flag.key}
                        env={env}
                        state={flag.environments[env]}
                        onChange={(state) => onStateChange(flag.key, env, state)}
                      />
                    </>
                  )}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
