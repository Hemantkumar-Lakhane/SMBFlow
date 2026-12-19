import React, { useEffect, useState, useRef, useCallback, useLayoutEffect } from 'react'
import { createPortal } from 'react-dom'
import { useLocation } from 'react-router-dom'
import { motion, AnimatePresence, useReducedMotion } from 'framer-motion'
import { ArrowLeft, ArrowRight, Check, X } from 'lucide-react'
import { useTour } from '../../contexts/TourContext'

const SPOTLIGHT_PADDING = 6
const TOOLTIP_GAP = 14
const VIEWPORT_MARGIN = 12

function findVisibleElement(selector) {
  if (!selector || typeof document === 'undefined') return null
  const candidates = document.querySelectorAll(selector)
  for (const el of candidates) {
    const rect = el.getBoundingClientRect()
    const style = window.getComputedStyle(el)
    if (
      rect.width > 0 &&
      rect.height > 0 &&
      rect.right > 4 &&
      rect.bottom > 4 &&
      rect.left < window.innerWidth &&
      style.display !== 'none' &&
      style.visibility !== 'hidden' &&
      style.opacity !== '0'
    ) {
      return el
    }
  }
  return null
}

function computeTooltipLayout(targetRect, tooltipSize, preferredPlacement) {
  const vw = window.innerWidth
  const vh = window.innerHeight
  const tw = tooltipSize.width || Math.min(340, vw - VIEWPORT_MARGIN * 2)
  const th = tooltipSize.height || 200

  if (!targetRect) {
    return {
      top: Math.max(VIEWPORT_MARGIN, (vh - th) / 2),
      left: Math.max(VIEWPORT_MARGIN, (vw - tw) / 2),
      placement: 'center',
      arrow: null,
    }
  }

  const spot = {
    top: targetRect.top - SPOTLIGHT_PADDING,
    left: targetRect.left - SPOTLIGHT_PADDING,
    right: targetRect.right + SPOTLIGHT_PADDING,
    bottom: targetRect.bottom + SPOTLIGHT_PADDING,
    width: targetRect.width + SPOTLIGHT_PADDING * 2,
    height: targetRect.height + SPOTLIGHT_PADDING * 2,
  }
  const targetCenterX = spot.left + spot.width / 2
  const targetCenterY = spot.top + spot.height / 2

  const fitsRight = spot.right + TOOLTIP_GAP + tw + VIEWPORT_MARGIN <= vw
  const fitsLeft = spot.left - TOOLTIP_GAP - tw - VIEWPORT_MARGIN >= 0
  const fitsBottom = spot.bottom + TOOLTIP_GAP + th + VIEWPORT_MARGIN <= vh
  const fitsTop = spot.top - TOOLTIP_GAP - th - VIEWPORT_MARGIN >= 0

  const orderMap = {
    right: ['right', 'bottom', 'top', 'left'],
    left: ['left', 'bottom', 'top', 'right'],
    bottom: ['bottom', 'top', 'right', 'left'],
    top: ['top', 'bottom', 'right', 'left'],
  }
  const order = orderMap[preferredPlacement] || orderMap.bottom
  const fits = { right: fitsRight, left: fitsLeft, bottom: fitsBottom, top: fitsTop }

  let placement = order.find(p => fits[p]) || (vw < 768 ? (spot.top > vh / 2 ? 'top' : 'bottom') : order[0])

  let top = 0
  let left = 0

  if (placement === 'right') {
    left = spot.right + TOOLTIP_GAP
    top = targetCenterY - th / 2
  } else if (placement === 'left') {
    left = spot.left - TOOLTIP_GAP - tw
    top = targetCenterY - th / 2
  } else if (placement === 'top') {
    left = targetCenterX - tw / 2
    top = spot.top - TOOLTIP_GAP - th
  } else {
    placement = 'bottom'
    left = targetCenterX - tw / 2
    top = spot.bottom + TOOLTIP_GAP
  }

  // Clamp inside viewport
  left = Math.min(Math.max(VIEWPORT_MARGIN, left), Math.max(VIEWPORT_MARGIN, vw - tw - VIEWPORT_MARGIN))
  top = Math.min(Math.max(VIEWPORT_MARGIN, top), Math.max(VIEWPORT_MARGIN, vh - th - VIEWPORT_MARGIN))

  // Compute directional arrow position relative to tooltip box
  let arrow = null
  const arrowMargin = 20
  if (placement === 'right') {
    arrow = {
      side: 'left',
      offset: Math.min(Math.max(arrowMargin, targetCenterY - top), th - arrowMargin),
    }
  } else if (placement === 'left') {
    arrow = {
      side: 'right',
      offset: Math.min(Math.max(arrowMargin, targetCenterY - top), th - arrowMargin),
    }
  } else if (placement === 'bottom') {
    arrow = {
      side: 'top',
      offset: Math.min(Math.max(arrowMargin, targetCenterX - left), tw - arrowMargin),
    }
  } else if (placement === 'top') {
    arrow = {
      side: 'bottom',
      offset: Math.min(Math.max(arrowMargin, targetCenterX - left), tw - arrowMargin),
    }
  }

  return { top, left, placement, arrow }
}

