import { Navigate, Outlet, useLocation } from 'react-router-dom'

import { useAuth } from '../../hooks/useAuth'

function FullScreenSpinner() {
  return (
    <div className="flex min-h-screen items-center justify-center" role="status" aria-live="polite">
      <span className="text-sm text-slate-500">Loading…</span>
    </div>
  )
}

/** Renders child routes only for signed-in users; everyone else is sent to /login. */
export function ProtectedRoute() {
  const { user, initialized } = useAuth()
  const location = useLocation()

  if (!initialized) return <FullScreenSpinner />
  if (!user) return <Navigate to="/login" replace state={{ from: location.pathname }} />
  return <Outlet />
}

/** Login / signup pages: signed-in users are sent to the dashboard instead. */
export function PublicOnlyRoute() {
  const { user, initialized } = useAuth()

  if (!initialized) return <FullScreenSpinner />
  if (user) return <Navigate to="/" replace />
  return <Outlet />
}
