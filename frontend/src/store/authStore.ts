import type { Session, User } from '@supabase/supabase-js'
import { create } from 'zustand'

import { supabase } from '../lib/supabase'

interface AuthState {
  session: Session | null
  user: User | null
  /** false until the persisted session has been read once */
  initialized: boolean
  /** Starts listening to Supabase auth events. Returns the cleanup function. */
  initialize: () => () => void
  signInWithPassword: (email: string, password: string) => Promise<void>
  signUp: (email: string, password: string) => Promise<{ needsEmailConfirmation: boolean }>
  signInWithGoogle: () => Promise<void>
  signOut: () => Promise<void>
}

export const useAuthStore = create<AuthState>()((set) => ({
  session: null,
  user: null,
  initialized: false,

  initialize: () => {
    let active = true

    supabase.auth
      .getSession()
      .then(({ data }) => {
        if (active) set({ session: data.session, user: data.session?.user ?? null, initialized: true })
      })
      .catch(() => {
        if (active) set({ session: null, user: null, initialized: true })
      })

    // Keep this callback synchronous: calling other supabase-js methods inside it can deadlock.
    const { data } = supabase.auth.onAuthStateChange((_event, session) => {
      set({ session, user: session?.user ?? null, initialized: true })
    })

    return () => {
      active = false
      data.subscription.unsubscribe()
    }
  },

  signInWithPassword: async (email, password) => {
    const { error } = await supabase.auth.signInWithPassword({ email, password })
    if (error) throw error
  },

  signUp: async (email, password) => {
    const { data, error } = await supabase.auth.signUp({
      email,
      password,
      options: { emailRedirectTo: window.location.origin },
    })
    if (error) throw error
    // With email confirmation enabled Supabase returns a user but no session.
    return { needsEmailConfirmation: data.session === null }
  },

  signInWithGoogle: async () => {
    const { error } = await supabase.auth.signInWithOAuth({
      provider: 'google',
      options: { redirectTo: window.location.origin },
    })
    if (error) throw error
  },

  signOut: async () => {
    const { error } = await supabase.auth.signOut()
    if (error) throw error
  },
}))
