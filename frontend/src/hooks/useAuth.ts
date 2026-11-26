import { useEffect } from 'react'
import { useShallow } from 'zustand/react/shallow'

import { useAuthStore } from '../store/authStore'

/** Call once near the app root: restores the session and subscribes to auth changes. */
export function useAuthInit(): void {
  const initialize = useAuthStore((s) => s.initialize)
  useEffect(() => initialize(), [initialize])
}

export function useAuth() {
  return useAuthStore(
    useShallow((s) => ({
      user: s.user,
      session: s.session,
      initialized: s.initialized,
      signInWithPassword: s.signInWithPassword,
      signUp: s.signUp,
      signInWithGoogle: s.signInWithGoogle,
      signOut: s.signOut,
    })),
  )
}
