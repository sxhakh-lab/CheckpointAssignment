/** An environment's name with its colour. */
export default function EnvironmentName({ env }) {
  return (
    <span className="env-name">
      <span className={`env-dot ${env}`} aria-hidden="true" />
      {env}
    </span>
  )
}
