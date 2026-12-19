import React, { createContext, useContext, useState, useEffect, useCallback, useMemo, useRef } from 'react'
import { useLocation } from 'react-router-dom'
import { getTourStepsForRole } from '../config/tourSteps'
import { readTourStatus, writeTourStatus } from '../utils/tourStorage'

const TourContext = createContext(null)

export function TourProvider({
  user,
  api,
  isAdmin = false,
  sidebarCollapsed = false,
  setSidebarCollapsed,
  mobileMenuOpen = false,
  setMobileMenuOpen,
  children,
}) {
  const location = useLocation()
  const [status, setStatus] = useState('idle') // 'idle' | 'welcome' | 'active' | 'completed'
  const [stepIndex, setStepIndex] = useState(0)

  // Guard against React StrictMode double-invocation and re-renders for the same user session
  const autoCheckedUserRef = useRef(null)
  const prevSidebarRef = useRef(null)

  const steps = useMemo(() => getTourStepsForRole(isAdmin), [isAdmin])
  const currentStep = status === 'active' ? steps[stepIndex] || null : null

  const isAuthOrPublicRoute =
    location.pathname.startsWith('/auth') ||
    location.pathname === '/landing' ||
    location.pathname === '/login'

  // Reset and evaluate tour eligibility whenever the authenticated user changes
  useEffect(() => {
    const userId = user?.id
    if (!userId || user?.requires_onboarding || isAuthOrPublicRoute) {
      if (!userId) {
        autoCheckedUserRef.current = null
        setStatus('idle')
        setStepIndex(0)
      }
      return
    }

    if (autoCheckedUserRef.current === userId) return
    autoCheckedUserRef.current = userId

    const localPersisted = readTourStatus(userId)
    if (localPersisted) {
      setStatus('idle')
    }

    let cancelled = false
    const checkDbStatus = async () => {
      try {
        if (api) {
          const res = await api.get('/api/v1/auth/tour-status')
          const dbStatus = res?.data?.status
          if (cancelled) return
          if (dbStatus === 'completed' || dbStatus === 'skipped') {
            writeTourStatus(userId, dbStatus)
            setStatus('idle')
            return
          }
        }
      } catch (_) {
        // Fallback to localStorage check below
      }
      if (!cancelled && !localPersisted) {
        setStepIndex(0)
        setStatus('welcome')
      }
    }
    checkDbStatus()
    return () => { cancelled = true }
  }, [user?.id, user?.requires_onboarding, isAuthOrPublicRoute, api])

  const captureSidebarState = useCallback(() => {
    if (!prevSidebarRef.current) {
      prevSidebarRef.current = {
        collapsed: Boolean(sidebarCollapsed),
        mobileOpen: Boolean(mobileMenuOpen),
      }
    }
  }, [sidebarCollapsed, mobileMenuOpen])

  const restoreSidebarState = useCallback(() => {
    const saved = prevSidebarRef.current
    if (!saved) return
    prevSidebarRef.current = null

    if (typeof window !== 'undefined' && window.innerWidth < 768) {
      setMobileMenuOpen?.(saved.mobileOpen)
    } else {
      setSidebarCollapsed?.(saved.collapsed)
    }
  }, [setMobileMenuOpen, setSidebarCollapsed])

  // Coordinate responsive sidebar / mobile drawer visibility for the active step
  useEffect(() => {
    if (status !== 'active' || !currentStep) return

    const isMobile = typeof window !== 'undefined' && window.innerWidth < 768
    if (currentStep.requiresSidebar) {
      if (isMobile) {
        setMobileMenuOpen?.(true)
      } else if (sidebarCollapsed) {
        setSidebarCollapsed?.(false)
      }
    } else if (isMobile && mobileMenuOpen) {
      setMobileMenuOpen?.(false)
    }
  }, [status, currentStep, sidebarCollapsed, mobileMenuOpen, setMobileMenuOpen, setSidebarCollapsed])

  const startTour = useCallback(() => {
    captureSidebarState()
    setStepIndex(0)
    setStatus('active')
  }, [captureSidebarState])

  const persistStatus = useCallback((nextState) => {
    if (!user?.id) return
    writeTourStatus(user.id, nextState)
    if (api) {
      api.post('/api/v1/auth/tour-status', { status: nextState }).catch(() => {})
    }
  }, [user?.id, api])

  const skipTour = useCallback(() => {
    persistStatus('skipped')
    restoreSidebarState()
    setStatus('idle')
    setStepIndex(0)
  }, [persistStatus, restoreSidebarState])

  const finishTour = useCallback(() => {
    persistStatus('completed')
    restoreSidebarState()
    setStatus('completed')
  }, [persistStatus, restoreSidebarState])

  const nextStep = useCallback(() => {
    if (stepIndex < steps.length - 1) {
      setStepIndex(i => i + 1)
    } else {
      finishTour()
    }
  }, [stepIndex, steps.length, finishTour])

  const prevStep = useCallback(() => {
    setStepIndex(i => (i > 0 ? i - 1 : 0))
  }, [])

  const dismissCompletion = useCallback(() => {
    setStatus('idle')
    setStepIndex(0)
  }, [])

  const replayTour = useCallback(() => {
    setStepIndex(0)
    setStatus('welcome')
  }, [])

  const value = useMemo(
    () => ({
      status,
      steps,
      stepIndex,
      totalSteps: steps.length,
      currentStep,
      isAdmin,
      startTour,
      skipTour,
      nextStep,
      prevStep,
      finishTour,
      dismissCompletion,
      replayTour,
    }),
    [
      status,
      steps,
      stepIndex,
      currentStep,
      isAdmin,
      startTour,
      skipTour,
      nextStep,
      prevStep,
      finishTour,
      dismissCompletion,
      replayTour,
    ]
  )

  return <TourContext.Provider value={value}>{children}</TourContext.Provider>
}

export function useTour() {
  const ctx = useContext(TourContext)
  if (!ctx) throw new Error('useTour must be used inside <TourProvider>')
  return ctx
}
