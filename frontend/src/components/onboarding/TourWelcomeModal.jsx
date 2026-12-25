import React, { useEffect, useRef } from 'react'
import { createPortal } from 'react-dom'
import { motion, AnimatePresence, useReducedMotion } from 'framer-motion'
import { ArrowRight, CheckCircle2, X } from 'lucide-react'
import { useTour } from '../../contexts/TourContext'

export function TourWelcomeModal() {
  const { status, isAdmin, startTour, skipTour, dismissCompletion, totalSteps } = useTour()
  const shouldReduceMotion = useReducedMotion()
  const primaryBtnRef = useRef(null)

  const isOpen = status === 'welcome' || status === 'completed'

  useEffect(() => {
    if (!isOpen) return
    const timer = setTimeout(() => {
      primaryBtnRef.current?.focus()
    }, 50)

    const handleKeyDown = (e) => {
      if (e.key === 'Escape') {
        e.preventDefault()
        if (status === 'welcome') skipTour()
        else dismissCompletion()
      }
    }
    window.addEventListener('keydown', handleKeyDown)
    return () => {
      clearTimeout(timer)
      window.removeEventListener('keydown', handleKeyDown)
    }
  }, [isOpen, status, skipTour, dismissCompletion])

  if (typeof document === 'undefined') return null

  return createPortal(
    <AnimatePresence>
      {isOpen && (
        <div
          className="fixed inset-0 z-[75] flex items-center justify-center p-4"
          role="dialog"
          aria-modal="true"
          aria-labelledby="onboarding-modal-title"
        >
          {/* Dimmed backdrop */}
          <motion.div
            initial={shouldReduceMotion ? { opacity: 1 } : { opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={shouldReduceMotion ? { opacity: 0 } : { opacity: 0 }}
            transition={{ duration: shouldReduceMotion ? 0 : 0.2 }}
            className="fixed inset-0 bg-slate-950/60 backdrop-blur-[2px]"
            onClick={status === 'welcome' ? skipTour : dismissCompletion}
            aria-hidden="true"
          />

          {/* Modal Card */}
          <motion.div
            initial={shouldReduceMotion ? { opacity: 1 } : { opacity: 0, scale: 0.96, y: 10 }}
            animate={{ opacity: 1, scale: 1, y: 0 }}
            exit={shouldReduceMotion ? { opacity: 0 } : { opacity: 0, scale: 0.96, y: 8 }}
            transition={{ duration: shouldReduceMotion ? 0 : 0.22, ease: 'easeOut' }}
            className="relative z-10 w-full max-w-md rounded-3xl bg-white dark:bg-[#121826] border border-[#e6dfd5] dark:border-[#233048] shadow-2xl p-6 sm:p-7 text-stone-900 dark:text-slate-100"
          >
            {/* Close button */}
            <button
              type="button"
              onClick={status === 'welcome' ? skipTour : dismissCompletion}
              aria-label={status === 'welcome' ? 'Skip tour' : 'Close'}
              className="absolute top-4 right-4 w-8 h-8 rounded-full flex items-center justify-center text-stone-400 hover:text-stone-700 dark:text-slate-400 dark:hover:text-slate-200 hover:bg-stone-100 dark:hover:bg-[#182234] transition-colors cursor-pointer"
            >
              <X className="w-4 h-4" />
            </button>

            {status === 'welcome' ? (
              <div className="flex flex-col items-center text-center">
                <div className="mb-4 flex items-center gap-2.5">
                  <img
                    src="/isolatelogo.svg"
                    alt="Isolate"
                    className="h-7 w-auto object-contain dark:brightness-110"
                  />
                </div>

                <div className="w-16 h-16 rounded-2xl bg-[#faf8f5] dark:bg-[#182234] border border-[#e6dfd5] dark:border-amber-500/30 p-2.5 shadow-sm flex items-center justify-center mb-4">
                  <img src="/assets/tools/robot.png" alt="Isolate Assistant" className="w-full h-full object-contain" />
                </div>

                <h2
                  id="onboarding-modal-title"
                  className="text-xl font-bold tracking-tight text-stone-900 dark:text-white"
                >
                  Welcome to Isolate!
                </h2>

                <p className="mt-2 text-sm text-stone-600 dark:text-slate-400 leading-relaxed max-w-sm">
                  {isAdmin
                    ? `Take a quick ${totalSteps}-step tour of the Platform Admin workspace — from AI Diagnostics to Workflow QA and Fleet Routing.`
                    : `Take a quick ${totalSteps}-step tour to see how your AI Assistant, Action Center, Workflows, and Integrations work together.`}
                </p>

                <div className="mt-6 flex flex-col sm:flex-row items-center gap-2.5 w-full">
                  <button
                    ref={primaryBtnRef}
                    type="button"
                    onClick={startTour}
                    className="w-full sm:flex-1 inline-flex items-center justify-center gap-2 px-5 py-2.5 rounded-xl text-sm font-semibold bg-blue-600 hover:bg-blue-700 dark:bg-amber-600 dark:hover:bg-amber-500 text-white shadow-sm transition-colors cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 dark:focus-visible:ring-amber-400 focus-visible:ring-offset-2"
                  >
                    <span>Start Tour</span>
                    <ArrowRight className="w-4 h-4" />
                  </button>

                  <button
                    type="button"
                    onClick={skipTour}
                    className="w-full sm:w-auto px-5 py-2.5 rounded-xl text-sm font-medium text-stone-600 dark:text-slate-300 hover:bg-stone-100 dark:hover:bg-[#182234] border border-[#e6dfd5] dark:border-[#233048] transition-colors cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-stone-400"
                  >
                    Skip Tour
                  </button>
                </div>
              </div>
            ) : (
              <div className="flex flex-col items-center text-center">
                <div className="relative mb-4">
                  <div className="w-16 h-16 rounded-2xl bg-[#faf8f5] dark:bg-[#182234] border border-[#e6dfd5] dark:border-[#233048] p-2.5 shadow-sm flex items-center justify-center">
                    <img src="/assets/tools/robot.png" alt="Isolate Assistant" className="w-full h-full object-contain" />
                  </div>
                  <span className="absolute -bottom-1.5 -right-1.5 w-7 h-7 rounded-full bg-emerald-500 text-white flex items-center justify-center shadow-md border-2 border-white dark:border-[#121826]">
                    <CheckCircle2 className="w-4 h-4" />
                  </span>
                </div>

                <h2
                  id="onboarding-modal-title"
                  className="text-xl font-bold tracking-tight text-stone-900 dark:text-white"
                >
                  You&apos;re all set!
                </h2>

                <p className="mt-2 text-sm text-stone-600 dark:text-slate-400 leading-relaxed max-w-sm">
                  You&apos;ve completed the Isolate workspace tour. You can replay this guide anytime from{' '}
                  <span className="font-semibold text-stone-800 dark:text-slate-200">Profile Settings</span>.
                </p>

                <button
                  ref={primaryBtnRef}
                  type="button"
                  onClick={dismissCompletion}
                  className="mt-6 w-full inline-flex items-center justify-center gap-2 px-5 py-2.5 rounded-xl text-sm font-semibold bg-blue-600 hover:bg-blue-700 dark:bg-amber-600 dark:hover:bg-amber-500 text-white shadow-sm transition-colors cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 dark:focus-visible:ring-amber-400 focus-visible:ring-offset-2"
                >
                  Finish
                </button>
              </div>
            )}
          </motion.div>
        </div>
      )}
    </AnimatePresence>,
    document.body
  )
}
