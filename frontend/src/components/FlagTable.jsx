import { Link } from 'react-router-dom'
import { ENVIRONMENTS } from '../environments.js'
import EnvironmentName from './EnvironmentName.jsx'
import QuickStateMenu from './QuickStateMenu.jsx'

export default function FlagTable({ flags, onStateChange }) {
  return (
    <table className="flag-table">
      <thead>
        <tr>
          <th scope="col">
            <span className="visually-hidden">Flag</span>
          </th>
          {ENVIRONMENTS.map((env) => (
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
                {flag.owner && (
                  <span className="owner">
                    <span className="avatar" aria-hidden="true">
                      {flag.owner.slice(0, 2).toUpperCase()}
                    </span>
                    {flag.owner}
                  </span>
                )}
                <code>{flag.key}</code>
              </div>
            </th>
            {ENVIRONMENTS.map((env) => (
              <td key={env}>
                <QuickStateMenu
                  flagKey={flag.key}
                  env={env}
                  state={flag.environments[env]}
                  onChange={(state) => onStateChange(flag.key, env, state)}
                />
                <div className={`state-bar ${flag.environments[env].status.toLowerCase()}`} aria-hidden="true" />
              </td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  )
}
