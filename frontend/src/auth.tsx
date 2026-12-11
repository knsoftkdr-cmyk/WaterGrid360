import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from 'react'
import { auth, session, users, type Me, type Permission, type Person } from './api'

type AuthState = {
  user: Me | null
  loading: boolean
  signIn: (username: string, password: string) => Promise<void>
  signOut: () => Promise<void>
  refresh: () => Promise<void>
  can: (p: Permission) => boolean
}

const Ctx = createContext<AuthState | null>(null)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<Me | null>(null)
  const [loading, setLoading] = useState(() => !!session.token())

  const refresh = useCallback(async () => {
    if (!session.token()) return setUser(null)
    try {
      setUser(await auth.me())
    } catch {
      setUser(null)
    }
  }, [])

  useEffect(() => {
    if (session.token()) refresh().finally(() => setLoading(false))
    const out = () => setUser(null)
    window.addEventListener('wg:signed-out', out)
    return () => window.removeEventListener('wg:signed-out', out)
  }, [refresh])

  const signIn = async (username: string, password: string) => {
    const r = await auth.login(username, password)
    session.set(r.token)
    setUser(r.user)
  }
  const signOut = async () => {
    try {
      await auth.logout()
    } catch {
      /* the session may already be gone */
    }
    session.clear()
    setUser(null)
  }
  const can = (p: Permission) => !!user?.permissions.includes(p)

  return <Ctx.Provider value={{ user, loading, signIn, signOut, refresh, can }}>{children}</Ctx.Provider>
}

export function useAuth(): AuthState {
  const v = useContext(Ctx)
  if (!v) throw new Error('useAuth outside AuthProvider')
  return v
}

/** Signed-in user; only call below the login gate. */
export function useMe(): Me {
  const { user } = useAuth()
  if (!user) throw new Error('not signed in')
  return user
}

let peopleCache: Promise<Person[]> | null = null

/** Active users, for assignee pickers and to show full names instead of usernames. */
export function usePeople() {
  const [people, setPeople] = useState<Person[]>([])
  useEffect(() => {
    peopleCache ??= users.directory().catch((e) => {
      peopleCache = null
      throw e
    })
    peopleCache.then(setPeople).catch(() => setPeople([]))
  }, [])
  const nameOf = (username?: string | null) =>
    username ? people.find((p) => p.username.toLowerCase() === username.toLowerCase())?.full_name ?? username : '—'
  return { people, nameOf }
}

export function forgetPeople() {
  peopleCache = null
}
