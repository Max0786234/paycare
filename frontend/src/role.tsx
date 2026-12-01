import { useQueryClient } from '@tanstack/react-query'
import { createContext, useContext, useState, type ReactNode } from 'react'
import { currentRole, storeRole } from './lib/api'

export const ROLES: { key: string; label: string; person: string }[] = [
  { key: 'ap_executive', label: 'AP Executive', person: 'Priya Nair' },
  { key: 'procurement', label: 'Procurement Manager', person: 'Rahul Mehta' },
  { key: 'finance_manager', label: 'Finance Manager', person: 'Anita Desai' },
  { key: 'admin', label: 'System Administrator', person: 'Vikram Rao' },
]

type RoleCtx = { role: string; setRole: (r: string) => void }
const Ctx = createContext<RoleCtx | null>(null)

export function RoleProvider({ children }: { children: ReactNode }) {
  const [role, setRoleState] = useState(currentRole())
  const qc = useQueryClient()
  const setRole = (r: string) => {
    storeRole(r)
    setRoleState(r)
    qc.invalidateQueries() // permissions and allowed actions depend on the role
  }
  return <Ctx.Provider value={{ role, setRole }}>{children}</Ctx.Provider>
}

export function useRole() {
  const v = useContext(Ctx)
  if (!v) throw new Error('useRole outside RoleProvider')
  return v
}
