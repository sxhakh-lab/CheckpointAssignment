import { REGIONS } from '../environments.js'

/** Edits a draft selection. Nothing is stored until the environment is saved. */
export default function RegionEditor({ regions, onChange, disabled }) {
  function toggle(region) {
    onChange(REGIONS.filter((other) => regions.includes(other) !== (other === region)))
  }

  return (
    <fieldset disabled={disabled}>
      <legend>Regions</legend>
      <div className="regions">
        {REGIONS.map((region) => (
          <label key={region}>
            <input type="checkbox" checked={regions.includes(region)} onChange={() => toggle(region)} />
            {region}
          </label>
        ))}
      </div>
    </fieldset>
  )
}
