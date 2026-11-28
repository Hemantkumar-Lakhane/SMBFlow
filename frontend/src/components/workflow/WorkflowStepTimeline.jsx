/**
 * WorkflowStepTimeline
 * Clean, horizontal step-by-step bead timeline (matching the Landing Page showcase)
 * used for all read-only workflow previews across Copilot, Workflow Runner, and Templates.
 */
import React from 'react'
import { Check, Loader2, AlertCircle } from 'lucide-react'
import ToolLogo from '../common/ToolLogo'

export default function WorkflowStepTimeline({
  steps = [],
  selectedStepId = null,
  onSelectStep = null,
  showOutcome = true,
  compact = false,
  className = '',
}) {
  if (!steps || steps.length === 0) return null

  const allCompleted = steps.every((s) => s.status === 'completed' || s.status === 'success')
  const anyFailed = steps.some((s) => s.status === 'failed' || s.status === 'error')

  return (
    <div className={`w-full overflow-x-auto ${className}`}>
      <div
        className={`flex items-start justify-between relative ${
          compact ? 'min-w-[420px] py-2.5 px-2' : 'min-w-[640px] py-5 px-6'
        }`}
      >
        {/* Background Track */}
        <div
          className={`absolute h-1 -translate-y-1/2 pointer-events-none rounded-full bg-stone-200 dark:bg-[#233048] ${
            compact ? 'top-[40px] left-8 right-8' : 'top-[60px] left-14 right-14'
          }`}
        />
        {/* Warm Amber-to-Emerald Track Highlight */}
        <div
          className={`absolute h-1 -translate-y-1/2 pointer-events-none rounded-full bg-gradient-to-r from-amber-400 via-amber-500 to-emerald-500 opacity-65 ${
            compact ? 'top-[40px] left-8 right-8' : 'top-[60px] left-14 right-14'
          }`}
        />

        {steps.map((step, idx) => {
          const stepId = step.id || `step_${idx}`
          const isSelected = selectedStepId != null && selectedStepId === stepId
          const isRunning = step.status === 'running' || step.status === 'active'
          const isCompleted = step.status === 'completed' || step.status === 'success'
          const isFailed = step.status === 'failed' || step.status === 'error'
          const isClickable = typeof onSelectStep === 'function'

          return (
            <div
              key={stepId}
              onClick={isClickable ? () => onSelectStep(step, idx) : undefined}
              className={`relative z-10 flex flex-col items-center text-center group px-1 ${
                compact ? 'max-w-[92px]' : 'max-w-[132px]'
              } ${isClickable ? 'cursor-pointer' : 'cursor-default'}`}
            >
              <span
                className={`font-mono font-semibold rounded-md transition-colors ${
                  compact ? 'text-[9px] mb-1.5 px-1.5 py-0.5' : 'text-[10px] mb-2 px-2 py-0.5'
                } ${
                  isSelected
                    ? 'bg-amber-100 text-amber-900 dark:bg-amber-900/40 dark:text-amber-300'
                    : 'bg-stone-100 text-stone-500 dark:bg-[#182234] dark:text-slate-400'
                }`}
              >
                {step.stepLabel || `Step ${idx + 1}`}
              </span>

              {/* Circular Bead */}
              <div
                className={`rounded-full border-2 flex items-center justify-center shadow-md transition-all duration-200 ${
                  compact ? 'w-9 h-9' : 'w-12 h-12'
                } ${isClickable ? 'group-hover:scale-105' : ''} ${
                  isFailed
                    ? 'bg-red-50 dark:bg-red-950/40 border-red-500'
                    : isRunning
                    ? 'bg-white dark:bg-[#0f141f] border-amber-500 ring-4 ring-amber-500/20'
                    : isCompleted
                    ? 'bg-white dark:bg-[#0f141f] border-emerald-500'
                    : isSelected
                    ? 'bg-white dark:bg-[#0f141f] border-amber-600 ring-4 ring-amber-500/20'
                    : 'bg-white dark:bg-[#0f141f] border-amber-500/85'
                }`}
              >
                {isRunning ? (
                  <Loader2 className={`${compact ? 'w-3.5 h-3.5' : 'w-5 h-5'} text-amber-500 animate-spin`} />
                ) : isFailed ? (
                  <AlertCircle className={`${compact ? 'w-3.5 h-3.5' : 'w-5 h-5'} text-red-500`} />
                ) : (
                  <ToolLogo
                    name={step.tool || step.brand || step.agent || 'webhook'}
                    className={compact ? 'w-4 h-4' : 'w-5 h-5'}
                  />
                )}
              </div>

              <p
                className={`font-bold text-stone-900 dark:text-white leading-tight line-clamp-1 ${
                  compact ? 'text-[10px] mt-1.5' : 'text-xs mt-2.5'
                }`}
              >
                {step.title || step.label || step.name}
              </p>
              {!compact && (
                <p className="text-[10px] text-stone-500 dark:text-slate-400 mt-1 leading-snug line-clamp-2">
                  {isRunning
                    ? 'Running...'
                    : isCompleted
                    ? 'Completed'
                    : step.subtitle || step.desc || 'Ready'}
                </p>
              )}
            </div>
          )
        })}

        {/* Final Outcome Bead */}
        {showOutcome && (
          <div
            className={`relative z-10 flex flex-col items-center text-center px-1 ${
              compact ? 'max-w-[72px]' : 'max-w-[100px]'
            }`}
          >
            <span
              className={`font-mono font-semibold rounded-md bg-stone-100 text-stone-500 dark:bg-[#182234] dark:text-slate-400 ${
                compact ? 'text-[9px] mb-1.5 px-1.5 py-0.5' : 'text-[10px] mb-2 px-2 py-0.5'
              }`}
            >
              Outcome
            </span>
            <div
              className={`rounded-full border-2 flex items-center justify-center shadow-md ${
                compact ? 'w-9 h-9' : 'w-12 h-12'
              } ${
                anyFailed
                  ? 'border-red-500 bg-red-500/10 text-red-600 dark:text-red-400'
                  : 'border-emerald-500 bg-emerald-500/10 text-emerald-600 dark:text-emerald-400'
              }`}
            >
              {anyFailed ? (
                <AlertCircle className={compact ? 'w-4 h-4' : 'w-5 h-5'} />
              ) : (
                <Check className={compact ? 'w-4 h-4' : 'w-5 h-5'} />
              )}
            </div>
            <p
              className={`font-bold ${compact ? 'text-[10px] mt-1.5' : 'text-xs mt-2.5'} ${
                anyFailed ? 'text-red-600 dark:text-red-400' : 'text-emerald-600 dark:text-emerald-400'
              }`}
            >
              {anyFailed ? 'Attention' : 'Done'}
            </p>
            {!compact && (
              <p className="text-[10px] text-stone-400 mt-1">
                {allCompleted ? 'Completed' : 'Verified'}
              </p>
            )}
          </div>
        )}
      </div>
    </div>
  )
}
