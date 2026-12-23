import { Link } from 'react-router-dom'
import { ENVIRONMENTS } from '../environments.js'
import QuickStateMenu from './QuickStateMenu.jsx'

export default function FlagTable({ flags, onStateChange }) {
  return (
    <table>
      <thead>
        <tr>
          <th scope="col">Flag</th>
          <th scope="col">Owner</th>
          {ENVIRONMENTS.map((env) => (
            <th key={env} scope="col">
              {env}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {flags.map((flag) => (
          <tr key={flag.key}>
            <th scope="row">
              <Link to={`/flags/${flag.key}`}>{flag.name}</Link>
              <code>{flag.key}</code>
            </th>
            <td>{flag.owner}</td>
            {ENVIRONMENTS.map((env) => (
              <td key={env}>
                <QuickStateMenu
                  flagKey={flag.key}
                  env={env}
                  state={flag.environments[env]}
                  onChange={(state) => onStateChange(flag.key, env, state)}
                />
              </td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  )
}
