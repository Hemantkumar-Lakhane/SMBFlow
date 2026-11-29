import React, { useState, useEffect, useRef, useCallback } from 'react'
import SenderAvatar from './SenderAvatar'
import StructuredEmailMessage from './StructuredEmailMessage'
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
  Archive,
  CheckSquare,
  Star,
  CornerUpRight,
  MoreHorizontal,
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
    <div className="h-full w-full min-h-0 flex flex-col justify-between p-2 sm:p-3 max-w-2xl lg:max-w-3xl mx-auto select-none overflow-hidden">
      {/* ── Top Deck Header Info ── */}
      <div className="w-full flex items-center justify-between shrink-0 mb-1.5 px-2">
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
      <div className="relative w-full flex-1 min-h-0 flex items-center justify-center my-auto">
        {/* Left Swipe Wing (Matching Reference Design) */}
        <div
          className={`hidden sm:flex absolute -left-6 lg:-left-12 z-30 transition-all pointer-events-none flex-col items-center justify-center p-2.5 lg:p-3.5 rounded-3xl border ${
            leftOpacity > 0.4
              ? 'bg-rose-500 text-white border-rose-600 shadow-lg scale-105'
              : 'bg-rose-50/90 dark:bg-rose-950/40 text-rose-600 dark:text-rose-400 border-rose-200/80 dark:border-rose-900/40 shadow-xs'
          }`}
          style={{ opacity: Math.max(0.65, leftOpacity) }}
        >
          <ArrowLeft className="w-3.5 h-3.5 mb-0.5 text-rose-500" />
          <Archive className="w-4 h-4 text-rose-600 dark:text-rose-400 mb-0.5" />
          <span className="text-xs font-bold text-rose-700 dark:text-rose-300">Archive</span>
          <span className="text-[10px] text-rose-500 dark:text-rose-400 font-medium whitespace-nowrap">(Swipe Left)</span>
        </div>

        {/* Right Swipe Wing (Matching Reference Design) */}
        <div
          className={`hidden sm:flex absolute -right-6 lg:-right-12 z-30 transition-all pointer-events-none flex-col items-center justify-center p-2.5 lg:p-3.5 rounded-3xl border ${
            rightOpacity > 0.4
              ? 'bg-emerald-500 text-white border-emerald-600 shadow-lg scale-105'
              : 'bg-emerald-50/90 dark:bg-emerald-950/40 text-emerald-600 dark:text-emerald-400 border-emerald-200/80 dark:border-emerald-900/40 shadow-xs'
          }`}
          style={{ opacity: Math.max(0.65, rightOpacity) }}
        >
          <ArrowRight className="w-3.5 h-3.5 mb-0.5 text-emerald-500" />
          <CheckSquare className="w-4 h-4 text-emerald-600 dark:text-emerald-400 mb-0.5" />
          <span className="text-xs font-bold text-emerald-700 dark:text-emerald-300">Mark as Read</span>
          <span className="text-[10px] text-emerald-500 dark:text-emerald-400 font-medium whitespace-nowrap">(Swipe Right)</span>
        </div>

        {/* ── Background Stacked Card 3 (Lowest) ── */}
        {thirdEmail && (
          <div
            className="absolute w-[92%] h-[90%] rounded-3xl bg-slate-100 dark:bg-[#0f172a] border border-slate-200/60 dark:border-[#1e293b] shadow-xs pointer-events-none"
            style={{
              transform: 'translateY(12px) scale(0.92) rotate(1deg)',
              zIndex: 10,
            }}
          />
        )}

        {/* ── Background Stacked Card 2 (Middle) ── */}
        {nextEmail && (
          <div
            className="absolute w-[96%] h-[95%] rounded-3xl bg-white dark:bg-[#131c2e] border border-slate-200/80 dark:border-[#202d42] shadow-sm pointer-events-none transition-transform"
            style={{
              transform: `translateY(${isDragging ? 4 : 6}px) scale(${isDragging ? 0.98 : 0.96}) rotate(-1deg)`,
              zIndex: 15,
            }}
          />
        )}

        {/* ── Active Main Review Card (Pixel-Perfect from Reference Image) ── */}
        <div
          ref={cardRef}
          onMouseDown={handleMouseDown}
          onTouchStart={handleTouchStart}
          className={`relative z-20 w-full max-w-[560px] bg-white dark:bg-[#151c2a] border border-slate-200/90 dark:border-[#233048] rounded-3xl p-4 sm:p-5 shadow-xl transition-shadow cursor-grab active:cursor-grabbing ${
            isDragging ? 'shadow-2xl ring-2 ring-blue-500/30' : ''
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
          {/* Card Top: Sender Avatar & Metadata + Top Action Icons */}
          <div className="flex items-start justify-between gap-3 mb-2.5">
            <div className="flex items-center gap-3 min-w-0">
              <SenderAvatar email={activeEmail} size="w-10 h-10 sm:w-11 sm:h-11" rounded="rounded-2xl" />
              <div className="min-w-0">
                <div className="text-xs sm:text-sm font-bold text-slate-900 dark:text-white truncate leading-tight">
                  {activeEmail.senderName || 'Sender'}
                </div>
                <div className="text-[11px] text-slate-400 font-mono truncate">
                  {activeEmail.senderEmail || 'inbound@domain.com'}
                </div>
              </div>
            </div>

            <div className="flex items-center gap-2.5 shrink-0 text-slate-400">
              <span className="text-[10px] sm:text-[11px] text-slate-500 dark:text-slate-400 font-medium">
                {activeEmail.receivedAt || 'Today, 10:51 AM'}
              </span>
              <div className="flex items-center gap-1 border-l border-slate-200 dark:border-[#233048] pl-2">
                <button
                  type="button"
                  onClick={() => toggleStar(activeEmail.id)}
                  className="p-1 hover:text-amber-500 transition-colors cursor-pointer"
                  title="Star email"
                >
                  <Star className="w-3.5 h-3.5" />
                </button>
                <button
                  type="button"
                  onClick={() => onDraftReply?.(activeEmail)}
                  className="p-1 hover:text-blue-500 transition-colors cursor-pointer"
                  title="Reply"
                >
                  <CornerUpRight className="w-3.5 h-3.5" />
                </button>
                <button
                  type="button"
                  onClick={() => setShowMoreActions(!showMoreActions)}
                  className="p-1 hover:text-slate-600 transition-colors cursor-pointer"
                  title="More actions"
                >
                  <MoreHorizontal className="w-3.5 h-3.5" />
                </button>
              </div>
            </div>
          </div>

          {/* Email Subject Title */}
          <h2 className="text-sm sm:text-base font-bold text-slate-900 dark:text-white tracking-tight leading-snug mb-2 line-clamp-2">
            {activeEmail.subject || '(No Subject)'}
          </h2>

          {/* Badges: Priority + Category */}
          <div className="flex items-center gap-2 flex-wrap mb-2.5">
            <span
              className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[11px] font-bold border ${
                isHighPriority
                  ? 'bg-rose-50 dark:bg-rose-950/80 text-rose-700 dark:text-rose-300 border-rose-200 dark:border-rose-800'
                  : 'bg-amber-50 dark:bg-amber-950/80 text-amber-700 dark:text-amber-300 border-amber-200 dark:border-amber-800'
              }`}
            >
              <Flame className="w-3 h-3 fill-current" />
              <span>{isHighPriority ? 'High Priority' : 'Medium Priority'}</span>
            </span>

            <span className={`inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-semibold border ${catBadge.color}`}>
              <catBadge.icon className="w-3 h-3" />
              <span>{catBadge.label}</span>
            </span>
          </div>

          {/* ── Section 1: AI Summary (Clean Box with Bullets) ── */}
          <div className="mb-2.5 rounded-2xl bg-indigo-50/50 dark:bg-[#192238] border border-indigo-100 dark:border-indigo-900/40 p-2.5 sm:p-3 no-drag">
            <div className="flex items-center gap-1.5 text-xs font-bold text-indigo-900 dark:text-indigo-300 mb-1.5">
              <FileText className="w-3.5 h-3.5 text-indigo-600 dark:text-indigo-400" />
              <span>Executive Summary</span>
            </div>
            <ul className="space-y-1 text-xs text-slate-700 dark:text-slate-300 leading-relaxed list-disc list-inside max-h-24 overflow-y-auto pr-1">
              {activeEmail.summaryBullets && activeEmail.summaryBullets.length > 0 ? (
                activeEmail.summaryBullets.map((bullet, idx) => (
                  <li key={idx}>{bullet}</li>
                ))
              ) : (
                <>
                  <li>Thread overview from {activeEmail.senderName}: "{activeEmail.subject}"</li>
                  <li>Classification: {activeEmail.priorityLabel || 'Standard review'}</li>
                  <li>Ready for review and decision.</li>
                </>
              )}
            </ul>
          </div>

          {/* ── Section 2: Suggested Reply (AI Draft) ── */}
          {activeEmail.isAutomated || activeEmail.noReplyNeeded ? (
            <div className="mb-3 rounded-2xl bg-slate-50 dark:bg-[#0f172a] border border-slate-200 dark:border-[#233048] p-2.5 no-drag flex items-center justify-between text-xs text-slate-500 dark:text-slate-400">
              <div className="flex items-center gap-2">
                <span className="w-2 h-2 rounded-full bg-slate-400 shrink-0" />
                <span className="leading-snug">Automated system email • No reply required</span>
              </div>
              <span className="text-[10px] px-2 py-0.5 rounded bg-slate-200/70 dark:bg-slate-800 text-slate-600 dark:text-slate-300 font-mono font-medium shrink-0">
                Notice
              </span>
            </div>
          ) : (
            <div className="mb-3 rounded-2xl bg-blue-50/40 dark:bg-[#131c2e] border border-blue-100 dark:border-blue-900/40 p-2.5 sm:p-3 no-drag relative">
              <div className="flex items-center justify-between mb-1.5">
                <div className="flex items-center gap-1.5 text-xs font-bold text-blue-900 dark:text-blue-300">
                  <Edit3 className="w-3.5 h-3.5 text-blue-600 dark:text-blue-400" />
                  <span>Suggested Reply (AI Draft)</span>
                </div>
                <button
                  type="button"
                  onClick={(e) => handleCopyDraft(activeEmail.draftReply, e)}
                  className="p-1 rounded-md text-slate-400 hover:text-slate-600 dark:hover:text-slate-200 hover:bg-slate-200/50 dark:hover:bg-slate-800 transition-colors cursor-pointer"
                  title="Copy draft"
                >
                  {copiedDraft ? (
                    <CheckCheck className="w-3.5 h-3.5 text-emerald-500" />
                  ) : (
                    <Copy className="w-3.5 h-3.5" />
                  )}
                </button>
              </div>

              <div className="text-xs text-slate-700 dark:text-slate-300 font-sans whitespace-pre-line leading-relaxed max-h-20 overflow-y-auto pr-1">
                {activeEmail.draftReply || `Hi ${activeEmail.senderName?.split(' ')[0] || 'there'},\n\nThanks for reaching out regarding "${activeEmail.subject}". I'm reviewing the details and will get back to you shortly.\n\nBest regards,\nTraffic`}
              </div>
            </div>
          )}

          {/* ── Card Bottom Action Buttons (Matching Reference Image) ── */}
          <div className="flex items-center gap-2 pt-2 border-t border-slate-100 dark:border-[#233048] no-drag">
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation()
                onDraftReply?.(activeEmail)
              }}
              className="flex-1 px-3 py-2 rounded-xl bg-blue-600 hover:bg-blue-500 text-white text-xs font-bold transition-all flex items-center justify-center gap-1.5 cursor-pointer shadow-xs hover:scale-[1.01]"
            >
              <Send className="w-3.5 h-3.5" />
              <span>Draft Reply</span>
            </button>

            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation()
                onOpenEmail?.(activeEmail)
              }}
              className="px-3 py-2 rounded-xl bg-white dark:bg-[#182234] hover:bg-slate-100 dark:hover:bg-[#233048] border border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-200 text-xs font-semibold transition-colors flex items-center justify-center gap-1.5 cursor-pointer shadow-2xs"
            >
              <ExternalLink className="w-3.5 h-3.5 text-slate-400" />
              <span>Open Email</span>
            </button>

            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation()
                triggerAction('right')
              }}
              className="px-3 py-2 rounded-xl bg-white dark:bg-[#182234] hover:bg-slate-100 dark:hover:bg-[#233048] border border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-200 text-xs font-semibold transition-colors flex items-center justify-center gap-1.5 cursor-pointer shadow-2xs"
            >
              <Check className="w-3.5 h-3.5 text-emerald-500" />
              <span>Mark as Read</span>
            </button>

            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation()
                setShowMoreActions(!showMoreActions)
              }}
              className="p-2 rounded-xl bg-white dark:bg-[#182234] hover:bg-slate-100 dark:hover:bg-[#233048] border border-slate-200 dark:border-slate-700 text-slate-500 transition-colors cursor-pointer"
            >
              <MoreHorizontal className="w-4 h-4" />
            </button>
          </div>
        </div>
      </div>

      {/* ── Bottom Tactile Controls Bar (Exact 5 Circles from Reference) ── */}
      <div className="w-full flex items-center justify-center gap-4 sm:gap-6 shrink-0 mt-1.5 sm:mt-2 pt-0.5">
        {/* Undo */}
        <div className="flex flex-col items-center gap-0.5">
          <button
            type="button"
            disabled={!canUndo}
            onClick={onUndo}
            className="w-10 h-10 sm:w-11 sm:h-11 rounded-full border border-slate-200 dark:border-[#233048] bg-white dark:bg-[#182234] hover:bg-slate-100 dark:hover:bg-[#233048] text-slate-600 dark:text-slate-300 disabled:opacity-30 disabled:cursor-not-allowed flex items-center justify-center transition-all shadow-xs active:scale-95 cursor-pointer"
            title="Undo last action (z)"
          >
            <RotateCcw className="w-3.5 h-3.5" />
          </button>
          <span className="text-[10px] font-semibold text-slate-500">Undo</span>
        </div>

        {/* Archive (Swipe Left) */}
        <div className="flex flex-col items-center gap-0.5">
          <button
            type="button"
            onClick={() => triggerAction('left')}
            className="w-11 h-11 sm:w-12 sm:h-12 rounded-full border border-rose-200 dark:border-rose-900 bg-rose-50 hover:bg-rose-100 dark:bg-rose-950/60 dark:hover:bg-rose-900/60 text-rose-600 dark:text-rose-400 flex items-center justify-center transition-all shadow-md active:scale-95 cursor-pointer hover:shadow-rose-500/20"
            title="Archive email (ArrowLeft)"
          >
            <Archive className="w-4 h-4 sm:w-5 sm:h-5" />
          </button>
          <span className="text-[10px] font-semibold text-slate-500">Archive</span>
        </div>

        {/* Prioritize / Star (Swipe Up) */}
        <div className="flex flex-col items-center gap-0.5">
          <button
            type="button"
            onClick={() => triggerAction('up')}
            className="w-10 h-10 sm:w-11 sm:h-11 rounded-full border border-indigo-200 dark:border-indigo-800 bg-indigo-50 hover:bg-indigo-100 dark:bg-indigo-950/60 dark:hover:bg-indigo-900/60 text-indigo-600 dark:text-indigo-400 flex items-center justify-center transition-all shadow-xs active:scale-95 cursor-pointer hover:shadow-indigo-500/20"
            title="Mark as Priority / Star (ArrowUp)"
          >
            <Star className="w-3.5 h-3.5" />
          </button>
          <span className="text-[10px] font-semibold text-slate-500">Prioritize</span>
        </div>

        {/* Mark as Read (Swipe Right) */}
        <div className="flex flex-col items-center gap-0.5">
          <button
            type="button"
            onClick={() => triggerAction('right')}
            className="w-11 h-11 sm:w-12 sm:h-12 rounded-full border border-emerald-200 dark:border-emerald-900 bg-emerald-50 hover:bg-emerald-100 dark:bg-emerald-950/60 dark:hover:bg-emerald-900/60 text-emerald-600 dark:text-emerald-400 flex items-center justify-center transition-all shadow-md active:scale-95 cursor-pointer hover:shadow-emerald-500/20"
            title="Mark email as read (ArrowRight)"
          >
            <Check className="w-4 h-4 sm:w-5 sm:h-5 stroke-[2.5]" />
          </button>
          <span className="text-[10px] font-semibold text-slate-500">Mark as Read</span>
        </div>

        {/* More Actions */}
        <div className="flex flex-col items-center gap-0.5 relative">
          <button
            type="button"
            onClick={() => setShowMoreActions(!showMoreActions)}
            className="w-10 h-10 sm:w-11 sm:h-11 rounded-full border border-slate-200 dark:border-[#233048] bg-white dark:bg-[#182234] hover:bg-slate-100 dark:hover:bg-[#233048] text-slate-600 dark:text-slate-300 flex items-center justify-center transition-all shadow-xs active:scale-95 cursor-pointer"
            title="More actions"
          >
            <MoreHorizontal className="w-4 h-4" />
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
