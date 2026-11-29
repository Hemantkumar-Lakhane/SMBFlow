import React, { useState, useMemo, useEffect, useCallback } from 'react'
import SenderAvatar from './SenderAvatar'
import ToolLogo from '../common/ToolLogo'
import {
  Inbox,
  Flame,
  GitBranch,
  Settings,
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
  Play,
  Clock,
  ShieldCheck,
  Check,
  Edit3,
  X,
  Sliders,
} from 'lucide-react'
import EmailReviewDeck from './EmailReviewDeck'
import EmailListView from './EmailListView'
import EmailDetailModal from './EmailDetailModal'
import EmailDraftModal from './EmailDraftModal'
import { useAuth } from '../../contexts/AuthContext'

// Fast in-memory time window evaluator to avoid re-running full pipeline on horizon change
function isWithinTimeWindow(email, dateRange) {
  if (!dateRange || dateRange === 'all' || dateRange === 'recent') return true

  const dateCandidates = [email.date, email.receivedAt, email.timestamp, email.internalDate]
  let emailTime = null

  for (const candidate of dateCandidates) {
    if (!candidate) continue
    if (typeof candidate === 'number') {
      emailTime = candidate
      break
    }
    const parsed = Date.parse(candidate)
    if (!isNaN(parsed)) {
      emailTime = parsed
      break
    }
  }

  const now = Date.now()

  if (!emailTime) {
    const rawStr = String(email.receivedAt || email.date || '').toLowerCase()
    if (dateRange === '24h') {
      return rawStr.includes('today') || rawStr.includes('min') || rawStr.includes('hour') || rawStr.includes('just now')
    }
    if (dateRange === '7d') {
      return (
        rawStr.includes('today') ||
        rawStr.includes('yesterday') ||
        rawStr.includes('nov') ||
        rawStr.includes('day') ||
        rawStr.includes('hour')
      )
    }
    return true
  }

  const diffHours = (now - emailTime) / (1000 * 60 * 60)
  if (dateRange === '24h') {
    // 48h to accommodate timezone offsets comfortably
    return diffHours <= 48
  }
  if (dateRange === '7d') {
    return diffHours <= 7 * 24
  }
  return true
}

