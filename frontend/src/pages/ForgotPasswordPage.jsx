/**
 * Account Password Recovery Portal
 * Secure password reset request interface.
 */
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { AlertCircle, CheckCircle2, Loader2, ArrowLeft, Sun, Moon } from 'lucide-react'
import { createApiClient } from '../api/client'
import { createAuthService } from '../api/services/auth.service'
import { useTheme } from '../contexts/ThemeContext'

export default function ForgotPasswordPage() {
  const { isDark, toggle: toggleTheme } = useTheme()
  const [email, setEmail] = useState('')
  const [touched, setTouched] = useState(false)
  const [loading, setLoading] = useState(false)
  const [submitted, setSubmitted] = useState(false)
  const [devResetUrl, setDevResetUrl] = useState('')
  const [error, setError] = useState('')

  const emailValid = /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)
  const canSubmit = emailValid && !loading

  async function handleSubmit(e) {
    e.preventDefault()
    setTouched(true)
    if (!canSubmit) return

    setLoading(true)
    setError('')
    try {
      const auth = createAuthService(createApiClient(null))
      const res = await auth.forgotPassword(email.trim())
      // Generic success — identical regardless of whether the account exists.
      setSubmitted(true)
      if (res && res.dev_reset_url) setDevResetUrl(res.dev_reset_url)
    } catch (err) {
      // A failure here is a transport/server problem, not an account signal.
      const msg = String(err?.message || '')
      setError(
        /network error/i.test(msg)
          ? 'Unable to reach the server. Check your connection and try again.'
          : 'Something went wrong. Please try again in a moment.'
      )
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="min-h-screen bg-[#faf8f5] dark:bg-[#0b0f17] flex items-center justify-center p-4 relative transition-colors">
      <button
        type="button"
        onClick={toggleTheme}
        aria-label={isDark ? 'Switch to Warm Light Mode' : 'Switch to Dark Mode'}
        className="absolute top-4 right-4 p-2 rounded-xl bg-white dark:bg-[#121826] border border-[#e6dfd5] dark:border-[#233048] text-stone-700 dark:text-amber-300 hover:bg-stone-100 dark:hover:bg-[#182234] transition-colors cursor-pointer shadow-xs"
      >
        {isDark ? <Sun className="w-4 h-4" /> : <Moon className="w-4 h-4" />}
      </button>

      <div className="w-full max-w-sm animate-fade-up">
        <div className="flex items-center justify-center mb-8">
          <img 
            src="/isolatelogo.svg" 
            alt="Isolate" 
            className="h-9 w-auto max-w-[150px] object-contain dark:brightness-110"
          />
        </div>

        <div className="bg-white dark:bg-[#121826] border border-[#e6dfd5] dark:border-[#233048] rounded-2xl p-8 shadow-sm">
          {submitted ? (
            <>
              <div className="flex items-center gap-2.5 mb-3">
                <CheckCircle2 size={18} className="text-emerald-500 shrink-0" />
                <h1 className="text-lg font-semibold text-stone-900 dark:text-white">Check your email</h1>
              </div>
              <p role="status" className="text-sm text-stone-600 dark:text-slate-300 leading-relaxed">
                If an account exists for that email, you'll receive password reset instructions.
              </p>

              {devResetUrl && (
                <div className="mt-5 rounded-lg border border-amber-300 dark:border-amber-700/60 bg-amber-50 dark:bg-amber-950/30 p-3">
                  <p className="text-[11px] font-semibold uppercase tracking-wide text-amber-700 dark:text-amber-400 mb-1">
                    Developer only · not a real email
                  </p>
                  <p className="text-xs text-amber-800 dark:text-amber-200 mb-2 leading-relaxed">
                    Email delivery isn't configured in this environment, so the reset
                    link is shown here for local testing.
                  </p>
                  <a
                    href={devResetUrl}
                    className="text-xs font-medium text-amber-700 dark:text-amber-400 underline break-all"
                  >
                    {devResetUrl}
                  </a>
                </div>
              )}

              <Link
                to="/auth"
                className="mt-6 inline-flex items-center gap-1.5 text-sm font-medium text-amber-700 dark:text-amber-400 hover:underline"
              >
                <ArrowLeft size={14} /> Return to sign in
              </Link>
            </>
          ) : (
            <>
              <h1 className="text-lg font-semibold text-stone-900 dark:text-white mb-1">Reset your password</h1>
              <p className="text-sm text-stone-500 dark:text-slate-400 mb-6">
                Enter your account email and we'll send you a reset link.
              </p>

              {error && (
                <div
                  role="alert"
                  className="flex items-start gap-2.5 bg-red-50 dark:bg-red-950/40 border border-red-200 dark:border-red-800/60 rounded-lg px-4 py-3 mb-4"
                >
                  <AlertCircle size={15} className="text-red-500 shrink-0 mt-0.5" />
                  <p className="text-sm text-red-700 dark:text-red-300">{error}</p>
                </div>
              )}

              <form onSubmit={handleSubmit} noValidate className="space-y-4">
                <div>
                  <label htmlFor="fp-email" className="block text-xs font-medium text-stone-700 dark:text-slate-300 mb-1.5">
                    Email address
                  </label>
                  <input
                    id="fp-email"
                    type="email"
                    value={email}
                    onChange={e => { setEmail(e.target.value); setError('') }}
                    onBlur={() => setTouched(true)}
                    placeholder="you@company.com"
                    autoComplete="email"
                    autoFocus
                    aria-invalid={touched && !emailValid}
                    aria-describedby={touched && !emailValid ? 'fp-email-error' : undefined}
                    className={`w-full px-3 py-2 text-sm border rounded-lg bg-white dark:bg-[#0f141f] text-stone-900 dark:text-slate-100 placeholder:text-stone-400 dark:placeholder:text-slate-500 focus:outline-none focus:ring-2 transition-colors ${
                      touched && !emailValid
                        ? 'border-red-300 focus:ring-red-500/20 focus:border-red-400'
                        : 'border-[#e6dfd5] dark:border-[#233048] focus:ring-amber-500/20 focus:border-amber-500'
                    }`}
                  />
                  {touched && !emailValid && (
                    <p id="fp-email-error" className="mt-1 text-xs text-red-600">Enter a valid email address.</p>
                  )}
                </div>

                <button
                  type="submit"
                  disabled={!canSubmit}
                  className="w-full py-2.5 bg-stone-900 hover:bg-stone-800 dark:bg-amber-500 dark:hover:bg-amber-400 dark:text-slate-950 text-white text-sm font-medium rounded-lg disabled:opacity-50 disabled:cursor-not-allowed transition-colors flex items-center justify-center gap-2 cursor-pointer"
                >
                  {loading ? (<><Loader2 size={15} className="animate-spin" />Sending...</>) : 'Send reset link'}
                </button>
              </form>

              <Link
                to="/auth"
                className="mt-6 inline-flex items-center gap-1.5 text-sm font-medium text-amber-700 dark:text-amber-400 hover:underline"
              >
                <ArrowLeft size={14} /> Back to sign in
              </Link>
            </>
          )}
        </div>
      </div>
    </div>
  )
}
