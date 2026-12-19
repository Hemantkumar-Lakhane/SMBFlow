import { useState, useEffect, useCallback } from 'react'
import { useNavigate } from 'react-router-dom'
import { useAuth } from '../contexts/AuthContext'
import { Compass, ArrowRight, X } from 'lucide-react'

const TOUR_STEPS = [
  {
    route: '/connections',
    target: '/connections',
    title: 'Connect Your Apps',
    description:
      'Link Gmail, Google Calendar, or Slack so Isolate can summarize emails, schedule posts, and save you hours.',
    tag: 'Setup · Step 1 of 4',
    primaryLabel: 'Next',
    actionLabel: 'Connect Now',
  },
  {
    route: '/copilot',
    target: '/copilot',
    title: 'Ask Your AI Assistant',
    description:
      'Type what you need in plain English—like summarizing today’s inbox or planning a product launch.',
    tag: 'Step 2 of 4',
    primaryLabel: 'Next',
  },
  {
    route: '/workflows',
    target: '/workflows',
    title: 'Run Ready-Made Workflows',
    description:
      'Pick a workflow like Gmail Summarizer, Product Launch Sprint, or Meeting Notes and launch in seconds.',
    tag: 'Step 3 of 4',
    primaryLabel: 'Next',
  },
  {
    route: '/escalations',
    target: '/escalations',
    title: 'Review & Approve',
    description:
      'Nothing is sent or posted without your okay. Edit or approve every action in one click.',
    tag: 'Step 4 of 4',
    primaryLabel: 'Finish',
  },
]

const TOUR_SESSION_KEY = 'isolate_tour_active_step'

