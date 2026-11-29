/**
 * WorkflowStepTimeline
 * Mathematically centered horizontal pipeline progress line with vibrant purple nodes,
 * glowing halos, and bottom-right checkmark badges (matching user reference design).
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

  // Calculate completed count for progress line fill
  const completedCount = steps.filter(
    (s) => s.status === 'completed' || s.status === 'success'
  ).length
  const totalItems = steps.length + (showOutcome ? 1 : 0)
  const progressRatio = totalItems > 1 ? Math.min(1, Math.max(0, completedCount / (totalItems - 1))) : 1

  return (
    <div className={`w-full overflow-x-auto ${className}`}>
      <div
        className={`relative ${
          compact ? 'min-w-[440px] py-2 px-3' : 'min-w-[660px] py-4 px-6'
        }`}
      >
        {/* ── 1. Top Step Indicator Badges (Step 1, Step 2...) ── */}
        <div className="flex items-center justify-between mb-2.5">
          {steps.map((step, idx) => {
            const stepId = step.id || `step_${idx}`
            const isSelected = selectedStepId != null && selectedStepId === stepId
            return (
              <div
                key={`label-${stepId}`}
                className={`flex justify-center text-center ${
                  compact ? 'w-10' : 'w-14'
                }`}
              >
                <span
                  className={`font-mono font-semibold transition-colors rounded-md ${
                    compact ? 'text-[9px] px-1 py-0.5' : 'text-[10px] px-2 py-0.5'
                  } ${
                    isSelected
                      ? 'bg-purple-100 text-purple-900 dark:bg-purple-900/40 dark:text-purple-300'
                      : 'bg-stone-100 text-stone-500 dark:bg-[#182234] dark:text-slate-400'
                  }`}
                >
                  {step.stepLabel || `Step ${idx + 1}`}
                </span>
              </div>
            )
          })}

          {showOutcome && (
            <div className={`flex justify-center text-center ${compact ? 'w-10' : 'w-14'}`}>
              <span
                className={`font-mono font-semibold rounded-md bg-stone-100 text-stone-500 dark:bg-[#182234] dark:text-slate-400 ${
                  compact ? 'text-[9px] px-1 py-0.5' : 'text-[10px] px-2 py-0.5'
                }`}
              >
                Outcome
              </span>
            </div>
          )}
        </div>

        {/* ── 2. The Beads Row with Perfectly Centered Horizontal Track ── */}
        <div className="relative flex items-center justify-between">
          {/* Background Grey Track Line (Centered at top-1/2 -translate-y-1/2) */}
          <div
            className="absolute top-1/2 -translate-y-1/2 left-5 right-5 h-[3px] bg-slate-200 dark:bg-[#1e293b] rounded-full pointer-events-none z-0"
          />

          {/* Filled Vibrant Purple Progress Line */}
          <div
            className="absolute top-1/2 -translate-y-1/2 left-5 h-[3px] bg-gradient-to-r from-purple-600 via-purple-600 to-indigo-600 rounded-full pointer-events-none z-0 transition-all duration-500 ease-out shadow-[0_0_8px_rgba(147,51,234,0.5)]"
            style={{ width: `calc(${progressRatio * 100}% - 40px)` }}
          />

          {/* Circular Nodes */}
          {steps.map((step, idx) => {
            const stepId = step.id || `step_${idx}`
            const isSelected = selectedStepId != null && selectedStepId === stepId
            const isRunning = step.status === 'running' || step.status === 'active'
            const isCompleted = step.status === 'completed' || step.status === 'success' || (!isRunning && !step.status)
            const isFailed = step.status === 'failed' || step.status === 'error'
            const isClickable = typeof onSelectStep === 'function'

            return (
              <div
                key={`bead-${stepId}`}
                onClick={isClickable ? () => onSelectStep(step, idx) : undefined}
                className={`relative z-10 flex items-center justify-center shrink-0 ${
                  compact ? 'w-10 h-10' : 'w-14 h-14'
                } ${isClickable ? 'cursor-pointer group' : 'cursor-default'}`}
              >
                {/* Node Circle */}
                <div
                  className={`rounded-full flex items-center justify-center transition-all duration-200 bg-white dark:bg-[#0f172a] shadow-md ${
                    compact ? 'w-9 h-9' : 'w-12 h-12'
                  } ${isClickable ? 'group-hover:scale-105' : ''} ${
                    isFailed
                      ? 'border-2.5 border-red-500 shadow-red-500/20'
                      : isRunning
                      ? 'border-2.5 border-purple-600 ring-4 ring-purple-500/30 animate-pulse'
                      : isCompleted
                      ? 'border-2.5 border-purple-600 dark:border-purple-500 shadow-purple-500/20'
                      : isSelected
                      ? 'border-2.5 border-purple-600 ring-4 ring-purple-500/20'
                      : 'border-2 border-slate-300 dark:border-slate-700'
                  }`}
                  style={{
                    borderWidth: '2.5px',
                  }}
                >
                  {isRunning ? (
                    <Loader2 className={`${compact ? 'w-3.5 h-3.5' : 'w-5 h-5'} text-purple-600 animate-spin`} />
                  ) : isFailed ? (
                    <AlertCircle className={`${compact ? 'w-3.5 h-3.5' : 'w-5 h-5'} text-red-500`} />
                  ) : (
                    <ToolLogo
                      name={step.tool || step.brand || step.agent || 'webhook'}
                      className={compact ? 'w-4 h-4' : 'w-5 h-5'}
                    />
                  )}
                </div>

                {/* Bottom-right Small Checkmark Badge */}
                {isCompleted && !isFailed && !isRunning && (
                  <div
                    className={`absolute -bottom-0.5 -right-0.5 rounded-full bg-purple-600 dark:bg-purple-500 text-white flex items-center justify-center shadow-xs border-2 border-white dark:border-[#0f172a] ${
                      compact ? 'w-3.5 h-3.5' : 'w-4 h-4'
                    }`}
                  >
                    <Check className={`${compact ? 'w-2 h-2' : 'w-2.5 h-2.5'} stroke-[3.5]`} />
                  </div>
                )}
              </div>
            )
          })}

          {/* Outcome Node */}
          {showOutcome && (
            <div
              className={`relative z-10 flex items-center justify-center shrink-0 ${
                compact ? 'w-10 h-10' : 'w-14 h-14'
              }`}
            >
              <div
                className={`rounded-full flex items-center justify-center transition-all duration-200 bg-white dark:bg-[#0f172a] shadow-md ${
                  compact ? 'w-9 h-9' : 'w-12 h-12'
                } ${
                  anyFailed
                    ? 'border-2.5 border-red-500 bg-red-50/20 text-red-600'
                    : allCompleted
                    ? 'border-2.5 border-emerald-500 bg-emerald-50/20 text-emerald-600 ring-4 ring-emerald-500/20'
                    : 'border-2 border-slate-300 dark:border-slate-700 text-slate-400'
                }`}
                style={{ borderWidth: '2.5px' }}
              >
                {anyFailed ? (
                  <AlertCircle className={compact ? 'w-4 h-4' : 'w-5 h-5'} />
                ) : (
                  <Check className={compact ? 'w-4 h-4' : 'w-5 h-5 text-emerald-500 stroke-[2.5]'} />
                )}
              </div>
            </div>
          )}
        </div>

        {/* ── 3. Bottom Titles & Subtitles Row ── */}
        <div className="flex items-start justify-between mt-2.5">
          {steps.map((step, idx) => {
            const stepId = step.id || `step_${idx}`
            const isCompleted = step.status === 'completed' || step.status === 'success'
            const isRunning = step.status === 'running' || step.status === 'active'

            return (
              <div
                key={`desc-${stepId}`}
                className={`flex flex-col items-center text-center ${
                  compact ? 'w-16 -mx-3' : 'w-28 -mx-4'
                }`}
                title={step.fullTitle || step.title || step.label}
              >
                <p
                  className={`font-bold text-slate-900 dark:text-white leading-tight ${
                    compact ? 'text-[9px] line-clamp-1' : 'text-xs line-clamp-2'
                  }`}
                >
                  {step.title || step.label || step.name}
                </p>
                {!compact && (
                  <p className="text-[10px] text-slate-500 dark:text-slate-400 mt-0.5 leading-snug line-clamp-2">
                    {isRunning
                      ? 'Running...'
                      : isCompleted
                      ? 'Completed'
                      : step.subtitle || step.desc || 'Verified'}
                  </p>
                )}
              </div>
            )
          })}

          {showOutcome && (
            <div
              className={`flex flex-col items-center text-center ${
                compact ? 'w-16 -mx-3' : 'w-24 -mx-5'
              }`}
            >
              <p
                className={`font-bold ${compact ? 'text-[9px]' : 'text-xs'} ${
                  anyFailed ? 'text-red-600 dark:text-red-400' : 'text-emerald-600 dark:text-emerald-400'
                }`}
              >
                {anyFailed ? 'Attention' : 'Done'}
              </p>
              {!compact && (
                <p className="text-[10px] text-slate-400 mt-0.5">
                  {allCompleted ? 'Completed' : 'Verified'}
                </p>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
