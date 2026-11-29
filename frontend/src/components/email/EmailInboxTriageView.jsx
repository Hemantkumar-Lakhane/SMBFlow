import React, { useState, useMemo, useEffect, useCallback } from 'react'
import {
  Inbox,
  Flame,
  GitBranch,
  Settings,
  Sparkles,
  LayoutGrid,
  FileText,
  BarChart3,
  Tag,
  Plus,
  RotateCcw,
  Search,
  CheckCircle2,
  SlidersHorizontal,
  Mail,
  Send,
  AlertTriangle,
  ShoppingBag,
  Briefcase,
  ChevronRight,
  ExternalLink,
  Layers,
  ArrowRight,
  RefreshCw,
  Folder,
} from 'lucide-react'
import EmailReviewDeck from './EmailReviewDeck'
import EmailListView from './EmailListView'
import EmailDetailModal from './EmailDetailModal'
import EmailDraftModal from './EmailDraftModal'
import { useAuth } from '../../contexts/AuthContext'

export default function EmailInboxTriageView({
  initialEmails = [],
  connectedEmail = '',
  onScanInbox,
  scanning = false,
  onNavigateToActionCenter,
}) {
  const { api } = useAuth()
  const [emails, setEmails] = useState(initialEmails)
  const [activeFilter, setActiveFilter] = useState('inbox') // 'inbox' | 'priority' | 'action' | 'project' | 'updates' | 'promotions'
  const [listTab, setListTab] = useState('all') // 'all' | 'priority' | 'unread'
  const [searchQuery, setSearchQuery] = useState('')
  const [currentIndex, setCurrentIndex] = useState(0)
  const [viewMode, setViewMode] = useState('deck') // 'deck' | 'split'
  const [selectedEmailId, setSelectedEmailId] = useState(null)
  
  // Modals
  const [detailModalEmail, setDetailModalEmail] = useState(null)
  const [draftModalEmail, setDraftModalEmail] = useState(null)
  const [savingDraft, setSavingDraft] = useState(false)
  const [sendingEmail, setSendingEmail] = useState(false)
  
  // Undo Stack
  const [undoStack, setUndoStack] = useState([])
  const [toastMessage, setToastMessage] = useState(null)

  useEffect(() => {
    if (initialEmails && initialEmails.length > 0) {
      setEmails(initialEmails)
    }
  }, [initialEmails])

  const showToast = (msg) => {
    setToastMessage(msg)
    setTimeout(() => setToastMessage(null), 3500)
  }

  // ── Filtered Email Computation ─────────────────────────────────────────────
  const filteredEmails = useMemo(() => {
    return emails.filter((email) => {
      // Sidebar filter
      if (activeFilter === 'priority' && email.priority !== 'urgent' && email.priority !== 'high') {
        return false
      }
      if (activeFilter === 'action' && !email.subject?.toLowerCase().includes('action') && email.priority !== 'urgent') {
        return false
      }
      if (activeFilter === 'project' && !email.subject?.toLowerCase().includes('project') && !email.subject?.toLowerCase().includes('code')) {
        return false
      }
      if (activeFilter === 'promotions' && !email.subject?.toLowerCase().includes('offer') && !email.subject?.toLowerCase().includes('update')) {
        return false
      }

      // Tab filter
      if (listTab === 'priority' && email.priority !== 'urgent' && email.priority !== 'high') {
        return false
      }
      if (listTab === 'unread' && email.isRead) {
        return false
      }

      // Search Query
      if (searchQuery.trim()) {
        const q = searchQuery.toLowerCase()
        return (
          email.senderName?.toLowerCase().includes(q) ||
          email.senderEmail?.toLowerCase().includes(q) ||
          email.subject?.toLowerCase().includes(q) ||
          email.body?.toLowerCase().includes(q)
        )
      }

      return true
    })
  }, [emails, activeFilter, listTab, searchQuery])

  // Keep currentIndex bounded
  useEffect(() => {
    if (currentIndex >= filteredEmails.length && filteredEmails.length > 0) {
      setCurrentIndex(filteredEmails.length - 1)
    }
  }, [filteredEmails.length, currentIndex])

  const activeEmail = filteredEmails[currentIndex] || null

  // ── Action Handlers ────────────────────────────────────────────────────────
  const handleArchive = async (email) => {
    if (!email) return
    const prevEmails = [...emails]
    // Optimistic UI update
    setUndoStack(prev => [{ type: 'archive', email, index: currentIndex }, ...prev])
    setEmails(prev => prev.filter(e => e.id !== email.id))

    // Call backend
    try {
      await api.post('/workflows/email_summarizer/action', {
        action: 'archive',
        message_id: email.id,
      })
      showToast(`Archived in Gmail: "${email.subject.slice(0, 36)}..."`)
    } catch (err) {
      setEmails(prevEmails)
      setUndoStack(prev => prev.filter(u => u.email?.id !== email.id))
      const detail = err?.response?.data?.detail || err?.message || 'Failed to archive in Gmail'
      showToast(`Error: ${detail}`)
    }
  }

  const handleMarkRead = async (email) => {
    if (!email) return
    const prevEmails = [...emails]
    setUndoStack(prev => [{ type: 'mark_read', email, index: currentIndex }, ...prev])
    setEmails(prev => prev.map(e => e.id === email.id ? { ...e, isRead: true } : e))

    try {
      await api.post('/workflows/email_summarizer/action', {
        action: 'mark_read',
        message_id: email.id,
      })
      showToast(`Marked as read in Gmail`)
    } catch (err) {
      setEmails(prevEmails)
      setUndoStack(prev => prev.filter(u => u.email?.id !== email.id))
      const detail = err?.response?.data?.detail || err?.message || 'Failed to mark as read in Gmail'
      showToast(`Error: ${detail}`)
    }
  }

  const handlePrioritize = async (email) => {
    if (!email) return
    const isCurrentlyUrgent = email.priority === 'urgent' || email.priority === 'high'
    const newPriority = isCurrentlyUrgent ? 'normal' : 'urgent'
    const prevEmails = [...emails]
    
    setUndoStack(prev => [{ type: 'prioritize', email, previousPriority: email.priority, index: currentIndex }, ...prev])
    setEmails(prev => prev.map(e => e.id === email.id ? { ...e, priority: newPriority } : e))

    try {
      await api.post('/workflows/email_summarizer/action', {
        action: newPriority === 'urgent' ? 'star' : 'unstar',
        message_id: email.id,
      })
      showToast(newPriority === 'urgent' ? `Starred in Gmail as High Priority` : `Removed star in Gmail`)
    } catch (err) {
      setEmails(prevEmails)
      setUndoStack(prev => prev.filter(u => u.email?.id !== email.id))
      const detail = err?.response?.data?.detail || err?.message || 'Failed to update priority in Gmail'
      showToast(`Error: ${detail}`)
    }
  }

  const handleUndo = async () => {
    if (undoStack.length === 0) return
    const [lastAction, ...remainingUndo] = undoStack
    setUndoStack(remainingUndo)

    if (lastAction.type === 'archive') {
      setEmails(prev => [lastAction.email, ...prev])
      showToast(`Restored "${lastAction.email.subject.slice(0, 32)}..."`)
    } else if (lastAction.type === 'mark_read') {
      setEmails(prev => prev.map(e => e.id === lastAction.email.id ? { ...e, isRead: false } : e))
      showToast(`Marked as unread`)
    } else if (lastAction.type === 'prioritize') {
      setEmails(prev => prev.map(e => e.id === lastAction.email.id ? { ...e, priority: lastAction.previousPriority } : e))
      showToast(`Priority reverted`)
    }
  }

  const handleSaveDraft = async (emailId, draftBody) => {
    setSavingDraft(true)
    try {
      const emailObj = emails.find(e => e.id === emailId)
      const res = await api.post('/workflows/email_summarizer/action', {
        action: 'save_draft',
        message_id: emailId,
        thread_id: emailObj?.thread_id,
        recipient: emailObj?.senderEmail,
        subject: emailObj?.subject,
        body: draftBody,
      })
      const draftId = res?.data?.draft_id || res?.draft_id
      if (draftId) {
        showToast(`Draft created in Gmail (${draftId.slice(0, 8)}...)`)
      } else {
        showToast('Draft successfully saved to Gmail!')
      }
    } catch (err) {
      const detail = err?.response?.data?.detail || err?.message || 'Failed to save draft to Gmail'
      showToast(`Error: ${detail}`)
    } finally {
      setSavingDraft(false)
    }
  }

  const handleSendEmail = async (emailId, draftBody) => {
    setSendingEmail(true)
    try {
      const emailObj = emails.find(e => e.id === emailId)
      await api.post('/workflows/email_summarizer/action', {
        action: 'send_email',
        message_id: emailId,
        thread_id: emailObj?.thread_id,
        recipient: emailObj?.senderEmail,
        subject: emailObj?.subject,
        body: draftBody,
      })
      setEmails(prev => prev.map(e => e.id === emailId ? { ...e, status: 'sent', draftReply: draftBody } : e))
      showToast(`Email sent via Gmail to ${emailObj?.senderEmail || 'recipient'}!`)
    } catch (err) {
      const detail = err?.response?.data?.detail || err?.message || 'Failed to send email via Gmail'
      showToast(`Error: ${detail}`)
    } finally {
      setSendingEmail(false)
    }
  }

  const handleApproveAndStage = (emailId, draftBody) => {
    setEmails(prev => prev.map(e => e.id === emailId ? { ...e, draftReply: draftBody, status: 'approved' } : e))
    showToast('AI Draft approved & staged in Action Center!')
  }

  // Sidebar counters
  const priorityCount = emails.filter(e => e.priority === 'urgent' || e.priority === 'high').length
  const actionRequiredCount = emails.filter(e => e.priority === 'urgent' || e.subject?.toLowerCase().includes('action')).length
  const projectCount = emails.filter(e => e.subject?.toLowerCase().includes('project') || e.subject?.toLowerCase().includes('code') || e.subject?.toLowerCase().includes('api')).length

  return (
    <div className="w-full bg-white dark:bg-[#0e1420] border border-slate-200 dark:border-[#233048] rounded-3xl shadow-xl overflow-hidden flex flex-col min-h-[720px] max-w-7xl mx-auto">
      {/* ── Top Bar ── */}
      <div className="px-5 py-3.5 border-b border-slate-200 dark:border-[#233048] bg-slate-50/70 dark:bg-[#131b2c] flex items-center justify-between gap-4 flex-wrap">
        <div className="flex items-center gap-3">
          <div className="w-9 h-9 rounded-2xl bg-blue-600 text-white flex items-center justify-center font-bold shadow-xs shrink-0">
            <Mail className="w-5 h-5" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h2 className="text-sm sm:text-base font-bold text-slate-900 dark:text-white">
                Email Review & Inbox
              </h2>
              <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-emerald-50 dark:bg-emerald-950/80 text-emerald-700 dark:text-emerald-300 border border-emerald-200 dark:border-emerald-800 flex items-center gap-1 font-mono">
                <span className="w-1.5 h-1.5 rounded-full bg-emerald-500 animate-pulse" />
                Live Sync
              </span>
            </div>
            <p className="text-[11px] text-slate-500 dark:text-slate-400 font-mono">
              Connected: <span className="font-semibold text-slate-700 dark:text-slate-300">{connectedEmail || 'Gmail Inbox'}</span>
            </p>
          </div>
        </div>

        {/* Search & Actions */}
        <div className="flex items-center gap-2.5 flex-wrap">
          {/* View Mode Toggle: Deck vs Split */}
          <div className="flex items-center gap-1 p-1 bg-white dark:bg-[#182234] border border-slate-200 dark:border-[#233048] rounded-xl shadow-2xs">
            <button
              type="button"
              onClick={() => setViewMode('deck')}
              className={`px-3 py-1 rounded-lg text-xs font-semibold flex items-center gap-1.5 transition-colors cursor-pointer ${
                viewMode === 'deck'
                  ? 'bg-blue-600 text-white shadow-xs font-bold'
                  : 'text-slate-600 dark:text-slate-300 hover:text-slate-900 dark:hover:text-white'
              }`}
            >
              <LayoutGrid className="w-3.5 h-3.5" />
              <span>Review Deck</span>
            </button>
            <button
              type="button"
              onClick={() => setViewMode('split')}
              className={`px-3 py-1 rounded-lg text-xs font-semibold flex items-center gap-1.5 transition-colors cursor-pointer ${
                viewMode === 'split'
                  ? 'bg-blue-600 text-white shadow-xs font-bold'
                  : 'text-slate-600 dark:text-slate-300 hover:text-slate-900 dark:hover:text-white'
              }`}
            >
              <Layers className="w-3.5 h-3.5" />
              <span>List Mode</span>
            </button>
          </div>

          <button
            type="button"
            onClick={onScanInbox}
            disabled={scanning}
            className="px-3.5 py-1.5 bg-slate-100 hover:bg-slate-200 dark:bg-[#182234] dark:hover:bg-[#233048] text-slate-700 dark:text-slate-200 rounded-xl text-xs font-semibold border border-slate-200 dark:border-[#233048] transition-colors flex items-center gap-1.5 cursor-pointer shadow-2xs"
          >
            <RotateCcw className={`w-3.5 h-3.5 ${scanning ? 'animate-spin text-blue-500' : ''}`} />
            <span>{scanning ? 'Scanning...' : 'Scan Inbox'}</span>
          </button>

          <button
            type="button"
            onClick={onNavigateToActionCenter}
            className="px-3.5 py-1.5 bg-blue-600 hover:bg-blue-500 text-white rounded-xl text-xs font-bold shadow-xs flex items-center gap-1.5 cursor-pointer transition-all"
          >
            <span>Action Center</span>
            <ArrowRight className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>

      {/* ── Executive Inbox Summary Bar ── */}
      <div className="px-5 py-2.5 bg-slate-50/80 dark:bg-[#111928] border-b border-slate-200 dark:border-[#233048] flex items-center justify-between text-xs text-slate-600 dark:text-slate-300 flex-wrap gap-2">
        <div className="flex items-center gap-2">
          <span className="font-semibold text-slate-800 dark:text-slate-200">Inbox Overview:</span>
          <span>
            {emails.length} total messages scanned • {priorityCount} high priority • {actionRequiredCount} action items
          </span>
        </div>
        <div className="text-[11px] text-slate-400 font-mono">
          Automated classification & 1-click draft responses ready
        </div>
      </div>

      {/* ── Toast Notification ── */}
      {toastMessage && (
        <div className="px-5 py-2.5 bg-slate-900 text-white text-xs font-semibold flex items-center justify-between animate-in fade-in">
          <div className="flex items-center gap-2">
            <CheckCircle2 className="w-4 h-4 text-emerald-400" />
            <span>{toastMessage}</span>
          </div>
          {undoStack.length > 0 && (
            <button
              type="button"
              onClick={handleUndo}
              className="text-xs text-blue-400 hover:underline font-bold cursor-pointer"
            >
              Undo
            </button>
          )}
        </div>
      )}

      {/* ── Main 3-Column Layout ── */}
      <div className="flex-1 flex overflow-hidden">
        {/* ── Col 1: Left Navigation & Smart Filters ── */}
        <div className="hidden md:flex flex-col w-56 p-3 border-r border-slate-200 dark:border-[#233048] bg-slate-50/50 dark:bg-[#101726] shrink-0">
          <div className="space-y-1 mb-6">
            <button
              type="button"
              onClick={() => setActiveFilter('inbox')}
              className={`w-full flex items-center justify-between px-3 py-2 rounded-xl text-xs font-semibold transition-colors cursor-pointer ${
                activeFilter === 'inbox'
                  ? 'bg-blue-50 dark:bg-blue-950/70 text-blue-700 dark:text-blue-300 font-bold border border-blue-200 dark:border-blue-900/60'
                  : 'text-slate-700 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-[#182234]'
              }`}
            >
              <div className="flex items-center gap-2.5">
                <Inbox className="w-4 h-4 text-blue-600 dark:text-blue-400" />
                <span>Inbox</span>
              </div>
              <span className="text-[11px] font-mono px-2 py-0.5 rounded-full bg-blue-100 dark:bg-blue-900/40 text-blue-700 dark:text-blue-300 font-semibold">
                {emails.length}
              </span>
            </button>

            <button
              type="button"
              onClick={() => setActiveFilter('priority')}
              className={`w-full flex items-center justify-between px-3 py-2 rounded-xl text-xs font-semibold transition-colors cursor-pointer ${
                activeFilter === 'priority'
                  ? 'bg-rose-50 dark:bg-rose-950/70 text-rose-700 dark:text-rose-300 font-bold border border-rose-200 dark:border-rose-900/60'
                  : 'text-slate-700 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-[#182234]'
              }`}
            >
              <div className="flex items-center gap-2.5">
                <Flame className="w-4 h-4 text-rose-600 dark:text-rose-400" />
                <span>Priority</span>
              </div>
              <span className="text-[11px] font-mono px-2 py-0.5 rounded-full bg-rose-100 dark:bg-rose-900/40 text-rose-700 dark:text-rose-300 font-semibold">
                {priorityCount}
              </span>
            </button>
          </div>

          {/* Smart Filters Header */}
          <div className="px-3 mb-2 flex items-center justify-between text-[11px] font-bold text-slate-400 uppercase tracking-wider">
            <span>Smart Filters</span>
          </div>

          <div className="space-y-1 mb-6">
            <button
              type="button"
              onClick={() => setActiveFilter('action')}
              className={`w-full flex items-center justify-between px-3 py-2 rounded-xl text-xs font-medium transition-colors cursor-pointer ${
                activeFilter === 'action'
                  ? 'bg-amber-50 dark:bg-amber-950/70 text-amber-700 dark:text-amber-300 font-bold border border-amber-200 dark:border-amber-900/60'
                  : 'text-slate-600 dark:text-slate-400 hover:bg-slate-100 dark:hover:bg-[#182234]'
              }`}
            >
              <div className="flex items-center gap-2">
                <AlertTriangle className="w-3.5 h-3.5 text-amber-500" />
                <span>Action Required</span>
              </div>
              <span className="text-[10px] font-mono text-slate-400">{actionRequiredCount}</span>
            </button>

            <button
              type="button"
              onClick={() => setActiveFilter('project')}
              className={`w-full flex items-center justify-between px-3 py-2 rounded-xl text-xs font-medium transition-colors cursor-pointer ${
                activeFilter === 'project'
                  ? 'bg-indigo-50 dark:bg-indigo-950/70 text-indigo-700 dark:text-indigo-300 font-bold border border-indigo-200 dark:border-indigo-900/60'
                  : 'text-slate-600 dark:text-slate-400 hover:bg-slate-100 dark:hover:bg-[#182234]'
              }`}
            >
              <div className="flex items-center gap-2">
                <Folder className="w-3.5 h-3.5 text-indigo-500" />
                <span>Project</span>
              </div>
              <span className="text-[10px] font-mono text-slate-400">{projectCount}</span>
            </button>

            <button
              type="button"
              onClick={() => setActiveFilter('promotions')}
              className={`w-full flex items-center justify-between px-3 py-2 rounded-xl text-xs font-medium transition-colors cursor-pointer ${
                activeFilter === 'promotions'
                  ? 'bg-slate-100 dark:bg-slate-800 text-slate-900 dark:text-white font-bold'
                  : 'text-slate-600 dark:text-slate-400 hover:bg-slate-100 dark:hover:bg-[#182234]'
              }`}
            >
              <div className="flex items-center gap-2">
                <Tag className="w-3.5 h-3.5 text-slate-400" />
                <span>Promotions & Updates</span>
              </div>
            </button>
          </div>

          {/* Bottom Labels */}
          <div className="mt-auto pt-3 border-t border-slate-200 dark:border-[#233048]">
            <div className="px-3 mb-2 flex items-center justify-between text-[11px] font-bold text-slate-400 uppercase tracking-wider">
              <span>Categories</span>
            </div>
            <div className="space-y-1.5 px-3 text-xs text-slate-600 dark:text-slate-400">
              <div className="flex items-center gap-2">
                <span className="w-2.5 h-2.5 rounded-full bg-rose-500" />
                <span>Urgent Customer</span>
              </div>
              <div className="flex items-center gap-2">
                <span className="w-2.5 h-2.5 rounded-full bg-blue-500" />
                <span>Order Inbound</span>
              </div>
              <div className="flex items-center gap-2">
                <span className="w-2.5 h-2.5 rounded-full bg-indigo-500" />
                <span>Engineering & API</span>
              </div>
            </div>
          </div>
        </div>

        {/* ── Col 2: Email List Column (Visible in Split Mode, or as left feeder) ── */}
        <div className={`w-full md:w-80 lg:w-96 shrink-0 ${viewMode === 'deck' ? 'hidden lg:block' : 'block'}`}>
          <EmailListView
            emails={filteredEmails}
            selectedEmailId={activeEmail?.id}
            onSelectEmail={(e) => {
              const idx = filteredEmails.findIndex(item => item.id === e.id)
              if (idx !== -1) setCurrentIndex(idx)
              setSelectedEmailId(e.id)
            }}
            filterTab={listTab}
            onFilterChange={setListTab}
            searchQuery={searchQuery}
            onSearchChange={setSearchQuery}
            onArchive={handleArchive}
            onMarkRead={handleMarkRead}
          />
        </div>

        {/* ── Col 3: Review Area (Card Deck in AI Review Mode OR Split View Detail) ── */}
        <div className="flex-1 flex flex-col bg-slate-50/50 dark:bg-[#0c121e] overflow-hidden">
          {viewMode === 'deck' ? (
            <EmailReviewDeck
              emails={filteredEmails}
              currentIndex={currentIndex}
              onIndexChange={setCurrentIndex}
              onArchive={handleArchive}
              onMarkRead={handleMarkRead}
              onPrioritize={handlePrioritize}
              onUndo={handleUndo}
              canUndo={undoStack.length > 0}
              onOpenEmail={setDetailModalEmail}
              onDraftReply={setDraftModalEmail}
              onRefresh={onScanInbox}
            />
          ) : (
            /* Split View Traditional Reader */
            activeEmail ? (
              <div className="flex-1 flex flex-col p-6 overflow-y-auto max-w-4xl mx-auto w-full space-y-5">
                <div className="flex items-center justify-between pb-4 border-b border-slate-200 dark:border-[#233048]">
                  <div className="flex items-center gap-3">
                    <div className={`w-12 h-12 rounded-2xl ${activeEmail.avatarBg || 'bg-blue-600'} text-white flex items-center justify-center font-bold text-base shadow-sm shrink-0`}>
                      {activeEmail.senderName?.split(' ').map(n => n[0]).join('').slice(0, 2).toUpperCase() || 'EM'}
                    </div>
                    <div>
                      <h2 className="text-base font-bold text-slate-900 dark:text-white">
                        {activeEmail.senderName}
                      </h2>
                      <p className="text-xs text-slate-400 font-mono">
                        {activeEmail.senderEmail} • {activeEmail.receivedAt}
                      </p>
                    </div>
                  </div>

                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={() => handleArchive(activeEmail)}
                      className="px-3 py-1.5 rounded-xl border border-rose-200 dark:border-rose-900/60 bg-rose-50 dark:bg-rose-950/40 text-rose-700 dark:text-rose-300 text-xs font-semibold cursor-pointer"
                    >
                      Archive
                    </button>
                    <button
                      type="button"
                      onClick={() => handleMarkRead(activeEmail)}
                      className="px-3 py-1.5 rounded-xl border border-emerald-200 dark:border-emerald-900/60 bg-emerald-50 dark:bg-emerald-950/40 text-emerald-700 dark:text-emerald-300 text-xs font-semibold cursor-pointer"
                    >
                      Mark Read
                    </button>
                    <button
                      type="button"
                      onClick={() => setDraftModalEmail(activeEmail)}
                      className="px-3.5 py-1.5 rounded-xl bg-blue-600 hover:bg-blue-500 text-white text-xs font-bold shadow-xs cursor-pointer flex items-center gap-1.5"
                    >
                      <Edit3 className="w-3.5 h-3.5" />
                      <span>Draft Reply</span>
                    </button>
                  </div>
                </div>

                <h1 className="text-xl font-bold text-slate-900 dark:text-white">
                  {activeEmail.subject}
                </h1>

                {/* Summary Box */}
                <div className="p-4 rounded-2xl bg-indigo-50/60 dark:bg-[#192238] border border-indigo-100 dark:border-indigo-900/50 space-y-1.5">
                  <div className="flex items-center gap-2 text-xs font-bold text-indigo-700 dark:text-indigo-400">
                    <FileText className="w-4 h-4" />
                    <span>Executive Summary</span>
                  </div>
                  <p className="text-xs text-slate-700 dark:text-slate-300 leading-relaxed">
                    {activeEmail.keyInsight || 'Automated classification complete.'}
                  </p>
                </div>

                {/* Suggested Reply Card */}
                {activeEmail.draftReply && (
                  <div className="p-4 rounded-2xl bg-white dark:bg-[#151c2a] border border-slate-200 dark:border-[#233048] space-y-2">
                    <div className="flex items-center justify-between">
                      <span className="text-xs font-bold text-slate-800 dark:text-slate-200">
                        Suggested Reply (AI Draft)
                      </span>
                      <button
                        type="button"
                        onClick={() => setDraftModalEmail(activeEmail)}
                        className="text-xs font-bold text-blue-600 dark:text-blue-400 hover:underline cursor-pointer"
                      >
                        Edit Draft →
                      </button>
                    </div>
                    <p className="text-xs text-slate-600 dark:text-slate-300 font-sans whitespace-pre-line leading-relaxed">
                      {activeEmail.draftReply}
                    </p>
                  </div>
                )}

                {/* Message Body */}
                <div className="p-5 rounded-2xl bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] text-xs text-slate-800 dark:text-slate-200 leading-relaxed font-sans whitespace-pre-line">
                  {activeEmail.body}
                </div>
              </div>
            ) : (
              <div className="flex-1 flex items-center justify-center text-slate-400 text-xs">
                Select an email from the list to view details
              </div>
            )
          )}
        </div>
      </div>

      {/* ── Modals ── */}
      <EmailDetailModal
        email={detailModalEmail}
        isOpen={Boolean(detailModalEmail)}
        onClose={() => setDetailModalEmail(null)}
        onDraftReply={(e) => setDraftModalEmail(e)}
      />

      <EmailDraftModal
        email={draftModalEmail}
        isOpen={Boolean(draftModalEmail)}
        onClose={() => setDraftModalEmail(null)}
        onSaveDraft={handleSaveDraft}
        onSendEmail={handleSendEmail}
        onApproveAndStage={handleApproveAndStage}
        saving={savingDraft}
        sending={sendingEmail}
      />
    </div>
  )
}
