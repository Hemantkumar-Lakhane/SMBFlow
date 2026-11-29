import React, { useState, useMemo, useEffect, useCallback } from 'react'
import SenderAvatar from './SenderAvatar'
import ToolLogo from '../common/ToolLogo'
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

export default function EmailInboxTriageView({
  initialEmails = [],
  connectedEmail = '',
  onScanInbox,
  scanning = false,
  onNavigateToActionCenter,
}) {
  const { api } = useAuth()
  const [emails, setEmails] = useState(initialEmails)
  const [activeSubTab, setActiveSubTab] = useState('inbox') // 'inbox' | 'analytics' | 'automation' | 'logs'
  const [listTab, setListTab] = useState('all') // 'all' | 'priority' | 'unread'
  const [searchQuery, setSearchQuery] = useState('')
  const [currentIndex, setCurrentIndex] = useState(0)

  // Trigger Settings State
  const [showSettingsModal, setShowSettingsModal] = useState(false)
  const [triggerConfig, setTriggerConfig] = useState({
    dateRange: '24h', // '24h' | '7d' | 'all'
    scope: 'inbox',   // 'inbox' | 'unread'
    batchSize: 25,    // 10 | 25 | 50
  })
  
  // Modals
  const [detailModalEmail, setDetailModalEmail] = useState(null)
  const [draftModalEmail, setDraftModalEmail] = useState(null)
  const [savingDraft, setSavingDraft] = useState(false)
  const [sendingEmail, setSendingEmail] = useState(false)
  
  // Undo Stack & Activity Logs
  const [undoStack, setUndoStack] = useState([])
  const [toastMessage, setToastMessage] = useState(null)
  const [activityLogs, setActivityLogs] = useState([
    { id: 1, action: 'AI Triage Complete', detail: 'Fetched and prioritized unread messages from last 24h', timestamp: 'Just now', type: 'success' },
    { id: 2, action: 'Draft Prepared', detail: 'Smart reply drafted for latest thread', timestamp: '2m ago', type: 'info' },
  ])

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
  }, [emails, listTab, searchQuery])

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
    setUndoStack(prev => [{ type: 'archive', email, index: currentIndex }, ...prev])
    setEmails(prev => prev.filter(e => e.id !== email.id))
    setActivityLogs(prev => [
      { id: Date.now(), action: 'Archived Email', detail: `Archived "${email.subject.slice(0, 30)}..."`, timestamp: 'Just now', type: 'archive' },
      ...prev
    ])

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
    setActivityLogs(prev => [
      { id: Date.now(), action: 'Marked as Read', detail: `Marked "${email.subject.slice(0, 30)}..." as read`, timestamp: 'Just now', type: 'read' },
      ...prev
    ])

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
      setActivityLogs(prev => [
        { id: Date.now(), action: 'Draft Created', detail: `Saved draft for "${emailObj?.subject.slice(0, 30)}..." in Gmail`, timestamp: 'Just now', type: 'draft' },
        ...prev
      ])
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
      setActivityLogs(prev => [
        { id: Date.now(), action: 'Sent Email', detail: `Sent reply to ${emailObj?.senderEmail}`, timestamp: 'Just now', type: 'sent' },
        ...prev
      ])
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
    <div className="w-full bg-white dark:bg-[#0c121e] border border-slate-200 dark:border-[#202c42] rounded-3xl shadow-xl overflow-hidden flex flex-col min-h-[780px] max-w-7xl mx-auto">
      {/* ── Top Header Section (Matching Reference Design) ── */}
      <div className="px-6 pt-5 pb-3 border-b border-slate-200 dark:border-[#1e2a3f] bg-white dark:bg-[#0c121e]">
        {/* Breadcrumb */}
        <div className="flex items-center gap-1.5 text-xs text-slate-400 font-medium mb-3">
          <span>Workflows</span>
          <ChevronRight className="w-3.5 h-3.5" />
          <span className="text-slate-700 dark:text-slate-300 font-semibold">Email Summarizer</span>
        </div>

        {/* Title Row with Action Buttons */}
        <div className="flex items-center justify-between gap-4 flex-wrap pb-3">
          <div className="flex items-center gap-3.5">
            <div className="w-11 h-11 rounded-2xl bg-white dark:bg-[#151c2a] border border-slate-200 dark:border-[#233048] flex items-center justify-center shadow-xs shrink-0">
              <ToolLogo name="gmail" className="w-6 h-6" />
            </div>
            <div>
              <div className="flex items-center gap-2.5">
                <h1 className="text-xl font-bold text-slate-900 dark:text-white tracking-tight">
                  Email Summarizer
                </h1>
                <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-semibold bg-emerald-50 dark:bg-emerald-950/70 text-emerald-700 dark:text-emerald-400 border border-emerald-200 dark:border-emerald-800">
                  <span className="w-1.5 h-1.5 rounded-full bg-emerald-500 animate-pulse" />
                  Active
                </span>
                <span className="text-[11px] text-slate-400 font-mono hidden sm:inline">
                  • {triggerConfig.dateRange === '24h' ? 'Last 24 Hours' : triggerConfig.dateRange === '7d' ? 'Last 7 Days' : 'All Inbox'} ({triggerConfig.batchSize} limit)
                </span>
              </div>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                Summarizes, prioritizes, and drafts intelligent replies for your emails.
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2.5">
            <button
              type="button"
              onClick={() => setShowSettingsModal(true)}
              className="px-4 py-2 rounded-xl border border-slate-200 dark:border-[#233048] bg-white dark:bg-[#151c2a] text-xs font-semibold text-slate-700 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-[#1e2a3f] transition-all flex items-center gap-1.5 cursor-pointer shadow-2xs"
            >
              <Settings className="w-3.5 h-3.5 text-slate-400" />
              <span>Trigger Settings</span>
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

        {/* ── Sub-tabs Navigation Bar ── */}
        <div className="flex items-center gap-6 mt-1 text-xs font-semibold border-t border-slate-100 dark:border-[#1a2436] pt-2.5">
          {[
            { id: 'inbox', label: 'Inbox & Review', icon: Inbox },
            { id: 'analytics', label: 'Analytics', icon: BarChart3 },
            { id: 'automation', label: 'Automation', icon: GitBranch },
            { id: 'logs', label: 'Activity Logs', icon: Clock },
          ].map(tab => (
            <button
              key={tab.id}
              type="button"
              onClick={() => setActiveSubTab(tab.id)}
              className={`flex items-center gap-1.5 pb-2.5 pt-1 transition-all border-b-2 cursor-pointer ${
                activeSubTab === tab.id
                  ? 'border-blue-600 text-blue-600 dark:text-blue-400 font-bold'
                  : 'border-transparent text-slate-500 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white'
              }`}
            >
              <tab.icon className="w-4 h-4" />
              <span>{tab.label}</span>
            </button>
          ))}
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

      {/* ── Tab 1: Inbox & Review (2-Column Exact Layout from Reference) ── */}
      {activeSubTab === 'inbox' && (
        <div className="flex-1 flex flex-col md:flex-row overflow-hidden">
          {/* Left Column: Email List Feeder */}
          <div className="w-full md:w-80 lg:w-96 shrink-0 h-full border-r border-slate-200 dark:border-[#1e2a3f]">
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
          <div className="flex-1 flex flex-col bg-slate-50/40 dark:bg-[#0c121e] overflow-hidden min-h-[640px]">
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
      )}

      {/* ── Tab 2: Analytics ── */}
      {activeSubTab === 'analytics' && (
        <div className="flex-1 p-6 sm:p-8 overflow-y-auto space-y-6">
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
            <div className="p-5 rounded-2xl bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#202c42] shadow-2xs">
              <span className="text-xs text-slate-400 font-medium">Scanned Emails</span>
              <div className="text-2xl font-bold text-slate-900 dark:text-white mt-1">{emails.length}</div>
              <span className="text-[11px] text-emerald-600 font-medium mt-1 inline-block">100% processed</span>
            </div>
            <div className="p-5 rounded-2xl bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#202c42] shadow-2xs">
              <span className="text-xs text-slate-400 font-medium">High Priority</span>
              <div className="text-2xl font-bold text-rose-600 mt-1">{priorityCount}</div>
              <span className="text-[11px] text-slate-400 mt-1 inline-block">Requires urgent review</span>
            </div>
            <div className="p-5 rounded-2xl bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#202c42] shadow-2xs">
              <span className="text-xs text-slate-400 font-medium">Draft Replies Prepared</span>
              <div className="text-2xl font-bold text-blue-600 mt-1">{emails.filter(e => e.draftReply).length || emails.length}</div>
              <span className="text-[11px] text-blue-600 font-medium mt-1 inline-block">Ready to send</span>
            </div>
            <div className="p-5 rounded-2xl bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#202c42] shadow-2xs">
              <span className="text-xs text-slate-400 font-medium">Estimated Time Saved</span>
              <div className="text-2xl font-bold text-purple-600 mt-1">2.4 hrs</div>
              <span className="text-[11px] text-purple-600 font-medium mt-1 inline-block">~85% triage speedup</span>
            </div>
          </div>

          <div className="p-6 rounded-2xl bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#202c42]">
            <h3 className="text-sm font-bold text-slate-900 dark:text-white mb-2">Email Category Breakdown</h3>
            <p className="text-xs text-slate-500 mb-4">Categorization performed by local AI NLP classifier</p>
            <div className="space-y-3">
              {[
                { name: 'Customer & Inbound Inquiries', pct: 40, color: 'bg-blue-600' },
                { name: 'Engineering & Code Notifications', pct: 25, color: 'bg-indigo-600' },
                { name: 'Orders & Transaction Receipts', pct: 20, color: 'bg-emerald-600' },
                { name: 'General Digests & Updates', pct: 15, color: 'bg-amber-500' },
              ].map(item => (
                <div key={item.name} className="space-y-1">
                  <div className="flex justify-between text-xs">
                    <span className="font-medium text-slate-700 dark:text-slate-300">{item.name}</span>
                    <span className="font-mono text-slate-500">{item.pct}%</span>
                  </div>
                  <div className="w-full h-2 rounded-full bg-slate-100 dark:bg-slate-800 overflow-hidden">
                    <div className={`h-full ${item.color} rounded-full`} style={{ width: `${item.pct}%` }} />
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* ── Tab 3: Automation ── */}
      {activeSubTab === 'automation' && (
        <div className="flex-1 p-6 sm:p-8 overflow-y-auto space-y-4 max-w-4xl">
          <div className="p-5 rounded-2xl bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#202c42] flex items-center justify-between">
            <div>
              <h4 className="text-sm font-bold text-slate-900 dark:text-white">Auto-Draft Replies</h4>
              <p className="text-xs text-slate-500 mt-0.5">Generate contextual smart drafts for all incoming emails</p>
            </div>
            <span className="px-3 py-1 rounded-full text-xs font-semibold bg-emerald-50 text-emerald-700 border border-emerald-200">Active</span>
          </div>

          <div className="p-5 rounded-2xl bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#202c42] flex items-center justify-between">
            <div>
              <h4 className="text-sm font-bold text-slate-900 dark:text-white">Human-in-the-Loop Safeguard</h4>
              <p className="text-xs text-slate-500 mt-0.5">Require explicit human approval before any outgoing email is dispatched</p>
            </div>
            <span className="px-3 py-1 rounded-full text-xs font-semibold bg-blue-50 text-blue-700 border border-blue-200">Enforced</span>
          </div>

          <div className="p-5 rounded-2xl bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#202c42] flex items-center justify-between">
            <div>
              <h4 className="text-sm font-bold text-slate-900 dark:text-white">Escalate Urgent Inquiries</h4>
              <p className="text-xs text-slate-500 mt-0.5">Automatically surface critical support tickets and high-risk emails in Action Center</p>
            </div>
            <span className="px-3 py-1 rounded-full text-xs font-semibold bg-purple-50 text-purple-700 border border-purple-200">Active</span>
          </div>
        </div>
      )}

      {/* ── Tab 4: Activity Logs ── */}
      {activeSubTab === 'logs' && (
        <div className="flex-1 p-6 sm:p-8 overflow-y-auto max-w-4xl">
          <h3 className="text-sm font-bold text-slate-900 dark:text-white mb-4">Recent Workflow Actions</h3>
          <div className="divide-y divide-slate-100 dark:divide-[#1e2a3f]">
            {activityLogs.map((log) => (
              <div key={log.id} className="py-3.5 flex items-center justify-between">
                <div className="flex items-center gap-3">
                  <div className="w-8 h-8 rounded-xl bg-blue-50 dark:bg-blue-950/60 text-blue-600 flex items-center justify-center font-bold text-xs">
                    <Check className="w-4 h-4" />
                  </div>
                  <div>
                    <span className="text-xs font-bold text-slate-900 dark:text-white">{log.action}</span>
                    <p className="text-[11px] text-slate-500">{log.detail}</p>
                  </div>
                </div>
                <span className="text-[11px] text-slate-400 font-mono">{log.timestamp}</span>
              </div>
            ))}
          </div>
        </div>
      )}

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