export default function EmailInboxTriageView({
  initialEmails = [],
  connectedEmail = '',
  onScanInbox,
  scanning = false,
  onNavigateToActionCenter,
}) {
  const { api } = useAuth()
  const [emails, setEmails] = useState(initialEmails)
  const [listTab, setListTab] = useState('all') // 'all' | 'priority' | 'unread'
  const [searchQuery, setSearchQuery] = useState('')
  const [currentIndex, setCurrentIndex] = useState(0)

  // Trigger Settings State — default to 'all' (Recent Inbox) so all active inbox emails load
  const [showSettingsModal, setShowSettingsModal] = useState(false)
  const [triggerConfig, setTriggerConfig] = useState({
    dateRange: 'all', // 'all' | '24h' | '7d'
    scope: 'inbox',   // 'inbox' | 'unread'
    batchSize: 25,    // 10 | 25 | 50
  })
  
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

  // ── Filtered Email Computation (Instant In-Memory Cache) ───────────────────
  const filteredEmails = useMemo(() => {
    return emails.filter((email) => {
      // 1. Time horizon / dateRange filtering from in-memory cache
      if (triggerConfig.dateRange === '24h') {
        if (!isWithinTimeWindow(email, '24h')) return false
      } else if (triggerConfig.dateRange === '7d') {
        if (!isWithinTimeWindow(email, '7d')) return false
      }

      // 2. Scope filtering (Unread vs Inbox)
      if (triggerConfig.scope === 'unread' && email.isRead) {
        return false
      }

      // 3. Tab filter
      if (listTab === 'priority' && email.priority !== 'urgent' && email.priority !== 'high') {
        return false
      }
      if (listTab === 'unread' && email.isRead) {
        return false
      }

      // 4. Search Query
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
  }, [emails, listTab, searchQuery, triggerConfig.dateRange, triggerConfig.scope])

  // Keep currentIndex bounded
  useEffect(() => {
    if (currentIndex >= filteredEmails.length && filteredEmails.length > 0) {
      setCurrentIndex(filteredEmails.length - 1)
    }
  }, [filteredEmails.length, currentIndex])

  const activeEmail = filteredEmails[currentIndex] || null

  const handleTriggerRun = () => {
    onScanInbox?.({
      dateRange: triggerConfig.dateRange,
      scope: triggerConfig.scope,
      batchSize: triggerConfig.batchSize,
    })
  }

  // ── Action Handlers ────────────────────────────────────────────────────────
  const handleArchive = async (email) => {
    if (!email) return
    const prevEmails = [...emails]
    const prevIndex = currentIndex
    setUndoStack(prev => [{ type: 'archive', email, index: prevIndex }, ...prev])
    setEmails(prev => prev.filter(e => e.id !== email.id))
    showToast(`Archived in Gmail: "${email.subject.slice(0, 36)}..."`)

    try {
      await api.post('/workflows/email_summarizer/action', {
        action: 'archive',
        message_id: email.id,
      })
    } catch (err) {
      setEmails(prevEmails)
      setCurrentIndex(prevIndex)
      setUndoStack(prev => prev.filter(u => u.email?.id !== email.id))
      const detail = err?.response?.data?.detail || err?.message || 'Failed to archive in Gmail'
      showToast(`Error: ${detail}`)
    }
  }

  const handleMarkRead = async (email) => {
    if (!email) return
    const prevEmails = [...emails]
    const prevIndex = currentIndex
    setUndoStack(prev => [{ type: 'mark_read', email, index: prevIndex }, ...prev])
    setEmails(prev => prev.map(e => e.id === email.id ? { ...e, isRead: true } : e))

    // In review deck, advance index to show the NEXT email immediately
    if (listTab !== 'unread' && triggerConfig.scope !== 'unread') {
      setCurrentIndex(prev => prev + 1)
    }
    showToast('Marked as read in Gmail')

    try {
      await api.post('/workflows/email_summarizer/action', {
        action: 'mark_read',
        message_id: email.id,
      })
    } catch (err) {
      setEmails(prevEmails)
      setCurrentIndex(prevIndex)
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
    const prevIndex = currentIndex
    
    setUndoStack(prev => [{ type: 'prioritize', email, previousPriority: email.priority, index: prevIndex }, ...prev])
    setEmails(prev => prev.map(e => e.id === email.id ? { ...e, priority: newPriority } : e))
    showToast(newPriority === 'urgent' ? `Starred in Gmail as High Priority` : `Removed star in Gmail`)

    try {
      await api.post('/workflows/email_summarizer/action', {
        action: newPriority === 'urgent' ? 'star' : 'unstar',
        message_id: email.id,
      })
    } catch (err) {
      setEmails(prevEmails)
      setCurrentIndex(prevIndex)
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
      setEmails(prev => {
        const copy = [...prev]
        const restoreIdx = typeof lastAction.index === 'number' ? Math.min(lastAction.index, copy.length) : 0
        copy.splice(restoreIdx, 0, lastAction.email)
        return copy
      })
      if (typeof lastAction.index === 'number') {
        setCurrentIndex(lastAction.index)
      }
      showToast(`Restored "${lastAction.email.subject.slice(0, 32)}..."`)
    } else if (lastAction.type === 'mark_read') {
      setEmails(prev => prev.map(e => e.id === lastAction.email.id ? { ...e, isRead: false } : e))
      if (typeof lastAction.index === 'number') {
        setCurrentIndex(lastAction.index)
      }
      showToast(`Marked as unread & restored`)
    } else if (lastAction.type === 'prioritize') {
      setEmails(prev => prev.map(e => e.id === lastAction.email.id ? { ...e, priority: lastAction.previousPriority } : e))
      if (typeof lastAction.index === 'number') {
        setCurrentIndex(lastAction.index)
      }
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
      return { success: true, draftId }
    } catch (err) {
      const detail = err?.response?.data?.detail || err?.message || 'Failed to save draft to Gmail'
      showToast(`Error: ${detail}`)
      return { success: false, error: detail }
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
      return { success: true }
    } catch (err) {
      const detail = err?.response?.data?.detail || err?.message || 'Failed to send email'
      showToast(`Error: ${detail}`)
      return { success: false, error: detail }
    } finally {
      setSendingEmail(false)
    }
  }

  const handleApproveAndStage = (emailId, draftBody) => {
    setEmails(prev => prev.map(e => e.id === emailId ? { ...e, draftReply: draftBody, status: 'approved' } : e))
    showToast('AI Draft approved & staged in Action Center!')
  }

  // Counters
  const priorityCount = emails.filter(e => e.priority === 'urgent' || e.priority === 'high').length
  const unreadCount = emails.filter(e => !e.isRead).length

  return (
    <div className="w-full bg-white dark:bg-[#0c121e] border border-slate-200 dark:border-[#202c42] rounded-3xl shadow-xl overflow-hidden flex flex-col md:h-[calc(100vh-125px)] md:min-h-[640px] md:max-h-[820px] max-w-7xl mx-auto">
      {/* ── Top Header Section (Clean & Streamlined) ── */}
      <div className="px-6 py-3.5 border-b border-slate-200 dark:border-[#1e2a3f] bg-white dark:bg-[#0c121e] shrink-0">
        <div className="flex items-center justify-between gap-4 flex-wrap">
          <div className="flex items-center gap-3.5">
            <div className="w-10 h-10 rounded-2xl bg-white dark:bg-[#151c2a] border border-slate-200 dark:border-[#233048] flex items-center justify-center shadow-xs shrink-0">
              <ToolLogo name="gmail" className="w-6 h-6" />
            </div>
            <div>
              <div className="flex items-center gap-2.5 flex-wrap">
                <h1 className="text-lg font-bold text-slate-900 dark:text-white tracking-tight">
                  Email Summarizer
                </h1>
                <span className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-[11px] font-semibold bg-emerald-50 dark:bg-emerald-950/70 text-emerald-700 dark:text-emerald-400 border border-emerald-200 dark:border-emerald-800">
                  <span className="w-1.5 h-1.5 rounded-full bg-emerald-500 animate-pulse" />
                  Live Sync
                </span>
                {connectedEmail && (
                  <span className="text-[11px] text-slate-400 font-mono hidden sm:inline">
                    • {connectedEmail}
                  </span>
                )}
              </div>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                Summarizes, prioritizes, and drafts intelligent replies for your emails.
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2.5 flex-wrap">
            {/* Quick Time Horizon / Date Scope Selector (Instant in-memory cache) */}
            <div className="flex items-center gap-1 bg-slate-100 dark:bg-[#151c2a] p-1 rounded-xl border border-slate-200 dark:border-[#233048]">
              {[
                { id: 'all', label: 'Recent Inbox' },
                { id: '24h', label: 'Last 24h' },
                { id: '7d', label: 'Last 7d' },
                { id: 'unread', label: 'Unread Only' },
              ].map(opt => {
                const isSelected = opt.id === 'unread'
                  ? triggerConfig.scope === 'unread'
                  : (triggerConfig.scope === 'inbox' && triggerConfig.dateRange === opt.id)
                return (
                  <button
                    key={opt.id}
                    type="button"
                    onClick={() => {
                      const newCfg = opt.id === 'unread'
                        ? { ...triggerConfig, scope: 'unread', dateRange: 'all' }
                        : { ...triggerConfig, scope: 'inbox', dateRange: opt.id }
                      setTriggerConfig(newCfg)
                      setCurrentIndex(0)
                    }}
                    className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition-all cursor-pointer ${
                      isSelected
                        ? 'bg-blue-600 text-white shadow-xs font-bold'
                        : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white'
                    }`}
                  >
                    {opt.label}
                  </button>
                )
              })}
            </div>

            <button
              type="button"
              onClick={() => setShowSettingsModal(true)}
              className="px-3.5 py-2 rounded-xl border border-slate-200 dark:border-[#233048] bg-white dark:bg-[#151c2a] text-xs font-semibold text-slate-700 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-[#1e2a3f] transition-all flex items-center gap-1.5 cursor-pointer shadow-2xs"
              title="Custom batch size and filters"
            >
              <Settings className="w-3.5 h-3.5 text-slate-400" />
              <span className="hidden sm:inline">Settings</span>
            </button>

            <button
              type="button"
              onClick={handleTriggerRun}
              disabled={scanning}
              className="px-4 py-2 rounded-xl bg-blue-600 hover:bg-blue-500 text-white text-xs font-bold transition-all flex items-center gap-1.5 cursor-pointer shadow-md shadow-blue-500/20 active:scale-95 disabled:opacity-50"
            >
              {scanning ? (
                <>
                  <RotateCcw className="w-3.5 h-3.5 animate-spin" />
                  <span>Scanning...</span>
                </>
              ) : (
                <>
                  <Play className="w-3.5 h-3.5 fill-current" />
                  <span>Run Workflow</span>
                </>
              )}
            </button>
          </div>
        </div>
      </div>

      {/* ── Toast Notification Bar ── */}
      {toastMessage && (
        <div className="px-6 py-2.5 bg-slate-900 text-white text-xs font-semibold flex items-center justify-between animate-in fade-in">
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

      {/* ── Dedicated Email Triage & Review Workspace (2-Column Layout) ── */}
      <div className="flex-1 min-h-0 flex flex-col md:flex-row overflow-hidden">
        {/* Left Column: Email List Feeder */}
        <div className="w-full md:w-80 lg:w-96 shrink-0 h-full flex flex-col min-h-0 overflow-hidden border-r border-slate-200 dark:border-[#1e2a3f]">
          <EmailListView
            emails={filteredEmails}
            allEmailsCount={emails.length}
            priorityCount={priorityCount}
            unreadCount={unreadCount}
            selectedEmailId={activeEmail?.id}
            onSelectEmail={(e) => {
              const idx = filteredEmails.findIndex(item => item.id === e.id)
              if (idx !== -1) setCurrentIndex(idx)
            }}
            filterTab={listTab}
            onFilterChange={setListTab}
            searchQuery={searchQuery}
            onSearchChange={setSearchQuery}
            onPrioritize={handlePrioritize}
          />
        </div>

        {/* Right Column: AI Review Card Deck */}
        <div className="flex-1 min-h-0 flex flex-col bg-slate-50/40 dark:bg-[#0c121e] overflow-hidden h-full">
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
            onRefresh={handleTriggerRun}
          />
        </div>
      </div>

      {/* ── Trigger Settings Modal ── */}
      {showSettingsModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-950/60 backdrop-blur-xs animate-in fade-in">
          <div className="relative w-full max-w-md bg-white dark:bg-[#151c2a] border border-slate-200 dark:border-[#233048] rounded-3xl shadow-2xl p-6 space-y-5">
            <div className="flex items-center justify-between pb-3 border-b border-slate-200 dark:border-[#233048]">
              <div className="flex items-center gap-2">
                <Sliders className="w-4 h-4 text-blue-600" />
                <h3 className="text-sm font-bold text-slate-900 dark:text-white">Trigger & Ingestion Settings</h3>
              </div>
              <button
                type="button"
                onClick={() => setShowSettingsModal(false)}
                className="p-1 rounded-lg hover:bg-slate-100 dark:hover:bg-[#182234] text-slate-400 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            {/* Time Window */}
            <div>
              <label className="text-xs font-bold text-slate-700 dark:text-slate-300 mb-2 block">
                Time Horizon (Date Range)
              </label>
              <div className="grid grid-cols-3 gap-2">
                {[
                  { id: '24h', label: 'Last 24 Hours' },
                  { id: '7d', label: 'Last 7 Days' },
                  { id: 'all', label: 'All Time' },
                ].map(opt => (
                  <button
                    key={opt.id}
                    type="button"
                    onClick={() => setTriggerConfig(prev => ({ ...prev, dateRange: opt.id }))}
                    className={`py-2 px-3 rounded-xl text-xs font-semibold border transition-all cursor-pointer ${
                      triggerConfig.dateRange === opt.id
                        ? 'bg-blue-600 text-white border-blue-600 shadow-xs font-bold'
                        : 'bg-slate-50 dark:bg-[#101726] border-slate-200 dark:border-[#233048] text-slate-700 dark:text-slate-300'
                    }`}
                  >
                    {opt.label}
                  </button>
                ))}
              </div>
            </div>

            {/* Scope */}
            <div>
              <label className="text-xs font-bold text-slate-700 dark:text-slate-300 mb-2 block">
                Inbox Scope
              </label>
              <div className="grid grid-cols-2 gap-2">
                {[
                  { id: 'inbox', label: 'All Inbox' },
                  { id: 'unread', label: 'Unread Only' },
                ].map(opt => (
                  <button
                    key={opt.id}
                    type="button"
                    onClick={() => setTriggerConfig(prev => ({ ...prev, scope: opt.id }))}
                    className={`py-2 px-3 rounded-xl text-xs font-semibold border transition-all cursor-pointer ${
                      triggerConfig.scope === opt.id
                        ? 'bg-blue-600 text-white border-blue-600 shadow-xs font-bold'
                        : 'bg-slate-50 dark:bg-[#101726] border-slate-200 dark:border-[#233048] text-slate-700 dark:text-slate-300'
                    }`}
                  >
                    {opt.label}
                  </button>
                ))}
              </div>
            </div>

            {/* Batch Size */}
            <div>
              <label className="text-xs font-bold text-slate-700 dark:text-slate-300 mb-2 block">
                Max Messages to Process
              </label>
              <div className="grid grid-cols-3 gap-2">
                {[
                  { val: 10, label: '10 Emails' },
                  { val: 25, label: '25 Emails' },
                  { val: 50, label: '50 Emails' },
                ].map(opt => (
                  <button
                    key={opt.val}
                    type="button"
                    onClick={() => setTriggerConfig(prev => ({ ...prev, batchSize: opt.val }))}
                    className={`py-2 px-3 rounded-xl text-xs font-semibold border transition-all cursor-pointer ${
                      triggerConfig.batchSize === opt.val
                        ? 'bg-blue-600 text-white border-blue-600 shadow-xs font-bold'
                        : 'bg-slate-50 dark:bg-[#101726] border-slate-200 dark:border-[#233048] text-slate-700 dark:text-slate-300'
                    }`}
                  >
                    {opt.label}
                  </button>
                ))}
              </div>
            </div>

            {/* Actions */}
            <div className="pt-2 flex items-center justify-end gap-2">
              <button
                type="button"
                onClick={() => setShowSettingsModal(false)}
                className="px-4 py-2 rounded-xl border border-slate-200 dark:border-[#233048] text-xs font-semibold text-slate-600 dark:text-slate-300"
              >
                Close
              </button>
              <button
                type="button"
                onClick={() => {
                  setShowSettingsModal(false)
                  handleTriggerRun()
                }}
                className="px-4 py-2 rounded-xl bg-blue-600 hover:bg-blue-500 text-white text-xs font-bold shadow-xs flex items-center gap-1.5"
              >
                <Play className="w-3.5 h-3.5 fill-current" />
                <span>Save & Run Workflow</span>
              </button>
            </div>
          </div>
        </div>
      )}

      {/* ── Email Detail Modal ── */}
      {detailModalEmail && (
        <EmailDetailModal
          email={detailModalEmail}
          onClose={() => setDetailModalEmail(null)}
          onArchive={(email) => {
            handleArchive(email)
            setDetailModalEmail(null)
          }}
          onMarkRead={(email) => {
            handleMarkRead(email)
            setDetailModalEmail(null)
          }}
          onDraftReply={(email) => {
            setDetailModalEmail(null)
            setDraftModalEmail(email)
          }}
        />
      )}

      {/* ── Email Draft Modal ── */}
      {draftModalEmail && (
        <EmailDraftModal
          email={draftModalEmail}
          isOpen={Boolean(draftModalEmail)}
          onClose={() => setDraftModalEmail(null)}
          onSaveDraft={handleSaveDraft}
          onSendEmail={handleSendEmail}
          onApproveAndStage={handleApproveAndStage}
          savingDraft={savingDraft}
          sendingEmail={sendingEmail}
        />
      )}
    </div>
  )
}