export function ProductTourOverlay() {
  const location = useLocation()
  const {
    status,
    currentStep,
    stepIndex,
    totalSteps,
    nextStep,
    prevStep,
    skipTour,
  } = useTour()

  const shouldReduceMotion = useReducedMotion()
  const tooltipRef = useRef(null)
  const nextBtnRef = useRef(null)
  const [targetEl, setTargetEl] = useState(null)
  const [targetRect, setTargetRect] = useState(null)
  const [tooltipSize, setTooltipSize] = useState({ width: 340, height: 200 })

  const isActive = status === 'active' && Boolean(currentStep)

  const measureTarget = useCallback((el) => {
    if (!el) {
      setTargetRect(null)
      return
    }
    const r = el.getBoundingClientRect()
    if (r.width === 0 && r.height === 0) {
      setTargetRect(null)
      return
    }
    setTargetRect({
      top: r.top,
      left: r.left,
      right: r.right,
      bottom: r.bottom,
      width: r.width,
      height: r.height,
    })
  }, [])

  // Locate target element (waiting briefly for sidebar/drawer CSS transitions)
  useEffect(() => {
    if (!isActive || !currentStep) {
      setTargetEl(null)
      setTargetRect(null)
      return
    }

    let cancelled = false
    let attempts = 0
    let rafId = null
    let settleTimer = null

    const resolve = () => {
      if (cancelled) return
      const primaryEl = findVisibleElement(currentStep.target)
      const fallbackEl =
        !primaryEl && attempts >= 15 && currentStep.fallbackTarget
          ? findVisibleElement(currentStep.fallbackTarget)
          : null
      const el = primaryEl || fallbackEl

      if (el) {
        setTargetEl(el)
        const r = el.getBoundingClientRect()
        const outOfView = r.top < 20 || r.bottom > window.innerHeight - 20
        if (outOfView) {
          el.scrollIntoView({
            behavior: shouldReduceMotion ? 'auto' : 'smooth',
            block: 'center',
            inline: 'nearest',
          })
        }
        measureTarget(el)
        // Re-measure after sidebar/drawer 300ms CSS transition settles
        settleTimer = setTimeout(() => {
          if (!cancelled) measureTarget(el)
        }, 320)
        return
      }

      attempts += 1
      if (attempts < 30) {
        rafId = requestAnimationFrame(resolve)
      } else {
        setTargetEl(null)
        setTargetRect(null)
      }
    }

    // Small initial delay when sidebar state might be toggling
    const startTimer = setTimeout(resolve, currentStep.requiresSidebar ? 80 : 16)

    return () => {
      cancelled = true
      clearTimeout(startTimer)
      clearTimeout(settleTimer)
      if (rafId) cancelAnimationFrame(rafId)
    }
  }, [isActive, currentStep, location.pathname, shouldReduceMotion, measureTarget])

  // Track resize, scroll, and target size changes
  useEffect(() => {
    if (!isActive || !targetEl) return

    const handleUpdate = () => measureTarget(targetEl)
    window.addEventListener('resize', handleUpdate)
    window.addEventListener('scroll', handleUpdate, true)

    let ro = null
    if (typeof ResizeObserver !== 'undefined') {
      ro = new ResizeObserver(handleUpdate)
      ro.observe(targetEl)
    }

    return () => {
      window.removeEventListener('resize', handleUpdate)
      window.removeEventListener('scroll', handleUpdate, true)
      ro?.disconnect()
    }
  }, [isActive, targetEl, measureTarget])

  // Measure tooltip dimensions after render for accurate clamping
  useLayoutEffect(() => {
    if (!isActive || !tooltipRef.current) return
    const r = tooltipRef.current.getBoundingClientRect()
    if (r.width > 0 && r.height > 0) {
      setTooltipSize(prev =>
        prev.width === r.width && prev.height === r.height
          ? prev
          : { width: r.width, height: r.height }
      )
    }
  }, [isActive, stepIndex, targetRect])

  // Keyboard navigation & focus management
  useEffect(() => {
    if (!isActive) return

    const focusTimer = setTimeout(() => {
      nextBtnRef.current?.focus({ preventScroll: true })
    }, 60)

    const handleKeyDown = (e) => {
      if (e.key === 'Escape') {
        e.preventDefault()
        skipTour()
      } else if (e.key === 'ArrowRight') {
        e.preventDefault()
        nextStep()
      } else if (e.key === 'ArrowLeft' && stepIndex > 0) {
        e.preventDefault()
        prevStep()
      }
    }

    window.addEventListener('keydown', handleKeyDown)
    return () => {
      clearTimeout(focusTimer)
      window.removeEventListener('keydown', handleKeyDown)
    }
  }, [isActive, stepIndex, nextStep, prevStep, skipTour])

  if (typeof document === 'undefined' || !isActive) return null

  const spot = targetRect
    ? {
        x: Math.max(0, targetRect.left - SPOTLIGHT_PADDING),
        y: Math.max(0, targetRect.top - SPOTLIGHT_PADDING),
        width: targetRect.width + SPOTLIGHT_PADDING * 2,
        height: targetRect.height + SPOTLIGHT_PADDING * 2,
      }
    : null

  const layout = computeTooltipLayout(targetRect, tooltipSize, currentStep.placement)
  const isLastStep = stepIndex === totalSteps - 1
  const progressPct = Math.round(((stepIndex + 1) / totalSteps) * 100)

  const arrowBaseClass =
    'absolute w-3 h-3 rotate-45 bg-white dark:bg-[#121826] border-[#e6dfd5] dark:border-[#233048]'

  return createPortal(
    <div
      className="fixed inset-0 z-[70] pointer-events-none"
      role="region"
      aria-label="Product tour"
    >
      {/* Dimmed Backdrop with SVG Spotlight Cutout */}
      <svg
        className="fixed inset-0 w-full h-full pointer-events-auto"
        aria-hidden="true"
      >
        <defs>
          <mask id="smbflow-tour-spotlight-mask">
            <rect x="0" y="0" width="100%" height="100%" fill="white" />
            {spot && (
              <rect
                x={spot.x}
                y={spot.y}
                width={spot.width}
                height={spot.height}
                rx="12"
                ry="12"
                fill="black"
              />
            )}
          </mask>
        </defs>
        <rect
          x="0"
          y="0"
          width="100%"
          height="100%"
          fill="rgba(15, 23, 42, 0.58)"
          mask="url(#smbflow-tour-spotlight-mask)"
        />
      </svg>

      {/* Spotlight Highlight Ring */}
      {spot && (
        <div
          aria-hidden="true"
          style={{
            top: spot.y,
            left: spot.x,
            width: spot.width,
            height: spot.height,
          }}
          className="fixed rounded-xl ring-2 ring-blue-500 dark:ring-amber-400 shadow-[0_0_0_4px_rgba(37,99,235,0.18)] dark:shadow-[0_0_0_4px_rgba(245,158,11,0.18)] transition-all duration-200 pointer-events-none"
        />
      )}

      {/* Floating Tooltip Card */}
      <AnimatePresence mode="wait">
        <motion.div
          key={currentStep.id}
          ref={tooltipRef}
          role="dialog"
          aria-modal="true"
          aria-labelledby="tour-step-title"
          initial={shouldReduceMotion ? { opacity: 1 } : { opacity: 0, scale: 0.97, y: 4 }}
          animate={{ opacity: 1, scale: 1, y: 0 }}
          exit={shouldReduceMotion ? { opacity: 0 } : { opacity: 0, scale: 0.97 }}
          transition={{ duration: shouldReduceMotion ? 0 : 0.18, ease: 'easeOut' }}
          style={{
            top: layout.top,
            left: layout.left,
            width: typeof window !== 'undefined' ? Math.min(340, window.innerWidth - VIEWPORT_MARGIN * 2) : 340,
          }}
          className="fixed z-[75] pointer-events-auto rounded-2xl bg-white dark:bg-[#121826] border border-[#e6dfd5] dark:border-[#233048] shadow-2xl p-4 sm:p-5 text-stone-900 dark:text-slate-100"
        >
          {/* Directional Arrow */}
          {layout.arrow?.side === 'left' && (
            <span
              aria-hidden="true"
              style={{ top: layout.arrow.offset - 6 }}
              className={`${arrowBaseClass} -left-1.5 border-l border-b`}
            />
          )}
          {layout.arrow?.side === 'right' && (
            <span
              aria-hidden="true"
              style={{ top: layout.arrow.offset - 6 }}
              className={`${arrowBaseClass} -right-1.5 border-r border-t`}
            />
          )}
          {layout.arrow?.side === 'top' && (
            <span
              aria-hidden="true"
              style={{ left: layout.arrow.offset - 6 }}
              className={`${arrowBaseClass} -top-1.5 border-l border-t`}
            />
          )}
          {layout.arrow?.side === 'bottom' && (
            <span
              aria-hidden="true"
              style={{ left: layout.arrow.offset - 6 }}
              className={`${arrowBaseClass} -bottom-1.5 border-r border-b`}
            />
          )}

          {/* Header: Step Progress + Close */}
          <div className="flex items-center justify-between gap-2 mb-2">
            <span className="text-[11px] font-semibold uppercase tracking-wider text-blue-600 dark:text-amber-400">
              Step {stepIndex + 1} of {totalSteps}
            </span>
            <button
              type="button"
              onClick={skipTour}
              aria-label="Skip tour"
              title="Skip tour (Esc)"
              className="w-6 h-6 rounded-full flex items-center justify-center text-stone-400 hover:text-stone-700 dark:text-slate-400 dark:hover:text-slate-200 hover:bg-stone-100 dark:hover:bg-[#182234] transition-colors cursor-pointer"
            >
              <X className="w-3.5 h-3.5" />
            </button>
          </div>

          {/* Progress Bar */}
          <div className="w-full h-1 rounded-full bg-stone-100 dark:bg-[#182234] overflow-hidden mb-3">
            <div
              className="h-full bg-blue-600 dark:bg-amber-500 rounded-full transition-all duration-300"
              style={{ width: `${progressPct}%` }}
            />
          </div>

          {/* Step Content */}
          <h3 id="tour-step-title" className="text-sm font-bold text-stone-900 dark:text-white">
            {currentStep.title}
          </h3>
          <p className="mt-1.5 text-xs sm:text-[13px] text-stone-600 dark:text-slate-400 leading-relaxed">
            {currentStep.description}
          </p>

          {/* Navigation Footer */}
          <div className="mt-4 pt-3 border-t border-stone-100 dark:border-[#233048] flex items-center justify-between gap-2">
            <button
              type="button"
              onClick={skipTour}
              className="text-xs font-medium text-stone-500 hover:text-stone-800 dark:text-slate-400 dark:hover:text-slate-200 transition-colors cursor-pointer"
            >
              Skip
            </button>

            <div className="flex items-center gap-2">
              {stepIndex > 0 && (
                <button
                  type="button"
                  onClick={prevStep}
                  className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl text-xs font-semibold text-stone-700 dark:text-slate-200 bg-stone-100 dark:bg-[#182234] hover:bg-stone-200 dark:hover:bg-[#233048] transition-colors cursor-pointer"
                >
                  <ArrowLeft className="w-3.5 h-3.5" />
                  <span>Back</span>
                </button>
              )}

              <button
                ref={nextBtnRef}
                type="button"
                onClick={nextStep}
                className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl text-xs font-semibold bg-blue-600 hover:bg-blue-700 dark:bg-amber-600 dark:hover:bg-amber-500 text-white shadow-xs transition-colors cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 dark:focus-visible:ring-amber-400"
              >
                <span>{isLastStep ? 'Finish' : 'Next'}</span>
                {isLastStep ? <Check className="w-3.5 h-3.5" /> : <ArrowRight className="w-3.5 h-3.5" />}
              </button>
            </div>
          </div>
        </motion.div>
      </AnimatePresence>
    </div>,
    document.body
  )
}
