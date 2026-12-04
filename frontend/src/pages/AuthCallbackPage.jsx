/**
 * OAuth Authentication Callback Handler
 * Processes external identity callbacks and establishes session tokens.
 */
import React, { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Loader2, AlertCircle, Sun, Moon } from 'lucide-react'
import { useAuth } from '../contexts/AuthContext'
import { useTheme } from '../contexts/ThemeContext'

export default function AuthCallbackPage() {
  const navigate = useNavigate()
  const { user, token, loading: authLoading } = useAuth()
  const { isDark, toggle: toggleTheme } = useTheme()
  const [error, setError] = useState(null)

  useEffect(() => {
    // 1. Wait until AuthContext finishes session hydration & /auth/me loading
    if (authLoading) return

    // 2. If session and user profile exist, route according to role and onboarding state
    if (token && user) {
      if (user.requires_onboarding) {
        navigate('/auth/signup', { replace: true })
      } else if (user.role === 'super_admin' || user.role === 'platform_admin') {
        navigate('/admin/copilot', { replace: true })
      } else {
        navigate('/copilot', { replace: true })
      }
      return
    }

    // 3. Handle error or unauthenticated state
    const params = new URLSearchParams(window.location.search)
    const errorDesc = params.get('error_description') || params.get('error')
    if (errorDesc) {
      setError(errorDesc)
      const timer = setTimeout(() => navigate('/auth', { replace: true }), 3000)
      return () => clearTimeout(timer)
    }

    // Safety timeout to allow async PKCE token exchange to settle
    const safetyTimer = setTimeout(() => {
      if (!token) {
        navigate('/auth', { replace: true })
      }
    }, 2500)

    return () => clearTimeout(safetyTimer)
  }, [token, user, authLoading, navigate])

  return (
    <div className="min-h-screen bg-[#faf8f5] dark:bg-[#0b0f17] flex flex-col items-center justify-center p-4 relative transition-colors">
      <button
        type="button"
        onClick={toggleTheme}
        aria-label={isDark ? 'Switch to Warm Light Mode' : 'Switch to Dark Mode'}
        className="absolute top-4 right-4 p-2 rounded-xl bg-white dark:bg-[#121826] border border-[#e6dfd5] dark:border-[#233048] text-stone-700 dark:text-amber-300 hover:bg-stone-100 dark:hover:bg-[#182234] transition-colors cursor-pointer shadow-xs"
      >
        {isDark ? <Sun className="w-4 h-4" /> : <Moon className="w-4 h-4" />}
      </button>
      <div className="flex items-center justify-center mb-4">
        <img 
          src="/isolatelogo.svg" 
          alt="Isolate" 
          className="h-9 w-auto max-w-[150px] object-contain dark:brightness-110"
        />
      </div>

      {error ? (
        <div className="flex items-center gap-2 text-red-600 dark:text-red-300 text-sm bg-red-50 dark:bg-red-950/40 border border-red-200 dark:border-red-800/60 rounded-lg p-4 max-w-md">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      ) : (
        <div className="flex items-center gap-2 text-stone-600 dark:text-slate-400 text-sm">
          <Loader2 className="w-4 h-4 text-amber-600 dark:text-amber-400 animate-spin" />
          <span>Completing authentication...</span>
        </div>
      )}
    </div>
  )
}