export default function GuidedTour() {
  const { user } = useAuth()
  const navigate = useNavigate()
  const storageKey = `isolate_guided_tour_done_${user?.id || 'default'}`

  const [open, setOpen] = useState(() => sessionStorage.getItem(TOUR_SESSION_KEY) !== null)
  const [stepIndex, setStepIndex] = useState(() => {
    const saved = sessionStorage.getItem(TOUR_SESSION_KEY)
    return saved !== null ? Number(saved) : -1
  })
  const [targetRect, setTargetRect] = useState(null)

  useEffect(() => {
    const onStartTour = () => {
      setStepIndex(-1)
      setOpen(true)
    }
    window.addEventListener('isolate:start-tour', onStartTour)
    return () => window.removeEventListener('isolate:start-tour', onStartTour)
  }, [])

  useEffect(() => {
    if (!user) return
    const done = localStorage.getItem(storageKey)
    if (!done) {
      const timer = setTimeout(() => {
        setStepIndex(-1)
        setOpen(true)
      }, 600)
      return () => clearTimeout(timer)
    }
  }, [user, storageKey])

  const updateTargetRect = useCallback(() => {
    if (!open || stepIndex < 0 || stepIndex >= TOUR_STEPS.length) {
      setTargetRect(null)
      return
    }
    const el = document.querySelector(`[data-tour-id="${TOUR_STEPS[stepIndex].target}"]`)
    if (el) {
      const rect = el.getBoundingClientRect()
      setTargetRect({
        top: rect.top,
        left: rect.left,
        width: rect.width,
        height: rect.height,
        right: rect.right,
      })
    } else {
      setTargetRect(null)
    }
  }, [open, stepIndex])

  useEffect(() => {
    updateTargetRect()
    window.addEventListener('resize', updateTargetRect)
    return () => window.removeEventListener('resize', updateTargetRect)
  }, [updateTargetRect])

  useEffect(() => {
    if (!open) return
    const prevOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    const onKeyDown = (e) => {
      if (e.key === 'Escape') {
        localStorage.setItem(storageKey, 'true')
        setOpen(false)
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => {
      document.body.style.overflow = prevOverflow
      window.removeEventListener('keydown', onKeyDown)
    }
  }, [open, storageKey])

  const goToStep = (nextIndex) => {
    sessionStorage.setItem(TOUR_SESSION_KEY, String(nextIndex))
    setStepIndex(nextIndex)
    if (nextIndex >= 0 && nextIndex < TOUR_STEPS.length) {
      navigate(TOUR_STEPS[nextIndex].route)
    }
  }

  const finishTour = () => {
    sessionStorage.removeItem(TOUR_SESSION_KEY)
    localStorage.setItem(storageKey, 'true')
    setOpen(false)
  }

  if (!open) return null

  // Welcome Modal
  if (stepIndex === -1) {
    return (
      <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/45 backdrop-blur-sm p-4">
        <div className="relative w-full max-w-md rounded-2xl bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] shadow-2xl p-6 sm:p-7">
          <button
            type="button"
            onClick={finishTour}
            aria-label="Close tour"
            className="absolute top-4 right-4 text-slate-400 hover:text-slate-600 dark:hover:text-slate-200 transition-colors"
          >
            <X className="w-4 h-4" />
          </button>

          <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-blue-50 dark:bg-blue-950/50 border border-blue-200 dark:border-blue-800/60 text-xs font-semibold text-blue-600 dark:text-blue-400 mb-4">
            <Compass className="w-3.5 h-3.5" />
            Guided Product Tour
          </span>

          <h2 className="text-xl font-bold text-slate-900 dark:text-white mb-2">
            Welcome to Isolate
          </h2>
          <p className="text-sm text-slate-600 dark:text-slate-300 leading-relaxed mb-6">
            Connect your apps, run your first workflow, and approve everything from one place.
          </p>

          <div className="flex items-center justify-end gap-2.5">
            <button
              type="button"
              onClick={finishTour}
              className="px-4 py-2 rounded-lg border border-slate-200 dark:border-slate-700 text-xs font-semibold text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800 transition-colors"
            >
              Skip Tour
            </button>
            <button
              type="button"
              onClick={() => goToStep(0)}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold shadow-sm transition-colors"
            >
              <span>Get Started</span>
              <ArrowRight className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>
      </div>
    )
  }

  const currentStep = TOUR_STEPS[stepIndex]
  const isLast = stepIndex === TOUR_STEPS.length - 1

  const isMobile = typeof window !== 'undefined' && window.innerWidth < 640
  const popoverTop = targetRect && !isMobile
    ? Math.min(Math.max(targetRect.top - 12, 16), window.innerHeight - 260)
    : Math.max(80, Math.floor((typeof window !== 'undefined' ? window.innerHeight : 700) / 2 - 120))
  const popoverLeft = targetRect && !isMobile
    ? Math.max(16, Math.min(targetRect.right + 16, window.innerWidth - 400))
    : Math.max(16, Math.floor(((typeof window !== 'undefined' ? window.innerWidth : 400) - 320) / 2))

  return (
    <div className="fixed inset-0 z-50 bg-slate-950/35 backdrop-blur-[1px]">
      {/* Spotlight highlight around the active sidebar item */}
      {targetRect && (
        <div
          className="fixed rounded-xl border-2 border-blue-500 bg-blue-500/10 shadow-[0_0_0_9999px_rgba(15,23,42,0.35)] pointer-events-none transition-all duration-200"
          style={{
            top: targetRect.top - 3,
            left: targetRect.left - 3,
            width: targetRect.width + 6,
            height: targetRect.height + 6,
          }}
        />
      )}

      {/* Floating Step Card */}
      <div
        className="fixed w-80 sm:w-96 rounded-2xl bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] shadow-2xl p-5 transition-all duration-200"
        style={{ top: popoverTop, left: popoverLeft }}
      >
        <div className="flex items-start justify-between gap-2 mb-2">
          <h3 className="text-base font-bold text-slate-900 dark:text-white">
            {currentStep.title}
          </h3>
          <button
            type="button"
            onClick={finishTour}
            aria-label="Close tour"
            className="text-slate-400 hover:text-slate-600 dark:hover:text-slate-200"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <p className="text-xs sm:text-sm text-slate-600 dark:text-slate-300 leading-relaxed mb-4">
          {currentStep.description}
        </p>

        <div className="text-right text-[11px] font-semibold text-blue-600 dark:text-blue-400 mb-3">
          {currentStep.tag}
        </div>

        <div className="flex items-center justify-between gap-2">
          <button
            type="button"
            onClick={finishTour}
            className="text-xs font-medium text-slate-500 hover:text-slate-700 dark:text-slate-400 dark:hover:text-slate-200"
          >
            Skip Tour
          </button>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => goToStep(stepIndex - 1)}
              className="px-3.5 py-1.5 rounded-lg border border-slate-200 dark:border-slate-700 text-xs font-semibold text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-800 transition-colors"
            >
              Back
            </button>
            {currentStep.actionLabel && (
              <button
                type="button"
                onClick={finishTour}
                className="px-3.5 py-1.5 rounded-lg border border-blue-200 dark:border-blue-800 text-xs font-semibold text-blue-600 dark:text-blue-400 hover:bg-blue-50 dark:hover:bg-blue-950/40 transition-colors"
              >
                {currentStep.actionLabel}
              </button>
            )}
            <button
              type="button"
              onClick={() => (isLast ? finishTour() : goToStep(stepIndex + 1))}
              className="px-4 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold shadow-sm transition-colors"
            >
              {currentStep.primaryLabel}
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}
