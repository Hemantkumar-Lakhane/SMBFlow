import React, { useState, useEffect, useRef, useCallback } from 'react'
import SenderAvatar from './SenderAvatar'
import {
  ArrowLeft,
  ArrowRight,
  RotateCcw,
  Check,
  X,
  Flame,
  Clock,
  Mail,
  Copy,
  CheckCheck,
  Edit3,
  ExternalLink,
  ChevronDown,
  ChevronUp,
  SlidersHorizontal,
  Bookmark,
  Send,
  Inbox,
  AlertTriangle,
  ShoppingBag,
  Briefcase,
  Layers,
  FileText,
} from 'lucide-react'

// Helper to get category icon and color
function getCategoryBadge(category, intent, subject = '') {
  const text = `${category || ''} ${intent || ''} ${subject || ''}`.toLowerCase()
  if (text.includes('order') || text.includes('shoe') || text.includes('purchase') || text.includes('transaction') || text.includes('receipt') || text.includes('invoice')) {
    return { label: 'Order / Transaction', icon: ShoppingBag, color: 'text-blue-700 dark:text-blue-300 bg-blue-50 dark:bg-blue-950/60 border-blue-200 dark:border-blue-800' }
  }
  if (text.includes('action') || text.includes('urgent') || text.includes('paused') || text.includes('risk') || text.includes('due')) {
    return { label: 'Action Required', icon: AlertTriangle, color: 'text-rose-700 dark:text-rose-300 bg-rose-50 dark:bg-rose-950/60 border-rose-200 dark:border-rose-800' }
  }
  if (text.includes('project') || text.includes('code') || text.includes('dev') || text.includes('api') || text.includes('work')) {
    return { label: 'Project & Engineering', icon: Briefcase, color: 'text-indigo-700 dark:text-indigo-300 bg-indigo-50 dark:bg-indigo-950/60 border-indigo-200 dark:border-indigo-800' }
  }
  return { label: 'General Inbound', icon: Mail, color: 'text-slate-700 dark:text-slate-300 bg-slate-50 dark:bg-[#182234] border-slate-200 dark:border-slate-700' }
}

