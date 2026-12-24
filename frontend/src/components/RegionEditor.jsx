import { useSettings } from '../settings.js'

/** Edits a draft selection. Nothing is stored until the environment is saved. */
export default function RegionEditor({ regions, onChange, disabled }) {
  // Includes selected ones added since the page was loaded, so that saving doesn't drop them.
  const all = [...new Set([...useSettings().regions, ...regions])].sort()

  function toggle(region) {
    onChange(all.filter((other) => regions.includes(other) !== (other === region)))
  }

  return (
    <fieldset disabled={disabled}>
      <legend>Regions</legend>
      <div className="regions">
        {all.map((region) => (
          <label key={region}>
            <input type="checkbox" checked={regions.includes(region)} onChange={() => toggle(region)} />
            {region}
          </label>
        ))}
      </div>
    </fieldset>
  )
}
