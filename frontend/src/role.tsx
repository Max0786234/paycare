import { createContext, useContext, useState, type ReactNode } from 'react'
import { currentRole, storeRole } from './api'

export const ROLES: { key: string; label: string }[] = [
  { key: 'ap_executive', label: 'AP Executive' },
  { key: 'procurement', label: 'Procurement Manager' },
  { key: 'finance_manager', label: 'Finance Manager' },
  { key: 'admin', label: 'System Administrator' },
]

type RoleCtx = { role: string; setRole: (r: string) => void }
const Ctx = createContext<RoleCtx | null>(null)

export function RoleProvider({ children }: { children: ReactNode }) {
  const [role, setRoleState] = useState(currentRole())
  const setRole = (r: string) => {
    storeRole(r)
    setRoleState(r)
  }
  return <Ctx.Provider value={{ role, setRole }}>{children}</Ctx.Provider>
}

export function useRole() {
  const v = useContext(Ctx)
  if (!v) throw new Error('useRole outside RoleProvider')
  return v
}
