import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'

import { ProtectedRoute, PublicOnlyRoute } from './components/auth/ProtectedRoute'
import { useAuthInit } from './hooks/useAuth'
import { isSupabaseConfigured } from './lib/supabase'
import Dashboard from './pages/Dashboard'
import Login from './pages/Login'
import Signup from './pages/Signup'

function SetupNotice() {
  return (
    <main className="flex min-h-screen items-center justify-center px-4">
      <div className="card max-w-md p-6">
        <h1 className="text-lg font-semibold">Supabase is not configured</h1>
        <p className="mt-2 text-sm text-slate-600 dark:text-slate-400">
          Copy <code className="font-mono">frontend/.env.example</code> to{' '}
          <code className="font-mono">frontend/.env</code>, set{' '}
          <code className="font-mono">VITE_SUPABASE_URL</code> and{' '}
          <code className="font-mono">VITE_SUPABASE_ANON_KEY</code>, then restart the dev server.
        </p>
      </div>
    </main>
  )
}

function AppRoutes() {
  useAuthInit()
  return (
    <Routes>
      <Route element={<PublicOnlyRoute />}>
        <Route path="/login" element={<Login />} />
        <Route path="/signup" element={<Signup />} />
      </Route>
      <Route element={<ProtectedRoute />}>
        <Route path="/" element={<Dashboard />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}

export default function App() {
  if (!isSupabaseConfigured) return <SetupNotice />
  return (
    <BrowserRouter>
      <AppRoutes />
    </BrowserRouter>
  )
}
