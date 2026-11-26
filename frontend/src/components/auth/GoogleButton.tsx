import { useState } from 'react'

import { googleAuthEnabled } from '../../lib/supabase'
import { useAuth } from '../../hooks/useAuth'

interface Props {
  onError: (message: string) => void
}

/** Renders nothing unless VITE_ENABLE_GOOGLE_AUTH=true. */
export default function GoogleButton({ onError }: Props) {
  const { signInWithGoogle } = useAuth()
  const [busy, setBusy] = useState(false)

  if (!googleAuthEnabled) return null

  const handleClick = async () => {
    setBusy(true)
    try {
      await signInWithGoogle()
    } catch (err) {
      onError(err instanceof Error ? err.message : 'Google sign-in failed')
      setBusy(false)
    }
  }

  return (
    <>
      <button type="button" className="btn-secondary w-full" onClick={handleClick} disabled={busy}>
        Continue with Google
      </button>
      <div className="my-4 flex items-center gap-3 text-xs text-slate-400">
        <span className="h-px flex-1 bg-slate-200 dark:bg-slate-800" />
        or
        <span className="h-px flex-1 bg-slate-200 dark:bg-slate-800" />
      </div>
    </>
  )
}
