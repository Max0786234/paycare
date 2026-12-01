export type Health = {
  status: 'ok' | 'degraded'
  database: boolean
  schema_revision: string | null
  error: string | null
}

export type Meta = {
  stages: { key: string; label: string }[]
  roles: string[]
  checks: { code: string; stage: string; description: string; default: string; floor: string }[]
  gst_registration_note: string
}

export type ActivePolicy = {
  version: number | null
  source: string
  config: Record<string, unknown>
}

async function get<T>(path: string): Promise<T> {
  const res = await fetch(path, { headers: { 'X-Demo-Role': currentRole() } })
  if (!res.ok) throw new Error(`${res.status} ${res.statusText} — ${path}`)
  return res.json() as Promise<T>
}

export const api = {
  health: () => get<Health>('/api/health'),
  meta: () => get<Meta>('/api/meta'),
  activePolicy: () => get<ActivePolicy>('/api/policy/active'),
}

const ROLE_KEY = 'paycare.role'
export function currentRole(): string {
  try {
    return localStorage.getItem(ROLE_KEY) ?? 'ap_executive'
  } catch {
    return 'ap_executive'
  }
}
export function storeRole(role: string) {
  try {
    localStorage.setItem(ROLE_KEY, role)
  } catch {
    /* storage unavailable: role lives in memory only */
  }
}
