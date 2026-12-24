import { createContext, useContext } from 'react'

/** The environments and regions that exist, and `update` for after adding one. */
export const SettingsContext = createContext(null)

export const useSettings = () => useContext(SettingsContext)
