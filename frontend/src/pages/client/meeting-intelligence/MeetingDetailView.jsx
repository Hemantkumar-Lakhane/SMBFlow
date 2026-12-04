// frontend/src/pages/client/meeting-intelligence/MeetingDetailView.jsx
// Clean, business-oriented Meeting Details view with Follow-up Email HITL,
// Next Steps, Relationship Context, Contact Background, Next Meeting Prep, and Transcript.

import React, { useState, useEffect } from 'react'
import {
  ArrowLeft, Calendar, Check, CheckCircle2, ChevronDown, ChevronRight,
  Clock, Copy, Download, Edit3, ExternalLink, FileText, Globe, Inbox,
  Loader2, Mail, MessageSquare, Mic, Plus, RefreshCw, RotateCcw,
  Send, Sliders, User, Users, Video, AlertCircle
} from 'lucide-react'
import {
  formatMeetingDate,
  formatFileSize,
  getSourceLabel,
  getDraftStatusMeta,
} from './meetingUtils'

function TonePill({ tone = 'slate', children }) {
  const styles = {
    emerald: 'bg-emerald-50 dark:bg-emerald-950/50 text-emerald-700 dark:text-emerald-300 border-emerald-200 dark:border-emerald-800/70',
    blue: 'bg-blue-50 dark:bg-blue-950/50 text-blue-700 dark:text-blue-300 border-blue-200 dark:border-blue-800/70',
    amber: 'bg-amber-50 dark:bg-amber-950/50 text-amber-700 dark:text-amber-300 border-amber-200 dark:border-amber-800/70',
    rose: 'bg-rose-50 dark:bg-rose-950/50 text-rose-700 dark:text-rose-300 border-rose-200 dark:border-rose-800/70',
    slate: 'bg-slate-100 dark:bg-[#182234] text-slate-600 dark:text-slate-300 border-slate-200 dark:border-[#233048]',
  }
  return (
    <span className={`inline-flex items-center px-2 py-0.5 rounded-md text-xs font-medium border ${styles[tone] || styles.slate}`}>
      {children}
    </span>
  )
}