export default function EmailReviewDeck({
  emails = [],
  onArchive,
  onMarkRead,
  onPrioritize,
  onUndo,
  onOpenEmail,
  onDraftReply,
  canUndo = false,
  currentIndex = 0,
  onIndexChange,
  onRefresh,
}) {
  const [dragOffset, setDragOffset] = useState({ x: 0, y: 0 })
  const [isDragging, setIsDragging] = useState(false)
  const [dragStart, setDragStart] = useState({ x: 0, y: 0 })
  const [animatingOut, setAnimatingOut] = useState(null) // 'left' | 'right' | 'up'
  const [summaryExpanded, setSummaryExpanded] = useState(true)
  const [copiedDraft, setCopiedDraft] = useState(false)
  const [showMoreActions, setShowMoreActions] = useState(false)
  const [expandedBody, setExpandedBody] = useState(false)

  const cardRef = useRef(null)
  const SWIPE_THRESHOLD = 90

  const activeEmail = emails[currentIndex] || null
  const nextEmail = emails[currentIndex + 1] || null
  const thirdEmail = emails[currentIndex + 2] || null

  const handleCopyDraft = (text, e) => {
    e?.stopPropagation()
    if (!text) return
    navigator.clipboard.writeText(text)
    setCopiedDraft(true)
    setTimeout(() => setCopiedDraft(false), 2000)
  }

  // ── Mouse Drag Handlers ─────────────────────────────────────────────────────
  const handleMouseDown = (e) => {
    // Avoid dragging when clicking inside interactive buttons or editable areas
    if (e.target.closest('button') || e.target.closest('input') || e.target.closest('textarea') || e.target.closest('.no-drag')) {
      return
    }
    setIsDragging(true)
    setDragStart({ x: e.clientX, y: e.clientY })
    setDragOffset({ x: 0, y: 0 })
  }

  const handleMouseMove = useCallback((e) => {
    if (!isDragging) return
    const dx = e.clientX - dragStart.x
    const dy = (e.clientY - dragStart.y) * 0.3
    setDragOffset({ x: dx, y: dy })
  }, [isDragging, dragStart])

  const handleMouseUp = useCallback(() => {
    if (!isDragging) return
    setIsDragging(false)

    if (dragOffset.x < -SWIPE_THRESHOLD) {
      triggerAction('left')
    } else if (dragOffset.x > SWIPE_THRESHOLD) {
      triggerAction('right')
    } else if (dragOffset.y < -SWIPE_THRESHOLD) {
      triggerAction('up')
    } else {
      // Spring back
      setDragOffset({ x: 0, y: 0 })
    }
  }, [isDragging, dragOffset])

  // ── Touch Drag Handlers ─────────────────────────────────────────────────────
  const handleTouchStart = (e) => {
    if (e.target.closest('button') || e.target.closest('input') || e.target.closest('textarea') || e.target.closest('.no-drag')) {
      return
    }
    const touch = e.touches[0]
    setIsDragging(true)
    setDragStart({ x: touch.clientX, y: touch.clientY })
    setDragOffset({ x: 0, y: 0 })
  }

  const handleTouchMove = useCallback((e) => {
    if (!isDragging) return
    const touch = e.touches[0]
    const dx = touch.clientX - dragStart.x
    const dy = (touch.clientY - dragStart.y) * 0.3
    setDragOffset({ x: dx, y: dy })
  }, [isDragging, dragStart])

  const handleTouchEnd = useCallback(() => {
    if (!isDragging) return
    setIsDragging(false)

    if (dragOffset.x < -SWIPE_THRESHOLD) {
      triggerAction('left')
    } else if (dragOffset.x > SWIPE_THRESHOLD) {
      triggerAction('right')
    } else if (dragOffset.y < -SWIPE_THRESHOLD) {
      triggerAction('up')
    } else {
      setDragOffset({ x: 0, y: 0 })
    }
  }, [isDragging, dragOffset])

  useEffect(() => {
    if (isDragging) {
      window.addEventListener('mousemove', handleMouseMove)
      window.addEventListener('mouseup', handleMouseUp)
      window.addEventListener('touchmove', handleTouchMove)
      window.addEventListener('touchend', handleTouchEnd)
    }
    return () => {
      window.removeEventListener('mousemove', handleMouseMove)
      window.removeEventListener('mouseup', handleMouseUp)
      window.removeEventListener('touchmove', handleTouchMove)
      window.removeEventListener('touchend', handleTouchEnd)
    }
  }, [isDragging, handleMouseMove, handleMouseUp, handleTouchMove, handleTouchEnd])

  // ── Action Trigger Helper ──────────────────────────────────────────────────
  const triggerAction = (direction) => {
    if (!activeEmail) return
    setAnimatingOut(direction)

    setTimeout(() => {
      if (direction === 'left') {
        onArchive?.(activeEmail)
      } else if (direction === 'right') {
        onMarkRead?.(activeEmail)
      } else if (direction === 'up') {
        onPrioritize?.(activeEmail)
      }

      setAnimatingOut(null)
      setDragOffset({ x: 0, y: 0 })
    }, 240)
  }

  // ── Keyboard Shortcuts ─────────────────────────────────────────────────────
  useEffect(() => {
    const handleKeyDown = (e) => {
      if (e.target.tagName === 'INPUT' || e.target.tagName === 'TEXTAREA') return

      if (e.key === 'ArrowLeft') {
        e.preventDefault()
        triggerAction('left')
      } else if (e.key === 'ArrowRight') {
        e.preventDefault()
        triggerAction('right')
      } else if (e.key === 'ArrowUp') {
        e.preventDefault()
        triggerAction('up')
      } else if (e.key.toLowerCase() === 'z' && (e.ctrlKey || e.metaKey || !e.shiftKey)) {
        if (canUndo) {
          e.preventDefault()
          onUndo?.()
        }
      } else if (e.key.toLowerCase() === 'd') {
        if (activeEmail) {
          e.preventDefault()
          onDraftReply?.(activeEmail)
        }
      } else if (e.key.toLowerCase() === 'o' || e.key === ' ') {
        if (activeEmail) {
          e.preventDefault()
          onOpenEmail?.(activeEmail)
        }
      }
    }

    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [activeEmail, canUndo, onUndo, onDraftReply, onOpenEmail])

  // ── Empty State: All Reviewed ──────────────────────────────────────────────
  if (!activeEmail || emails.length === 0) {
    return (
      <div className="flex-1 flex flex-col items-center justify-center p-8 text-center min-h-[460px]">
        <div className="w-16 h-16 rounded-3xl bg-emerald-50 dark:bg-emerald-950/60 border border-emerald-200 dark:border-emerald-800 text-emerald-600 dark:text-emerald-400 flex items-center justify-center mb-4 shadow-sm animate-bounce">
          <CheckCheck className="w-8 h-8" />
        </div>
        <h3 className="text-xl font-bold text-slate-900 dark:text-white mb-2">
          Inbox Zero — All Caught Up!
        </h3>
        <p className="text-xs text-slate-500 dark:text-slate-400 max-w-sm mb-6 leading-relaxed">
          Every email in your review queue has been processed with AI triage. You can scan for new messages or undo recent actions.
        </p>
        <div className="flex items-center gap-3 flex-wrap justify-center">
          {canUndo && (
            <button
              type="button"
              onClick={onUndo}
              className="px-4 py-2 rounded-xl border border-slate-200 dark:border-[#233048] bg-white dark:bg-[#182234] text-xs font-semibold text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-[#233048] shadow-2xs flex items-center gap-1.5 cursor-pointer transition-all"
            >
              <RotateCcw className="w-3.5 h-3.5" />
              <span>Undo Last Action</span>
            </button>
          )}
          <button
            type="button"
            onClick={onRefresh}
            className="px-4 py-2 rounded-xl bg-blue-600 hover:bg-blue-500 text-white text-xs font-bold shadow-xs flex items-center gap-1.5 cursor-pointer transition-all"
          >
            <RotateCcw className="w-3.5 h-3.5" />
            <span>Scan Inbox Now</span>
          </button>
        </div>
      </div>
    )
  }

  // Calculate dynamic rotation and indicator opacities based on drag
  const rotationDeg = dragOffset.x * 0.06
  const leftOpacity = Math.min(1, Math.max(0, -dragOffset.x / SWIPE_THRESHOLD))
  const rightOpacity = Math.min(1, Math.max(0, dragOffset.x / SWIPE_THRESHOLD))

  const catBadge = getCategoryBadge(activeEmail.category, activeEmail.intent, activeEmail.subject)
  const isHighPriority = activeEmail.priority === 'urgent' || activeEmail.priority === 'high'

  return (
    <div className="flex-1 flex flex-col items-center justify-between p-2 sm:p-4 max-w-3xl mx-auto w-full select-none">
      {/* ── Top Deck Header Info ── */}
      <div className="w-full flex items-center justify-between mb-3 px-2">
        <div className="flex items-center gap-2">
          <span className="w-2 h-2 rounded-full bg-indigo-500 inline-block animate-pulse" />
          <span className="text-xs font-bold text-slate-800 dark:text-slate-200">AI Review Mode</span>
          <span className="text-[11px] text-slate-400 font-mono">• {emails.length} in queue</span>
        </div>

        <div className="flex items-center gap-1.5 text-xs text-slate-500 font-mono">
          <span>{currentIndex + 1} of {emails.length}</span>
          <div className="flex items-center gap-0.5 ml-2">
            <button
              type="button"
              disabled={currentIndex === 0}
              onClick={() => onIndexChange?.(currentIndex - 1)}
              className="p-1 rounded-md hover:bg-slate-100 dark:hover:bg-[#182234] disabled:opacity-30 cursor-pointer"
              title="Previous email"
            >
              <ArrowLeft className="w-3 h-3" />
            </button>
            <button
              type="button"
              disabled={currentIndex >= emails.length - 1}
              onClick={() => onIndexChange?.(currentIndex + 1)}
              className="p-1 rounded-md hover:bg-slate-100 dark:hover:bg-[#182234] disabled:opacity-30 cursor-pointer"
              title="Next email"
            >
              <ArrowRight className="w-3 h-3" />
            </button>
          </div>
        </div>
      </div>

      {/* ── Interactive Card Deck Area ── */}
      <div className="relative w-full flex items-center justify-center my-auto min-h-[500px]">
        {/* Left Swipe Indicator Capsule */}
        <div
          className={`absolute -left-2 sm:-left-4 z-30 transition-all pointer-events-none flex items-center gap-1.5 px-3 py-1.5 rounded-xl border ${
            leftOpacity > 0.4
              ? 'bg-rose-500 text-white border-rose-600 shadow-md scale-105'
              : 'bg-rose-50 dark:bg-rose-950/60 text-rose-600 dark:text-rose-400 border-rose-200 dark:border-rose-900/40'
          }`}
          style={{ opacity: Math.max(0.2, leftOpacity) }}
        >
          <ArrowLeft className="w-4 h-4" />
          <span className="text-xs font-bold">Archive</span>
        </div>

        {/* Right Swipe Indicator Capsule */}
        <div
          className={`absolute -right-2 sm:-right-4 z-30 transition-all pointer-events-none flex items-center gap-1.5 px-3 py-1.5 rounded-xl border ${
            rightOpacity > 0.4
              ? 'bg-emerald-500 text-white border-emerald-600 shadow-md scale-105'
              : 'bg-emerald-50 dark:bg-emerald-950/60 text-emerald-600 dark:text-emerald-400 border-emerald-200 dark:border-emerald-900/40'
          }`}
          style={{ opacity: Math.max(0.2, rightOpacity) }}
        >
          <span className="text-xs font-bold">Mark Read</span>
          <ArrowRight className="w-4 h-4" />
        </div>

        {/* ── Background Stacked Card 3 (Lowest) ── */}
        {thirdEmail && (
          <div
            className="absolute w-[92%] h-[90%] rounded-3xl bg-slate-100 dark:bg-[#0f172a] border border-slate-200/60 dark:border-[#1e293b] shadow-xs pointer-events-none"
            style={{
              transform: 'translateY(16px) scale(0.92) rotate(1deg)',
              zIndex: 10,
            }}
          />
        )}

        {/* ── Background Stacked Card 2 (Middle) ── */}
        {nextEmail && (
          <div
            className="absolute w-[96%] h-[95%] rounded-3xl bg-white dark:bg-[#131c2e] border border-slate-200/80 dark:border-[#202d42] shadow-sm pointer-events-none transition-transform"
            style={{
              transform: `translateY(${isDragging ? 6 : 8}px) scale(${isDragging ? 0.98 : 0.96}) rotate(-1deg)`,
              zIndex: 15,
            }}
          />
        )}

        {/* ── Active Main Review Card ── */}
        <div
          ref={cardRef}
          onMouseDown={handleMouseDown}
          onTouchStart={handleTouchStart}
          className={`relative z-20 w-full max-w-[580px] bg-white dark:bg-[#151c2a] border border-slate-200 dark:border-[#233048] rounded-3xl p-5 sm:p-6 shadow-xl transition-shadow cursor-grab active:cursor-grabbing ${
            isDragging ? 'shadow-2xl ring-2 ring-indigo-500/30' : ''
          }`}
          style={{
            transform: animatingOut === 'left'
              ? 'translateX(-130%) rotate(-18deg)'
              : animatingOut === 'right'
              ? 'translateX(130%) rotate(18deg)'
              : animatingOut === 'up'
              ? 'translateY(-130%) scale(0.85)'
              : `translate3d(${dragOffset.x}px, ${dragOffset.y}px, 0) rotate(${rotationDeg}deg)`,
            transition: isDragging ? 'none' : 'transform 0.28s cubic-bezier(0.16, 1, 0.3, 1)',
          }}
        >
          {/* Card Top: Sender Avatar & Metadata */}
          <div className="flex items-center justify-between gap-3 mb-4">
            <div className="flex items-center gap-3">
              <SenderAvatar email={activeEmail} size="w-11 h-11" rounded="rounded-2xl" />
              <div className="overflow-hidden">
                <div className="text-sm font-bold text-slate-900 dark:text-white truncate">
                  {activeEmail.senderName || 'Sender'}
                </div>
                <div className="text-[11px] text-slate-400 font-mono truncate">
                  {activeEmail.senderEmail || 'inbound@domain.com'}
                </div>
              </div>
            </div>

            <div className="text-right shrink-0">
              <span className="text-xs font-semibold text-slate-500 dark:text-slate-400">
                {activeEmail.receivedAt || 'Today, 13:50'}
              </span>
            </div>
          </div>

          {/* Email Subject Title */}
          <h2 className="text-base sm:text-lg font-bold text-slate-900 dark:text-white tracking-tight leading-snug mb-3">
            {activeEmail.subject || '(No Subject)'}
          </h2>

          {/* Badges: Priority + Category */}
          <div className="flex items-center gap-2 flex-wrap mb-4">
            <span
              className={`inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-bold border ${
                isHighPriority
                  ? 'bg-rose-50 dark:bg-rose-950/80 text-rose-700 dark:text-rose-300 border-rose-200 dark:border-rose-800'
                  : 'bg-amber-50 dark:bg-amber-950/80 text-amber-700 dark:text-amber-300 border-amber-200 dark:border-amber-800'
              }`}
            >
              <Flame className="w-3.5 h-3.5 fill-current" />
              <span>{isHighPriority ? 'High Priority' : 'Medium Priority'}</span>
            </span>

            <span className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-xs font-semibold border ${catBadge.color}`}>
              <catBadge.icon className="w-3 h-3" />
              <span>{catBadge.label}</span>
            </span>
          </div>

          {/* ── Email Message Body with "Read Full Email" Toggle ── */}
          <div className="mb-4 text-xs text-slate-700 dark:text-slate-300 bg-slate-50 dark:bg-[#0f172a] p-3.5 rounded-2xl border border-slate-200/80 dark:border-[#233048] no-drag">
            <div className="flex items-center justify-between mb-1.5">
              <span className="font-semibold text-slate-500 text-[11px] uppercase tracking-wider">Email Message</span>
              <button
                type="button"
                onClick={() => setExpandedBody(prev => !prev)}
                className="text-[11px] text-blue-600 dark:text-blue-400 font-semibold hover:underline flex items-center gap-0.5 cursor-pointer"
              >
                <span>{expandedBody ? 'Show less' : 'Read full email'}</span>
                {expandedBody ? <ChevronUp className="w-3 h-3" /> : <ChevronDown className="w-3 h-3" />}
              </button>
            </div>
            <p className={`leading-relaxed whitespace-pre-line font-sans ${expandedBody ? 'max-h-60 overflow-y-auto pr-1' : 'line-clamp-3'}`}>
              {activeEmail.body || '(No preview content available)'}
            </p>
          </div>

          {/* ── AI Summary Box ── */}
          <div className="mb-4 rounded-2xl bg-indigo-50/40 dark:bg-[#192238] border border-indigo-100 dark:border-indigo-900/40 overflow-hidden no-drag">
            <button
              type="button"
              onClick={() => setSummaryExpanded(!summaryExpanded)}
              className="w-full flex items-center justify-between p-3 text-left hover:bg-indigo-50/60 dark:hover:bg-[#1c2740] transition-colors cursor-pointer"
            >
              <div className="flex items-center gap-2">
                <FileText className="w-4 h-4 text-indigo-600 dark:text-indigo-400" />
                <span className="text-xs font-bold text-slate-900 dark:text-white">Summary & Action Points</span>
              </div>
              {summaryExpanded ? (
                <ChevronUp className="w-3.5 h-3.5 text-slate-400" />
              ) : (
                <ChevronDown className="w-3.5 h-3.5 text-slate-400" />
              )}
            </button>

            {summaryExpanded && (
              <div className="px-3.5 pb-3.5 pt-0.5 text-xs text-slate-700 dark:text-slate-300 leading-relaxed border-t border-indigo-100/60 dark:border-indigo-900/30">
                {activeEmail.summaryBullets && activeEmail.summaryBullets.length > 0 ? (
                  <ul className="space-y-1 mt-1 list-disc list-inside">
                    {activeEmail.summaryBullets.map((bullet, idx) => (
                      <li key={idx} className="leading-relaxed">{bullet}</li>
                    ))}
                  </ul>
                ) : activeEmail.keyInsight ? (
                  <p className="mt-1">{activeEmail.keyInsight}</p>
                ) : (
                  <ul className="space-y-1 mt-1 list-disc list-inside">
                    <li>Thread from {activeEmail.senderName} regarding "{activeEmail.subject}".</li>
                    <li>Automated classification assigned to {catBadge.label}.</li>
                    <li>Priority scored as {activeEmail.priorityLabel || 'Standard review'}.</li>
                  </ul>
                )}
              </div>
            )}
          </div>

          {/* ── Suggested Reply vs Automated Notification Box ── */}
          {activeEmail.isAutomated || activeEmail.noReplyNeeded ? (
            <div className="mb-4 rounded-2xl bg-slate-50 dark:bg-[#0f172a] border border-slate-200 dark:border-[#233048] p-3 no-drag flex items-center justify-between text-xs text-slate-500 dark:text-slate-400">
              <div className="flex items-center gap-2">
                <span className="w-2 h-2 rounded-full bg-slate-400 shrink-0" />
                <span className="leading-snug">Automated system email • No reply required</span>
              </div>
              <span className="text-[10px] px-2 py-0.5 rounded bg-slate-200/70 dark:bg-slate-800 text-slate-600 dark:text-slate-300 font-mono font-medium shrink-0">
                Notice
              </span>
            </div>
          ) : activeEmail.draftReply ? (
            <div className="mb-4 rounded-2xl bg-slate-50 dark:bg-[#0f172a] border border-slate-200 dark:border-[#233048] p-3.5 no-drag relative">
              <div className="flex items-center justify-between mb-2">
                <div className="flex items-center gap-1.5 text-xs font-bold text-slate-800 dark:text-slate-200">
                  <span className="w-1.5 h-1.5 rounded-full bg-blue-500" />
                  <span>Suggested Reply (AI Draft)</span>
                </div>
                <button
                  type="button"
                  onClick={(e) => handleCopyDraft(activeEmail.draftReply, e)}
                  className="p-1 rounded-md text-slate-400 hover:text-slate-600 dark:hover:text-slate-200 hover:bg-slate-200/50 dark:hover:bg-slate-800 transition-colors cursor-pointer"
                  title="Copy draft to clipboard"
                >
                  {copiedDraft ? (
                    <CheckCheck className="w-3.5 h-3.5 text-emerald-500" />
                  ) : (
                    <Copy className="w-3.5 h-3.5" />
                  )}
                </button>
              </div>

              <div className="text-xs text-slate-600 dark:text-slate-300 font-sans whitespace-pre-line leading-relaxed max-h-36 overflow-y-auto pr-1">
                {activeEmail.draftReply}
              </div>
            </div>
          ) : null}

          {/* Quick Action Buttons on Card */}
          <div className="flex items-center justify-between gap-2 pt-2 border-t border-slate-100 dark:border-[#233048] no-drag">
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation()
                onDraftReply?.(activeEmail)
              }}
              className="flex-1 px-3 py-2 rounded-xl bg-blue-50 hover:bg-blue-100 dark:bg-blue-950/60 dark:hover:bg-blue-900/60 border border-blue-200 dark:border-blue-800 text-blue-700 dark:text-blue-300 text-xs font-bold transition-colors flex items-center justify-center gap-1.5 cursor-pointer shadow-2xs"
            >
              <Edit3 className="w-3.5 h-3.5" />
              <span>{activeEmail.isAutomated || activeEmail.noReplyNeeded ? 'Compose Note' : 'Draft Reply'}</span>
            </button>

            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation()
                onOpenEmail?.(activeEmail)
              }}
              className="flex-1 px-3 py-2 rounded-xl bg-slate-100 hover:bg-slate-200 dark:bg-[#182234] dark:hover:bg-[#233048] border border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-200 text-xs font-semibold transition-colors flex items-center justify-center gap-1.5 cursor-pointer shadow-2xs"
            >
              <ExternalLink className="w-3.5 h-3.5 text-slate-400" />
              <span>Open Email</span>
            </button>
          </div>
        </div>
      </div>

      {/* ── Bottom Tactile Controls Bar (Matching Inspiration UI) ── */}
      <div className="w-full flex items-center justify-center gap-4 sm:gap-6 mt-4 pt-2">
        {/* Undo */}
        <div className="flex flex-col items-center gap-1">
          <button
            type="button"
            disabled={!canUndo}
            onClick={onUndo}
            className="w-12 h-12 rounded-full border border-slate-200 dark:border-[#233048] bg-white dark:bg-[#182234] hover:bg-slate-100 dark:hover:bg-[#233048] text-slate-600 dark:text-slate-300 disabled:opacity-30 disabled:cursor-not-allowed flex items-center justify-center transition-all shadow-xs active:scale-95 cursor-pointer"
            title="Undo last action (z)"
          >
            <RotateCcw className="w-5 h-5" />
          </button>
          <span className="text-[10px] font-semibold text-slate-500">Undo</span>
        </div>

        {/* Archive (Swipe Left) */}
        <div className="flex flex-col items-center gap-1">
          <button
            type="button"
            onClick={() => triggerAction('left')}
            className="w-14 h-14 rounded-full border border-rose-200 dark:border-rose-900 bg-rose-50 hover:bg-rose-100 dark:bg-rose-950/60 dark:hover:bg-rose-900/60 text-rose-600 dark:text-rose-400 flex items-center justify-center transition-all shadow-md active:scale-95 cursor-pointer hover:shadow-rose-500/20"
            title="Archive email (ArrowLeft)"
          >
            <X className="w-6 h-6 stroke-[2.5]" />
          </button>
          <span className="text-[10px] font-semibold text-slate-500">Archive</span>
        </div>

        {/* Prioritize / Star (Swipe Up) */}
        <div className="flex flex-col items-center gap-1">
          <button
            type="button"
            onClick={() => triggerAction('up')}
            className="w-12 h-12 rounded-full border border-indigo-200 dark:border-indigo-800 bg-indigo-50 hover:bg-indigo-100 dark:bg-indigo-950/60 dark:hover:bg-indigo-900/60 text-indigo-600 dark:text-indigo-400 flex items-center justify-center transition-all shadow-xs active:scale-95 cursor-pointer hover:shadow-indigo-500/20"
            title="Mark as Priority / Star (ArrowUp)"
          >
            <Bookmark className="w-5 h-5 fill-current" />
          </button>
          <span className="text-[10px] font-semibold text-slate-500">Prioritize</span>
        </div>

        {/* Mark as Read (Swipe Right) */}
        <div className="flex flex-col items-center gap-1">
          <button
            type="button"
            onClick={() => triggerAction('right')}
            className="w-14 h-14 rounded-full border border-emerald-200 dark:border-emerald-900 bg-emerald-50 hover:bg-emerald-100 dark:bg-emerald-950/60 dark:hover:bg-emerald-900/60 text-emerald-600 dark:text-emerald-400 flex items-center justify-center transition-all shadow-md active:scale-95 cursor-pointer hover:shadow-emerald-500/20"
            title="Mark email as read (ArrowRight)"
          >
            <Check className="w-6 h-6 stroke-[2.5]" />
          </button>
          <span className="text-[10px] font-semibold text-slate-500">Mark as Read</span>
        </div>

        {/* More Actions */}
        <div className="flex flex-col items-center gap-1 relative">
          <button
            type="button"
            onClick={() => setShowMoreActions(!showMoreActions)}
            className="w-12 h-12 rounded-full border border-slate-200 dark:border-[#233048] bg-white dark:bg-[#182234] hover:bg-slate-100 dark:hover:bg-[#233048] text-slate-600 dark:text-slate-300 flex items-center justify-center transition-all shadow-xs active:scale-95 cursor-pointer"
            title="More actions"
          >
            <SlidersHorizontal className="w-5 h-5" />
          </button>
          <span className="text-[10px] font-semibold text-slate-500">More</span>

          {showMoreActions && (
            <div className="absolute bottom-16 right-0 w-44 rounded-2xl bg-white dark:bg-[#151c2a] border border-slate-200 dark:border-[#233048] shadow-xl p-1.5 z-40 animate-in fade-in zoom-in-95">
              <button
                type="button"
                onClick={() => {
                  onDraftReply?.(activeEmail)
                  setShowMoreActions(false)
                }}
                className="w-full text-left px-3 py-2 rounded-xl text-xs font-medium text-slate-700 dark:text-slate-200 hover:bg-slate-100 dark:hover:bg-[#182234] flex items-center gap-2 cursor-pointer"
              >
                <Edit3 className="w-3.5 h-3.5 text-blue-500" />
                <span>Edit AI Draft</span>
              </button>
              <button
                type="button"
                onClick={() => {
                  onOpenEmail?.(activeEmail)
                  setShowMoreActions(false)
                }}
                className="w-full text-left px-3 py-2 rounded-xl text-xs font-medium text-slate-700 dark:text-slate-200 hover:bg-slate-100 dark:hover:bg-[#182234] flex items-center gap-2 cursor-pointer"
              >
                <ExternalLink className="w-3.5 h-3.5 text-indigo-500" />
                <span>View Full Email</span>
              </button>
              <button
                type="button"
                onClick={() => {
                  handleCopyDraft(activeEmail.draftReply)
                  setShowMoreActions(false)
                }}
                className="w-full text-left px-3 py-2 rounded-xl text-xs font-medium text-slate-700 dark:text-slate-200 hover:bg-slate-100 dark:hover:bg-[#182234] flex items-center gap-2 cursor-pointer"
              >
                <Copy className="w-3.5 h-3.5 text-emerald-500" />
                <span>Copy Summary</span>
              </button>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