export default function MeetingDetailView({
  meeting,
  runsHistory = [],
  onSelectMeeting,
  onBackToList,
  onAddMeeting,
  onEditAndRerun,
  onRetry,
  onDraftAction,
  draftActionLoading = false,
  draftToast = null,
  onOpenActionCenter,
  onConnectGoogle,
  onRefreshMeeting,
  synthesizing = false,
  api,
}) {
  const [activeTab, setActiveTab] = useState('overview') // 'overview' | 'relationship' | 'transcript'
  const [copiedTranscript, setCopiedTranscript] = useState(false)
  const [copiedSubject, setCopiedSubject] = useState(false)
  const [copiedBody, setCopiedBody] = useState(false)
  const [showProcessingLog, setShowProcessingLog] = useState(false)

  // Follow-up draft editing state
  const [editingDraft, setEditingDraft] = useState(false)
  const [draftSubjectEdit, setDraftSubjectEdit] = useState('')
  const [draftBodyEdit, setDraftBodyEdit] = useState('')
  const [draftRecipientEdit, setDraftRecipientEdit] = useState('')
  const [inlineRecipientEmail, setInlineRecipientEmail] = useState('')
  const [snoozeOpen, setSnoozeOpen] = useState(false)
  const [draftLocalError, setDraftLocalError] = useState('')

  // Contact research state (POST /contact-research)
  const [researchData, setResearchData] = useState(meeting?.contactResearch || null)
  const [researchLoading, setResearchLoading] = useState(false)
  const [researchError, setResearchError] = useState('')

  // Next Meeting Prep state (POST /meeting-prep)
  const [prepData, setPrepData] = useState(meeting?.meetingPrep || null)
  const [prepFormOpen, setPrepFormOpen] = useState(false)
  const [prepLoading, setPrepLoading] = useState(false)
  const [prepError, setPrepError] = useState('')
  const [prepForm, setPrepForm] = useState({
    title: '',
    date: '',
    startTime: '10:00',
    endTime: '10:30',
    timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC',
  })

  // Export relationship memory state
  const [exportingMemory, setExportingMemory] = useState(false)

  useEffect(() => {
    setEditingDraft(false)
    setSnoozeOpen(false)
    setDraftLocalError('')
    setInlineRecipientEmail(meeting?.followupDraft?.recipient_email || '')
    setResearchData(meeting?.contactResearch || null)
    setResearchError('')
    setPrepData(meeting?.meetingPrep || null)
    setPrepError('')
    setPrepFormOpen(false)
    const defaultTitle = meeting?.objective
      ? `Follow-up: ${meeting.objective}`
      : 'Follow-up Meeting'
    const nextDate = new Date(Date.now() + 2 * 24 * 60 * 60 * 1000).toISOString().split('T')[0]
    setPrepForm((prev) => ({
      ...prev,
      title: defaultTitle,
      date: prev.date || nextDate,
    }))
  }, [meeting?.runId])

  if (!meeting) return null

  const title = meeting.objective || meeting.conversationData?.conversation_title || 'Meeting Summary'
  const contactName =
    meeting.centralMemory?.contact_name ||
    meeting.conversationData?.contact_name ||
    meeting.contact_name ||
    'Meeting Participants'
  const meetingDate = formatMeetingDate(
    meeting.conversationData?.conversation_date || meeting.timestamp
  )
  const meetingType = meeting.conversationData?.conversation_type || 'Online Meeting'
  const language = meeting.detectedLanguage || meeting.conversationData?.language || 'English'
  const sourceLabel = getSourceLabel(meeting)

  const extraction = meeting.extraction || null
  const centralMemory = meeting.centralMemory || null
  const actions = meeting.actions || null
  const draft = meeting.followupDraft || null

  const ourCommitments = actions?.our_commitments || []
  const contactCommitments = actions?.contact_commitments || []
  const fallbackCommitments = !actions && extraction?.commitments ? extraction.commitments : []
  const suggestedActions = actions?.ai_suggestions || extraction?.suggested_actions || []
  const openQuestions = actions?.open_questions?.length
    ? actions.open_questions.map((q) => (typeof q === 'string' ? q : q.question))
    : extraction?.open_questions || []
  const historicalCommitments = actions?.historical_commitments || []
  const people = extraction?.people || []

  const copyText = (txt, setFlag) => {
    if (!txt) return
    navigator.clipboard?.writeText(txt)
    setFlag(true)
    setTimeout(() => setFlag(false), 2000)
  }

  const handleOpenEditDraft = () => {
    if (!draft) return
    setDraftSubjectEdit(draft.subject || '')
    setDraftBodyEdit(draft.body || '')
    setDraftRecipientEdit(draft.recipient_email || inlineRecipientEmail || '')
    setDraftLocalError('')
    setEditingDraft(true)
  }

  const handleSaveDraftEdit = async () => {
    if (!draftSubjectEdit.trim() || !draftBodyEdit.trim()) {
      setDraftLocalError('Subject and email body cannot be empty.')
      return
    }
    setDraftLocalError('')
    const extra = {
      subject: draftSubjectEdit.trim(),
      body: draftBodyEdit.trim(),
    }
    if (draftRecipientEdit.trim()) {
      extra.recipient_email = draftRecipientEdit.trim()
    }
    await onDraftAction('edit', extra)
    if (draftRecipientEdit.trim()) {
      setInlineRecipientEmail(draftRecipientEdit.trim())
    }
    setEditingDraft(false)
  }

  const handleApproveDraft = async () => {
    setDraftLocalError('')
    const emailToUse = (inlineRecipientEmail || draft?.recipient_email || '').trim()
    if (!emailToUse || !emailToUse.includes('@')) {
      setDraftLocalError('Please enter a valid recipient email address before approving and sending.')
      return
    }
    await onDraftAction('approve', { recipient_email: emailToUse })
  }

  const handleRunContactResearch = async (forceRefresh = false) => {
    if (!api || !meeting.runId) return
    setResearchLoading(true)
    setResearchError('')
    try {
      const res = await api.post('/workflows/meeting-intelligence/contact-research', {
        instance_id: meeting.runId,
        force_refresh: forceRefresh,
      })
      setResearchData(res)
    } catch (err) {
      setResearchError(err?.response?.data?.detail || err?.message || 'Could not look up contact background.')
    } finally {
      setResearchLoading(false)
    }
  }

  const handleSchedulePrep = async (e, isReschedule = false) => {
    e.preventDefault()
    if (!api || !meeting.runId) return
    setPrepLoading(true)
    setPrepError('')
    try {
      const startIso = `${prepForm.date}T${prepForm.startTime}:00`
      const endIso = `${prepForm.date}T${prepForm.endTime}:00`
      const endpoint = isReschedule
        ? '/workflows/meeting-intelligence/meeting-prep/reschedule'
        : '/workflows/meeting-intelligence/meeting-prep'
      const res = await api.post(endpoint, {
        instance_id: meeting.runId,
        meeting: {
          title: prepForm.title.trim() || 'Follow-up Meeting',
          start: startIso,
          end: endIso,
          timezone: prepForm.timezone || 'UTC',
          calendar_provider: 'google',
        },
      })
      setPrepData(res)
      setPrepFormOpen(false)
      if (onRefreshMeeting) onRefreshMeeting(meeting.runId)
    } catch (err) {
      setPrepError(err?.response?.data?.detail || err?.message || 'Could not schedule preparation block.')
    } finally {
      setPrepLoading(false)
    }
  }

  const handleCancelPrep = async () => {
    if (!api || !meeting.runId) return
    setPrepLoading(true)
    setPrepError('')
    try {
      const res = await api.post('/workflows/meeting-intelligence/meeting-prep/cancel', {
        instance_id: meeting.runId,
        reason: 'Cancelled by user from Meeting Details',
      })
      setPrepData((prev) => ({ ...(prev || {}), status: res?.status || 'cancelled', message: res?.message }))
      if (onRefreshMeeting) onRefreshMeeting(meeting.runId)
    } catch (err) {
      setPrepError(err?.response?.data?.detail || err?.message || 'Could not cancel prep block.')
    } finally {
      setPrepLoading(false)
    }
  }

  const handleExportMemory = async () => {
    if (!api) return
    setExportingMemory(true)
    try {
      const data = await api.get('/workflows/meeting-intelligence/central-memory/export')
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' })
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = `relationship-memory-${new Date().toISOString().slice(0, 10)}.json`
      a.click()
      URL.revokeObjectURL(url)
    } catch (err) {
      console.error('Export memory failed:', err)
    } finally {
      setExportingMemory(false)
    }
  }

  const draftMeta = draft ? getDraftStatusMeta(draft.status) : null
  const provenance = meeting.sourceProvenance || meeting.conversationData?.source_provenance
  const meetUrl = meeting.conversationData?.meet_url || provenance?.meet_url
  const recording = meeting.conversationData?.recording

  return (
    <div id="workflow-deliverables-container" className="space-y-5">
      {/* Top Navigation & Meeting Header */}
      <div className="bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] rounded-xl p-5 shadow-2xs space-y-4">
        <div className="flex items-center justify-between gap-3 flex-wrap">
          <button
            type="button"
            onClick={onBackToList}
            className="inline-flex items-center gap-1.5 text-sm font-medium text-slate-600 dark:text-slate-300 hover:text-slate-900 dark:hover:text-white transition-colors cursor-pointer"
          >
            <ArrowLeft className="w-4 h-4" />
            <span>All meetings</span>
          </button>

          <div className="flex items-center gap-2 flex-wrap">
            {runsHistory.length > 1 && (
              <select
                value={meeting.runId}
                onChange={(e) => {
                  const found = runsHistory.find((r) => (r.runId || r.instance_id) === e.target.value)
                  if (found && onSelectMeeting) onSelectMeeting(found)
                }}
                className="bg-slate-50 dark:bg-[#0b0f17] border border-slate-200 dark:border-[#233048] text-slate-700 dark:text-slate-200 text-xs font-medium rounded-lg px-2.5 py-1.5 focus:outline-none cursor-pointer max-w-[240px]"
              >
                {runsHistory.map((r) => (
                  <option key={r.runId || r.instance_id} value={r.runId || r.instance_id}>
                    {r.objective || r.conversationData?.conversation_title || 'Meeting'} ({formatMeetingDate(r.conversationData?.conversation_date || r.timestamp)})
                  </option>
                ))}
              </select>
            )}

            {onEditAndRerun && (
              <button
                type="button"
                onClick={onEditAndRerun}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-200 dark:border-[#233048] bg-white dark:bg-[#121826] hover:bg-slate-50 dark:hover:bg-[#182234] text-xs font-medium text-slate-700 dark:text-slate-200 transition-colors cursor-pointer"
              >
                <Sliders className="w-3.5 h-3.5" />
                <span>Edit inputs</span>
              </button>
            )}

            {onAddMeeting && (
              <button
                type="button"
                onClick={onAddMeeting}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-medium transition-colors cursor-pointer"
              >
                <Plus className="w-3.5 h-3.5" />
                <span>Add meeting</span>
              </button>
            )}
          </div>
        </div>

        <div className="space-y-2">
          <div className="flex items-start justify-between gap-3 flex-wrap">
            <h2 className="text-xl font-semibold text-slate-900 dark:text-white tracking-tight">
              {title}
            </h2>
            {draftMeta ? (
              <TonePill tone={draftMeta.tone}>{draftMeta.label}</TonePill>
            ) : meeting.status === 'failed' ? (
              <TonePill tone="rose">Needs attention</TonePill>
            ) : (
              <TonePill tone="emerald">Analyzed</TonePill>
            )}
          </div>

          <div className="flex items-center gap-3 text-xs text-slate-500 dark:text-slate-400 flex-wrap">
            <span className="inline-flex items-center gap-1.5 font-medium text-slate-700 dark:text-slate-200">
              <Users className="w-3.5 h-3.5 text-slate-400" />
              <span>{contactName}</span>
            </span>
            <span>•</span>
            <span className="inline-flex items-center gap-1.5">
              <Calendar className="w-3.5 h-3.5 text-slate-400" />
              <span>{meetingDate}</span>
            </span>
            <span>•</span>
            <span>{meetingType}</span>
            <span>•</span>
            <span className="inline-flex items-center gap-1">
              {sourceLabel === 'Google Meet' ? (
                <Video className="w-3.5 h-3.5 text-slate-400" />
              ) : sourceLabel === 'Audio recording' ? (
                <Mic className="w-3.5 h-3.5 text-slate-400" />
              ) : (
                <FileText className="w-3.5 h-3.5 text-slate-400" />
              )}
              <span>{sourceLabel}</span>
            </span>
            <span>•</span>
            <span>{language}</span>
          </div>
        </div>

        {/* Error banner if processing failed */}
        {meeting.status === 'failed' && (
          <div className="p-3.5 rounded-lg bg-rose-50 dark:bg-rose-950/40 border border-rose-200 dark:border-rose-900 flex items-center justify-between gap-3 flex-wrap">
            <div className="flex items-start gap-2.5 text-xs text-rose-800 dark:text-rose-200">
              <AlertCircle className="w-4 h-4 text-rose-600 dark:text-rose-400 shrink-0 mt-0.5" />
              <div>
                <div className="font-semibold">Meeting analysis did not finish</div>
                <p className="mt-0.5 text-rose-700 dark:text-rose-300">
                  {meeting.errorMessage || 'An error occurred while processing this meeting. You can edit the details and try again.'}
                </p>
              </div>
            </div>
            {onRetry && (
              <button
                type="button"
                onClick={onRetry}
                disabled={synthesizing}
                className="px-3 py-1.5 bg-rose-600 hover:bg-rose-700 text-white rounded-lg text-xs font-medium inline-flex items-center gap-1.5 cursor-pointer"
              >
                <RotateCcw className="w-3.5 h-3.5" />
                <span>Try again</span>
              </button>
            )}
          </div>
        )}

        {/* Section Tabs */}
        <div className="flex items-center gap-1 border-t border-slate-100 dark:border-[#1e293b] pt-3 -mb-1 overflow-x-auto">
          {[
            { id: 'overview', label: 'Summary & Next Steps' },
            { id: 'relationship', label: 'Relationship Context' },
            { id: 'transcript', label: 'Transcript' },
          ].map((tab) => (
            <button
              key={tab.id}
              type="button"
              onClick={() => setActiveTab(tab.id)}
              className={`px-3 py-1.5 rounded-lg text-xs font-medium transition-colors cursor-pointer whitespace-nowrap ${
                activeTab === tab.id
                  ? 'bg-slate-900 text-white dark:bg-slate-100 dark:text-slate-900'
                  : 'text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-[#182234]'
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>
      </div>

      {/* ── TAB 1: SUMMARY, NEXT STEPS & FOLLOW-UP EMAIL ── */}
      {activeTab === 'overview' && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
          {/* Left Column: Summary, Commitments, Suggestions, Questions, Participants */}
          <div className="lg:col-span-7 space-y-5">
            {/* Summary */}
            <section className="bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] rounded-xl p-5 shadow-2xs space-y-2.5">
              <h3 className="text-sm font-semibold text-slate-900 dark:text-white">
                Meeting summary
              </h3>
              {extraction?.summary ? (
                <p className="text-sm text-slate-700 dark:text-slate-300 leading-relaxed whitespace-pre-line">
                  {extraction.summary}
                </p>
              ) : (
                <p className="text-sm text-slate-500 dark:text-slate-400 italic">
                  No summary has been generated for this meeting yet.
                </p>
              )}
            </section>

            {/* Next Steps & Commitments */}
            <section className="bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] rounded-xl p-5 shadow-2xs space-y-5">
              <div className="flex items-center justify-between gap-2 flex-wrap">
                <div>
                  <h3 className="text-sm font-semibold text-slate-900 dark:text-white">
                    Next steps & commitments
                  </h3>
                  <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                    Agreed commitments are separated from optional recommendations.
                  </p>
                </div>
                {onOpenActionCenter && (
                  <button
                    type="button"
                    onClick={onOpenActionCenter}
                    className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border border-slate-200 dark:border-[#233048] text-xs font-medium text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-[#182234] cursor-pointer transition-colors"
                  >
                    <Inbox className="w-3.5 h-3.5 text-slate-500" />
                    <span>Open Action Center</span>
                  </button>
                )}
              </div>

              {/* Your Commitments */}
              <div className="space-y-2">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-semibold text-slate-700 dark:text-slate-200">
                    Your commitments ({ourCommitments.length})
                  </span>
                </div>
                {ourCommitments.length === 0 ? (
                  <p className="text-xs text-slate-500 dark:text-slate-400 py-2">
                    No commitments assigned to your team.
                  </p>
                ) : (
                  <div className="divide-y divide-slate-100 dark:divide-[#1e293b] border border-slate-200 dark:border-[#233048] rounded-lg overflow-hidden">
                    {ourCommitments.map((act, idx) => (
                      <div key={act.id || idx} className="p-3 bg-white dark:bg-[#121826] flex items-start justify-between gap-3">
                        <div className="space-y-1 min-w-0">
                          <div className="text-sm font-medium text-slate-900 dark:text-white">
                            {act.action}
                          </div>
                          <div className="flex items-center gap-2 text-xs text-slate-500 dark:text-slate-400 flex-wrap">
                            <span>Owner: {act.owner_display || 'Your team'}</span>
                            {(act.due_date_display || act.due_date) && (
                              <>
                                <span>•</span>
                                <span>Due {act.due_date_display || act.due_date}</span>
                              </>
                            )}
                          </div>
                        </div>
                        <TonePill tone="blue">Action item</TonePill>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {/* Waiting on Participant */}
              <div className="space-y-2">
                <span className="text-xs font-semibold text-slate-700 dark:text-slate-200 block">
                  Waiting on participant ({contactCommitments.length})
                </span>
                {contactCommitments.length === 0 ? (
                  <p className="text-xs text-slate-500 dark:text-slate-400 py-2">
                    Nothing pending from other participants.
                  </p>
                ) : (
                  <div className="divide-y divide-slate-100 dark:divide-[#1e293b] border border-slate-200 dark:border-[#233048] rounded-lg overflow-hidden">
                    {contactCommitments.map((act, idx) => (
                      <div key={act.id || idx} className="p-3 bg-white dark:bg-[#121826] flex items-start justify-between gap-3">
                        <div className="space-y-1 min-w-0">
                          <div className="text-sm font-medium text-slate-900 dark:text-white">
                            {act.action}
                          </div>
                          <div className="flex items-center gap-2 text-xs text-slate-500 dark:text-slate-400 flex-wrap">
                            <span>Owner: {act.owner_display || contactName}</span>
                            {(act.due_date_display || act.due_date) && (
                              <>
                                <span>•</span>
                                <span>Due {act.due_date_display || act.due_date}</span>
                              </>
                            )}
                          </div>
                        </div>
                        <TonePill tone="amber">Waiting</TonePill>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {/* Fallback commitments if Node 4 wasn't run */}
              {fallbackCommitments.length > 0 && (
                <div className="space-y-2">
                  <span className="text-xs font-semibold text-slate-700 dark:text-slate-200 block">
                    Agreed commitments ({fallbackCommitments.length})
                  </span>
                  <div className="divide-y divide-slate-100 dark:divide-[#1e293b] border border-slate-200 dark:border-[#233048] rounded-lg overflow-hidden">
                    {fallbackCommitments.map((cmt, idx) => (
                      <div key={idx} className="p-3 bg-white dark:bg-[#121826] space-y-1">
                        <div className="text-sm font-medium text-slate-900 dark:text-white">{cmt.commitment}</div>
                        <div className="text-xs text-slate-500 dark:text-slate-400">
                          Owner: {cmt.owner || 'Speaker'}
                          {cmt.due_date ? ` • Due ${cmt.due_date}` : ''}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* Suggested Next Steps (Recommendations) */}
              {suggestedActions.length > 0 && (
                <div className="space-y-2">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-semibold text-slate-700 dark:text-slate-200">
                      Suggested next steps ({suggestedActions.length})
                    </span>
                    <span className="text-[11px] text-slate-500 dark:text-slate-400">
                      Optional recommendations — not promised on the call
                    </span>
                  </div>
                  <div className="space-y-2">
                    {suggestedActions.map((sugg, idx) => (
                      <div
                        key={sugg.id || idx}
                        className="p-3 rounded-lg bg-slate-50/70 dark:bg-[#0e1420] border border-slate-200/80 dark:border-[#233048] space-y-1"
                      >
                        <div className="text-sm font-medium text-slate-900 dark:text-white">
                          {sugg.action}
                        </div>
                        {sugg.reason && (
                          <div className="text-xs text-slate-600 dark:text-slate-400">
                            {sugg.reason}
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* Open Questions */}
              {openQuestions.length > 0 && (
                <div className="space-y-2">
                  <span className="text-xs font-semibold text-slate-700 dark:text-slate-200 block">
                    Open questions ({openQuestions.length})
                  </span>
                  <ul className="space-y-1.5">
                    {openQuestions.map((q, idx) => (
                      <li
                        key={idx}
                        className="p-2.5 rounded-lg bg-slate-50/70 dark:bg-[#0e1420] border border-slate-200/80 dark:border-[#233048] text-xs text-slate-700 dark:text-slate-300 flex items-start gap-2"
                      >
                        <MessageSquare className="w-3.5 h-3.5 text-slate-400 shrink-0 mt-0.5" />
                        <span>{q}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </section>

            {/* Participants & Insights */}
            {people.length > 0 && (
              <section className="bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] rounded-xl p-5 shadow-2xs space-y-4">
                <h3 className="text-sm font-semibold text-slate-900 dark:text-white">
                  Participants & takeaways ({people.length})
                </h3>
                <div className="grid grid-cols-1 md:grid-cols-2 gap-3.5">
                  {people.map((person, pIdx) => (
                    <div
                      key={pIdx}
                      className="p-4 rounded-lg bg-slate-50/60 dark:bg-[#0e1420] border border-slate-200/80 dark:border-[#233048] space-y-2.5"
                    >
                      <div className="flex items-center gap-2 font-semibold text-sm text-slate-900 dark:text-white">
                        <User className="w-4 h-4 text-slate-400" />
                        <span>{person.name}</span>
                      </div>

                      {person.needs?.length > 0 && (
                        <div>
                          <div className="text-[11px] font-medium text-slate-500 dark:text-slate-400 mb-1">
                            Needs & pain points
                          </div>
                          <ul className="space-y-1 text-xs text-slate-700 dark:text-slate-300">
                            {person.needs.map((n, i) => (
                              <li key={i}>• {n}</li>
                            ))}
                          </ul>
                        </div>
                      )}

                      {person.interests?.length > 0 && (
                        <div>
                          <div className="text-[11px] font-medium text-slate-500 dark:text-slate-400 mb-1">
                            Interests
                          </div>
                          <ul className="space-y-1 text-xs text-slate-700 dark:text-slate-300">
                            {person.interests.map((it, i) => (
                              <li key={i}>• {it}</li>
                            ))}
                          </ul>
                        </div>
                      )}

                      {person.opportunities?.length > 0 && (
                        <div>
                          <div className="text-[11px] font-medium text-slate-500 dark:text-slate-400 mb-1">
                            Opportunities
                          </div>
                          <ul className="space-y-1 text-xs text-slate-700 dark:text-slate-300">
                            {person.opportunities.map((op, i) => (
                              <li key={i}>• {op}</li>
                            ))}
                          </ul>
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              </section>
            )}
          </div>

          {/* Right Column: Follow-up Email & Next Meeting Prep */}
          <div className="lg:col-span-5 space-y-5 lg:sticky lg:top-5">
            {/* Follow-up Email Card */}
            {draft ? (
              <section className="bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] rounded-xl p-5 shadow-2xs space-y-4">
                <div className="flex items-start justify-between gap-2 pb-3 border-b border-slate-100 dark:border-[#1e293b]">
                  <div className="flex items-center gap-2.5">
                    <div className="w-8 h-8 rounded-lg bg-blue-50 dark:bg-blue-950/60 border border-blue-200 dark:border-blue-800 flex items-center justify-center text-blue-600 dark:text-blue-400 shrink-0">
                      <Mail className="w-4 h-4" />
                    </div>
                    <div>
                      <h3 className="text-sm font-semibold text-slate-900 dark:text-white">
                        Follow-up email
                      </h3>
                      <p className="text-xs text-slate-500 dark:text-slate-400">
                        Review before sending — never sent automatically
                      </p>
                    </div>
                  </div>
                  <TonePill tone={draftMeta.tone}>{draftMeta.label}</TonePill>
                </div>

                {(draftToast || draftLocalError || draft.error_message) && (
                  <div
                    className={`p-3 rounded-lg border text-xs flex items-start gap-2 ${
                      draftLocalError || draft.error_message
                        ? 'bg-rose-50 dark:bg-rose-950/40 border-rose-200 dark:border-rose-900 text-rose-700 dark:text-rose-300'
                        : 'bg-blue-50 dark:bg-blue-950/40 border-blue-200 dark:border-blue-800 text-blue-800 dark:text-blue-200'
                    }`}
                  >
                    <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
                    <span>{draftLocalError || draft.error_message || draftToast}</span>
                  </div>
                )}

                {/* Connection Required Prompt */}
                {draft.status === 'connection_required' && (
                  <div className="p-3 rounded-lg bg-amber-50 dark:bg-amber-950/40 border border-amber-200 dark:border-amber-800 space-y-2">
                    <p className="text-xs text-amber-800 dark:text-amber-200 leading-relaxed">
                      Connect your Google / Gmail account to send this approved email directly from SMBFlow.
                    </p>
                    {onConnectGoogle && (
                      <button
                        type="button"
                        onClick={onConnectGoogle}
                        className="px-3 py-1.5 bg-amber-600 hover:bg-amber-700 text-white rounded-md text-xs font-medium inline-flex items-center gap-1.5 cursor-pointer"
                      >
                        <ExternalLink className="w-3.5 h-3.5" />
                        <span>Connect Google account</span>
                      </button>
                    )}
                  </div>
                )}

                {/* Sent Confirmation */}
                {draft.status === 'sent' && (
                  <div className="p-3 rounded-lg bg-emerald-50 dark:bg-emerald-950/40 border border-emerald-200 dark:border-emerald-800 text-xs text-emerald-800 dark:text-emerald-200 space-y-1">
                    <div className="font-semibold flex items-center gap-1.5">
                      <CheckCircle2 className="w-4 h-4 text-emerald-600" />
                      <span>Sent to {draft.sent_to || draft.recipient_email}</span>
                    </div>
                    {draft.sent_at && (
                      <div className="text-emerald-700 dark:text-emerald-300">
                        Sent {formatMeetingDate(draft.sent_at)}
                      </div>
                    )}
                  </div>
                )}

                {/* Snoozed Confirmation */}
                {draft.status === 'snoozed' && (
                  <div className="p-3 rounded-lg bg-slate-50 dark:bg-[#0e1420] border border-slate-200 dark:border-[#233048] text-xs text-slate-700 dark:text-slate-300 flex items-center gap-2">
                    <Clock className="w-4 h-4 text-slate-500 shrink-0" />
                    <span>Snoozed until {draft.snoozed_until || 'later'}</span>
                  </div>
                )}

                {/* Recipient Info */}
                {!editingDraft && (
                  <div className="space-y-1.5">
                    <div className="flex items-center justify-between text-xs">
                      <span className="text-slate-500 dark:text-slate-400 font-medium">To</span>
                      <span className="font-medium text-slate-800 dark:text-slate-200">
                        {draft.recipient_name || contactName}
                      </span>
                    </div>
                    {draft.status !== 'sent' && draft.status !== 'discarded' && (
                      <input
                        type="email"
                        value={inlineRecipientEmail}
                        onChange={(e) => {
                          setInlineRecipientEmail(e.target.value)
                          if (draftLocalError) setDraftLocalError('')
                        }}
                        placeholder="Enter recipient email address (e.g. name@company.com)"
                        className="w-full px-3 py-2 text-xs bg-slate-50/70 dark:bg-[#0b0f17] border border-slate-200 dark:border-[#233048] rounded-lg text-slate-900 dark:text-white placeholder-slate-400 focus:outline-none focus:border-blue-500"
                      />
                    )}
                  </div>
                )}

                {/* Subject & Body (Edit Mode vs Read Mode) */}
                {editingDraft ? (
                  <div className="space-y-3">
                    <div>
                      <label className="text-xs font-medium text-slate-700 dark:text-slate-300 block mb-1">
                        Recipient email
                      </label>
                      <input
                        type="email"
                        value={draftRecipientEdit}
                        onChange={(e) => setDraftRecipientEdit(e.target.value)}
                        placeholder="name@company.com"
                        className="w-full px-3 py-2 text-xs bg-slate-50 dark:bg-[#0b0f17] border border-slate-200 dark:border-[#233048] rounded-lg text-slate-900 dark:text-white focus:outline-none focus:border-blue-500"
                      />
                    </div>
                    <div>
                      <label className="text-xs font-medium text-slate-700 dark:text-slate-300 block mb-1">
                        Subject
                      </label>
                      <input
                        type="text"
                        value={draftSubjectEdit}
                        onChange={(e) => setDraftSubjectEdit(e.target.value)}
                        className="w-full px-3 py-2 text-xs bg-slate-50 dark:bg-[#0b0f17] border border-slate-200 dark:border-[#233048] rounded-lg text-slate-900 dark:text-white focus:outline-none focus:border-blue-500"
                      />
                    </div>
                    <div>
                      <label className="text-xs font-medium text-slate-700 dark:text-slate-300 block mb-1">
                        Message
                      </label>
                      <textarea
                        rows={10}
                        value={draftBodyEdit}
                        onChange={(e) => setDraftBodyEdit(e.target.value)}
                        className="w-full p-3 text-xs bg-slate-50 dark:bg-[#0b0f17] border border-slate-200 dark:border-[#233048] rounded-lg text-slate-900 dark:text-white leading-relaxed focus:outline-none focus:border-blue-500"
                      />
                    </div>
                    <div className="flex items-center justify-end gap-2">
                      <button
                        type="button"
                        onClick={() => setEditingDraft(false)}
                        className="px-3 py-1.5 rounded-lg text-xs font-medium text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-[#182234] cursor-pointer"
                      >
                        Cancel
                      </button>
                      <button
                        type="button"
                        disabled={draftActionLoading}
                        onClick={handleSaveDraftEdit}
                        className="px-3.5 py-1.5 rounded-lg text-xs font-medium bg-blue-600 hover:bg-blue-700 text-white cursor-pointer inline-flex items-center gap-1.5"
                      >
                        {draftActionLoading && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                        <span>Save changes</span>
                      </button>
                    </div>
                  </div>
                ) : (
                  <div className="space-y-3">
                    {/* Subject preview */}
                    <div className="p-3 rounded-lg bg-slate-50/70 dark:bg-[#0e1420] border border-slate-200/80 dark:border-[#233048] flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <div className="text-[11px] font-medium text-slate-500 dark:text-slate-400">Subject</div>
                        <div className="text-xs font-semibold text-slate-900 dark:text-white mt-0.5">
                          {draft.subject}
                        </div>
                      </div>
                      <button
                        type="button"
                        onClick={() => copyText(draft.subject, setCopiedSubject)}
                        className="p-1.5 rounded-md text-slate-400 hover:text-slate-700 dark:hover:text-slate-200 hover:bg-white dark:hover:bg-[#121826] cursor-pointer shrink-0"
                        title="Copy subject"
                      >
                        {copiedSubject ? <Check className="w-3.5 h-3.5 text-emerald-600" /> : <Copy className="w-3.5 h-3.5" />}
                      </button>
                    </div>

                    {/* Body preview */}
                    <div className="p-3.5 rounded-lg bg-slate-50/70 dark:bg-[#0e1420] border border-slate-200/80 dark:border-[#233048] space-y-2">
                      <div className="flex items-center justify-between">
                        <span className="text-[11px] font-medium text-slate-500 dark:text-slate-400">Message</span>
                        <button
                          type="button"
                          onClick={() => copyText(draft.body, setCopiedBody)}
                          className="inline-flex items-center gap-1 text-[11px] font-medium text-slate-500 hover:text-slate-800 dark:hover:text-slate-200 cursor-pointer"
                        >
                          {copiedBody ? <Check className="w-3 h-3 text-emerald-600" /> : <Copy className="w-3 h-3" />}
                          <span>{copiedBody ? 'Copied' : 'Copy'}</span>
                        </button>
                      </div>
                      <div className="text-xs text-slate-800 dark:text-slate-200 whitespace-pre-wrap leading-relaxed select-text max-h-[320px] overflow-y-auto pr-1">
                        {draft.body}
                      </div>
                    </div>

                    {/* Controls */}
                    {draft.status !== 'sent' && draft.status !== 'discarded' && (
                      <div className="pt-2 border-t border-slate-100 dark:border-[#1e293b] flex items-center justify-between gap-2 flex-wrap">
                        <div className="flex items-center gap-1.5">
                          <button
                            type="button"
                            disabled={draftActionLoading}
                            onClick={handleOpenEditDraft}
                            className="px-2.5 py-1.5 rounded-lg text-xs font-medium border border-slate-200 dark:border-[#233048] text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-[#182234] cursor-pointer inline-flex items-center gap-1"
                          >
                            <Edit3 className="w-3.5 h-3.5" />
                            <span>Edit</span>
                          </button>

                          <div className="relative">
                            <button
                              type="button"
                              disabled={draftActionLoading}
                              onClick={() => setSnoozeOpen((p) => !p)}
                              className="px-2.5 py-1.5 rounded-lg text-xs font-medium border border-slate-200 dark:border-[#233048] text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-[#182234] cursor-pointer inline-flex items-center gap-1"
                            >
                              <Clock className="w-3.5 h-3.5" />
                              <span>Snooze</span>
                            </button>
                            {snoozeOpen && (
                              <div className="absolute left-0 bottom-full mb-1 z-20 w-44 p-1 rounded-lg bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] shadow-lg text-xs space-y-0.5">
                                {['In 1 Hour', 'Tomorrow 9:00 AM', 'Next Monday'].map((opt) => (
                                  <button
                                    key={opt}
                                    type="button"
                                    onClick={() => {
                                      setSnoozeOpen(false)
                                      onDraftAction('snooze', { snoozed_until: opt })
                                    }}
                                    className="w-full text-left px-2.5 py-1.5 rounded-md hover:bg-slate-100 dark:hover:bg-[#182234] text-slate-700 dark:text-slate-200 cursor-pointer"
                                  >
                                    {opt}
                                  </button>
                                ))}
                              </div>
                            )}
                          </div>

                          <button
                            type="button"
                            disabled={draftActionLoading}
                            onClick={() => onDraftAction('discard')}
                            className="px-2.5 py-1.5 rounded-lg text-xs font-medium text-slate-500 hover:text-rose-600 hover:bg-rose-50 dark:hover:bg-rose-950/30 cursor-pointer transition-colors"
                          >
                            Discard
                          </button>
                        </div>

                        <button
                          type="button"
                          disabled={draftActionLoading}
                          onClick={handleApproveDraft}
                          className="px-3.5 py-1.5 rounded-lg text-xs font-medium bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white cursor-pointer inline-flex items-center gap-1.5 transition-colors"
                        >
                          {draftActionLoading ? (
                            <Loader2 className="w-3.5 h-3.5 animate-spin" />
                          ) : (
                            <Send className="w-3.5 h-3.5" />
                          )}
                          <span>
                            {draft.status === 'connection_required' ? 'Retry send' : 'Approve & send'}
                          </span>
                        </button>
                      </div>
                    )}
                  </div>
                )}
              </section>
            ) : (
              <section className="bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] rounded-xl p-5 shadow-2xs space-y-2">
                <h3 className="text-sm font-semibold text-slate-900 dark:text-white">Follow-up email</h3>
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  A follow-up draft will appear here once action items finish processing.
                </p>
              </section>
            )}

            {/* Prepare for Next Meeting (Node 5B) */}
            {actions && (
              <section className="bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] rounded-xl p-5 shadow-2xs space-y-3">
                <div className="flex items-center justify-between gap-2">
                  <div>
                    <h3 className="text-sm font-semibold text-slate-900 dark:text-white">
                      Prepare for next meeting
                    </h3>
                    <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                      Reserve a 30-minute prep brief on your calendar ahead of your follow-up call.
                    </p>
                  </div>
                  {!prepFormOpen && (!prepData || prepData.status === 'cancelled') && (
                    <button
                      type="button"
                      onClick={() => setPrepFormOpen(true)}
                      className="px-3 py-1.5 rounded-lg border border-slate-200 dark:border-[#233048] text-xs font-medium text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-[#182234] cursor-pointer shrink-0"
                    >
                      Schedule prep
                    </button>
                  )}
                </div>

                {prepError && (
                  <div className="p-2.5 rounded-lg bg-rose-50 dark:bg-rose-950/40 border border-rose-200 dark:border-rose-900 text-xs text-rose-700 dark:text-rose-300">
                    {prepError}
                  </div>
                )}

                {prepData && prepData.status && prepData.status !== 'cancelled' && !prepFormOpen && (
                  <div className="p-3.5 rounded-lg bg-slate-50/70 dark:bg-[#0e1420] border border-slate-200/80 dark:border-[#233048] space-y-2.5 text-xs">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-semibold text-slate-900 dark:text-white">
                        {prepData.prep_block?.meeting_title || 'Follow-up Meeting Prep'}
                      </span>
                      <TonePill tone={prepData.status === 'scheduled' ? 'emerald' : 'amber'}>
                        {prepData.status === 'scheduled'
                          ? 'Prep block scheduled'
                          : prepData.status === 'calendar_connection_required'
                          ? 'Calendar not connected'
                          : prepData.status === 'conflict_review_required'
                          ? 'Calendar conflict'
                          : prepData.status}
                      </TonePill>
                    </div>
                    {prepData.prep_block?.prep_start && (
                      <div className="text-slate-600 dark:text-slate-300">
                        Prep window: {formatMeetingDate(prepData.prep_block.prep_start)} ({prepData.prep_block.timezone || 'UTC'})
                      </div>
                    )}
                    {prepData.message && (
                      <p className="text-slate-500 dark:text-slate-400">{prepData.message}</p>
                    )}
                    <div className="flex items-center gap-2 pt-1">
                      <button
                        type="button"
                        onClick={() => setPrepFormOpen(true)}
                        className="px-2.5 py-1 rounded-md border border-slate-200 dark:border-[#233048] text-xs font-medium text-slate-700 dark:text-slate-200 hover:bg-white dark:hover:bg-[#121826] cursor-pointer"
                      >
                        Reschedule
                      </button>
                      <button
                        type="button"
                        disabled={prepLoading}
                        onClick={handleCancelPrep}
                        className="px-2.5 py-1 rounded-md text-xs font-medium text-slate-500 hover:text-rose-600 cursor-pointer"
                      >
                        Cancel prep
                      </button>
                    </div>
                  </div>
                )}

                {prepFormOpen && (
                  <form
                    onSubmit={(e) => handleSchedulePrep(e, Boolean(prepData && prepData.status !== 'cancelled'))}
                    className="space-y-3 pt-2 border-t border-slate-100 dark:border-[#1e293b]"
                  >
                    <div>
                      <label className="text-xs font-medium text-slate-700 dark:text-slate-300 block mb-1">
                        Upcoming meeting title
                      </label>
                      <input
                        type="text"
                        required
                        value={prepForm.title}
                        onChange={(e) => setPrepForm((p) => ({ ...p, title: e.target.value }))}
                        className="w-full px-3 py-1.5 text-xs bg-slate-50 dark:bg-[#0b0f17] border border-slate-200 dark:border-[#233048] rounded-lg text-slate-900 dark:text-white"
                      />
                    </div>
                    <div className="grid grid-cols-3 gap-2">
                      <div>
                        <label className="text-xs font-medium text-slate-700 dark:text-slate-300 block mb-1">
                          Date
                        </label>
                        <input
                          type="date"
                          required
                          value={prepForm.date}
                          onChange={(e) => setPrepForm((p) => ({ ...p, date: e.target.value }))}
                          className="w-full px-2 py-1.5 text-xs bg-slate-50 dark:bg-[#0b0f17] border border-slate-200 dark:border-[#233048] rounded-lg text-slate-900 dark:text-white"
                        />
                      </div>
                      <div>
                        <label className="text-xs font-medium text-slate-700 dark:text-slate-300 block mb-1">
                          Start
                        </label>
                        <input
                          type="time"
                          required
                          value={prepForm.startTime}
                          onChange={(e) => setPrepForm((p) => ({ ...p, startTime: e.target.value }))}
                          className="w-full px-2 py-1.5 text-xs bg-slate-50 dark:bg-[#0b0f17] border border-slate-200 dark:border-[#233048] rounded-lg text-slate-900 dark:text-white"
                        />
                      </div>
                      <div>
                        <label className="text-xs font-medium text-slate-700 dark:text-slate-300 block mb-1">
                          End
                        </label>
                        <input
                          type="time"
                          required
                          value={prepForm.endTime}
                          onChange={(e) => setPrepForm((p) => ({ ...p, endTime: e.target.value }))}
                          className="w-full px-2 py-1.5 text-xs bg-slate-50 dark:bg-[#0b0f17] border border-slate-200 dark:border-[#233048] rounded-lg text-slate-900 dark:text-white"
                        />
                      </div>
                    </div>
                    <div className="flex items-center justify-end gap-2">
                      <button
                        type="button"
                        onClick={() => setPrepFormOpen(false)}
                        className="px-3 py-1.5 text-xs font-medium text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-[#182234] rounded-lg cursor-pointer"
                      >
                        Cancel
                      </button>
                      <button
                        type="submit"
                        disabled={prepLoading}
                        className="px-3.5 py-1.5 text-xs font-medium bg-blue-600 hover:bg-blue-700 text-white rounded-lg cursor-pointer inline-flex items-center gap-1.5"
                      >
                        {prepLoading && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                        <span>Save prep block</span>
                      </button>
                    </div>
                  </form>
                )}
              </section>
            )}
          </div>
        </div>
      )}

      {/* ── TAB 2: RELATIONSHIP CONTEXT ── */}
      {activeTab === 'relationship' && (
        <div className="space-y-5">
          {centralMemory ? (
            <>
              {/* Contact Overview + Export */}
              <div className="bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] rounded-xl p-5 shadow-2xs flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                <div className="space-y-1">
                  <div className="flex items-center gap-2.5 flex-wrap">
                    <h3 className="text-base font-semibold text-slate-900 dark:text-white">
                      {centralMemory.contact_name}
                    </h3>
                    {centralMemory.contact_role && (
                      <span className="text-xs text-slate-500 dark:text-slate-400">
                        {centralMemory.contact_role}
                      </span>
                    )}
                    <TonePill tone="slate">
                      {centralMemory.total_conversations} {centralMemory.total_conversations === 1 ? 'conversation' : 'conversations'}
                    </TonePill>
                  </div>
                  <p className="text-xs text-slate-500 dark:text-slate-400">
                    Ongoing relationship notes built across every meeting with this contact.
                  </p>
                </div>

                <div className="flex items-center gap-2 shrink-0 flex-wrap">
                  <button
                    type="button"
                    onClick={() => handleRunContactResearch(Boolean(researchData))}
                    disabled={researchLoading}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-200 dark:border-[#233048] bg-white dark:bg-[#121826] hover:bg-slate-50 dark:hover:bg-[#182234] text-xs font-medium text-slate-700 dark:text-slate-200 cursor-pointer"
                  >
                    {researchLoading ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Globe className="w-3.5 h-3.5 text-slate-500" />}
                    <span>{researchData ? 'Refresh background' : 'Look up contact background'}</span>
                  </button>

                  <button
                    type="button"
                    onClick={handleExportMemory}
                    disabled={exportingMemory}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-200 dark:border-[#233048] bg-white dark:bg-[#121826] hover:bg-slate-50 dark:hover:bg-[#182234] text-xs font-medium text-slate-700 dark:text-slate-200 cursor-pointer"
                  >
                    <Download className="w-3.5 h-3.5 text-slate-500" />
                    <span>{exportingMemory ? 'Exporting...' : 'Export memory'}</span>
                  </button>
                </div>
              </div>

              {/* Public Contact Research Results */}
              {(researchData || researchError) && (
                <div className="bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] rounded-xl p-5 shadow-2xs space-y-3">
                  <div className="flex items-center justify-between gap-2">
                    <h4 className="text-sm font-semibold text-slate-900 dark:text-white">
                      Public contact background
                    </h4>
                    {researchData?.status && (
                      <TonePill tone={researchData.status === 'completed' ? 'emerald' : 'slate'}>
                        {researchData.status === 'research_unavailable'
                          ? 'Search integration not configured'
                          : researchData.status === 'no_results'
                          ? 'No public matches'
                          : 'Verified results'}
                      </TonePill>
                    )}
                  </div>

                  {researchError && (
                    <p className="text-xs text-rose-600 dark:text-rose-400">{researchError}</p>
                  )}

                  {researchData?.message && (
                    <p className="text-xs text-slate-600 dark:text-slate-300">{researchData.message}</p>
                  )}

                  {researchData?.verified_facts?.length > 0 && (
                    <div className="space-y-2">
                      <div className="text-xs font-medium text-slate-700 dark:text-slate-300">Verified findings</div>
                      <div className="space-y-1.5">
                        {researchData.verified_facts.map((fact, idx) => (
                          <div key={idx} className="p-2.5 rounded-lg bg-slate-50 dark:bg-[#0e1420] border border-slate-200/80 dark:border-[#233048] text-xs space-y-1">
                            <div className="font-medium text-slate-900 dark:text-white">{fact.title || fact.fact || fact.summary}</div>
                            {fact.snippet && <div className="text-slate-600 dark:text-slate-400">{fact.snippet}</div>}
                            {fact.url && (
                              <a href={fact.url} target="_blank" rel="noreferrer" className="text-blue-600 dark:text-blue-400 hover:underline inline-flex items-center gap-1">
                                <span>Source</span>
                                <ExternalLink className="w-3 h-3" />
                              </a>
                            )}
                          </div>
                        ))}
                      </div>
                    </div>
                  )}

                  {researchData?.ai_talking_points?.length > 0 && (
                    <div className="space-y-1.5">
                      <div className="text-xs font-medium text-slate-700 dark:text-slate-300">Suggested talking points</div>
                      <ul className="space-y-1 text-xs text-slate-700 dark:text-slate-300">
                        {researchData.ai_talking_points.map((tp, idx) => (
                          <li key={idx}>• {typeof tp === 'string' ? tp : tp.point || tp.topic}</li>
                        ))}
                      </ul>
                    </div>
                  )}
                </div>
              )}

              {/* Remembered Insights 2x2 Grid */}
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                {[
                  { title: 'Key facts', items: centralMemory.facts || [] },
                  { title: 'Interests', items: centralMemory.interests || [] },
                  { title: 'Needs & pain points', items: centralMemory.needs || [] },
                  { title: 'Opportunities', items: centralMemory.opportunities || [] },
                ].map((group) => (
                  <div
                    key={group.title}
                    className="bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] rounded-xl p-4 shadow-2xs space-y-2.5"
                  >
                    <div className="flex items-center justify-between">
                      <h4 className="text-xs font-semibold text-slate-800 dark:text-slate-200">
                        {group.title}
                      </h4>
                      <span className="text-xs text-slate-400 tabular-nums">{group.items.length}</span>
                    </div>
                    {group.items.length === 0 ? (
                      <p className="text-xs text-slate-400 italic">None recorded yet</p>
                    ) : (
                      <ul className="space-y-1.5 text-xs text-slate-700 dark:text-slate-300">
                        {group.items.map((item, idx) => (
                          <li key={idx} className="leading-relaxed">
                            • {item.content}
                            {item.source_date && (
                              <span className="text-slate-400 ml-1">({item.source_date})</span>
                            )}
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                ))}
              </div>

              {/* Conversation History with this Contact */}
              {centralMemory.conversations?.length > 0 && (
                <div className="bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] rounded-xl p-5 shadow-2xs space-y-3">
                  <h4 className="text-sm font-semibold text-slate-900 dark:text-white">
                    Past conversations with {centralMemory.contact_name}
                  </h4>
                  <div className="divide-y divide-slate-100 dark:divide-[#1e293b]">
                    {centralMemory.conversations.map((c, idx) => (
                      <div key={idx} className="py-3 first:pt-0 last:pb-0 flex items-start justify-between gap-4">
                        <div className="space-y-0.5 min-w-0">
                          <div className="text-sm font-medium text-slate-900 dark:text-white">{c.title}</div>
                          {c.summary && (
                            <p className="text-xs text-slate-600 dark:text-slate-400 line-clamp-2">{c.summary}</p>
                          )}
                        </div>
                        <span className="text-xs text-slate-500 shrink-0">
                          {c.conversation_date || 'Recent'}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* Historical Commitments */}
              {(historicalCommitments.length > 0 || (centralMemory.commitments?.length || 0) > 0) && (
                <div className="bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] rounded-xl p-5 shadow-2xs space-y-3">
                  <h4 className="text-sm font-semibold text-slate-900 dark:text-white">
                    Commitments across meetings
                  </h4>
                  <div className="space-y-2">
                    {(historicalCommitments.length > 0 ? historicalCommitments : centralMemory.commitments).map((cmt, idx) => (
                      <div
                        key={cmt.id || idx}
                        className="p-3 rounded-lg bg-slate-50/70 dark:bg-[#0e1420] border border-slate-200/80 dark:border-[#233048] flex items-center justify-between gap-3 text-xs"
                      >
                        <div className="min-w-0">
                          <div className="font-medium text-slate-800 dark:text-slate-200">
                            {cmt.action || cmt.content}
                          </div>
                          {(cmt.source_date || cmt.details?.owner) && (
                            <div className="text-slate-500 mt-0.5">
                              {cmt.owner_display || cmt.details?.owner || ''}
                              {cmt.source_date ? ` • ${cmt.source_date}` : ''}
                            </div>
                          )}
                        </div>
                        {(cmt.due_date_display || cmt.due_date || cmt.details?.due_date) && (
                          <span className="text-slate-600 dark:text-slate-300 shrink-0">
                            Due {cmt.due_date_display || cmt.due_date || cmt.details?.due_date}
                          </span>
                        )}
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </>
          ) : (
            <div className="bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] rounded-xl p-8 text-center text-sm text-slate-500 dark:text-slate-400">
              Relationship context is not available for this meeting yet.
            </div>
          )}
        </div>
      )}

      {/* ── TAB 3: TRANSCRIPT & SOURCE DETAILS ── */}
      {activeTab === 'transcript' && (
        <div className="space-y-5">
          {/* Transcript Panel */}
          <div className="bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] rounded-xl p-5 shadow-2xs space-y-4">
            <div className="flex items-center justify-between gap-3 flex-wrap pb-3 border-b border-slate-100 dark:border-[#1e293b]">
              <div>
                <h3 className="text-sm font-semibold text-slate-900 dark:text-white">
                  Full transcript
                </h3>
                <div className="text-xs text-slate-500 dark:text-slate-400 mt-0.5 flex items-center gap-2 flex-wrap">
                  <span>Language: {language}</span>
                  {meetUrl && (
                    <>
                      <span>•</span>
                      <span>Google Meet: {meetUrl}</span>
                    </>
                  )}
                  {recording?.filename && recording?.type !== 'transcript_notes' && (
                    <>
                      <span>•</span>
                      <span>
                        File: {recording.filename}
                        {recording.size_bytes ? ` (${formatFileSize(recording.size_bytes)})` : ''}
                      </span>
                    </>
                  )}
                </div>
              </div>

              {meeting.transcriptText && (
                <button
                  type="button"
                  onClick={() => copyText(meeting.transcriptText, setCopiedTranscript)}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-200 dark:border-[#233048] bg-white dark:bg-[#121826] hover:bg-slate-50 dark:hover:bg-[#182234] text-xs font-medium text-slate-700 dark:text-slate-200 cursor-pointer"
                >
                  {copiedTranscript ? <Check className="w-3.5 h-3.5 text-emerald-600" /> : <Copy className="w-3.5 h-3.5" />}
                  <span>{copiedTranscript ? 'Copied' : 'Copy transcript'}</span>
                </button>
              )}
            </div>

            {meeting.transcriptText ? (
              <div className="text-sm text-slate-700 dark:text-slate-300 leading-relaxed whitespace-pre-wrap">
                {meeting.transcriptText}
              </div>
            ) : (
              <p className="text-sm text-slate-500 dark:text-slate-400 italic">
                Transcript is not available for this meeting.
              </p>
            )}
          </div>

          {/* Subtle Collapsible Processing Details */}
          {meeting.nodeExecution?.length > 0 && (
            <div className="bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] rounded-xl overflow-hidden">
              <button
                type="button"
                onClick={() => setShowProcessingLog((p) => !p)}
                className="w-full px-5 py-3 flex items-center justify-between text-xs font-medium text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-[#161f30] cursor-pointer"
              >
                <span>Processing details</span>
                <ChevronRight className={`w-4 h-4 text-slate-400 transition-transform ${showProcessingLog ? 'rotate-90' : ''}`} />
              </button>
              {showProcessingLog && (
                <div className="px-5 pb-4 pt-1 border-t border-slate-100 dark:border-[#1e293b] divide-y divide-slate-100 dark:divide-[#1e293b]">
                  {meeting.nodeExecution.map((step, idx) => (
                    <div key={step.id || idx} className="py-2.5 flex items-center justify-between gap-3 text-xs">
                      <div>
                        <div className="font-medium text-slate-800 dark:text-slate-200">{step.title}</div>
                        <div className="text-slate-500 dark:text-slate-400">{step.note}</div>
                      </div>
                      <span className="text-slate-500 dark:text-slate-400 shrink-0">{step.status}</span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  )
}
