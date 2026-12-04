// frontend/src/pages/client/meeting-intelligence/MeetingHomeView.jsx
// Clean Meeting Intelligence Home: Overview metrics, search & filters, and meeting list.

import React, { useState, useMemo } from 'react'
import {
  Search, Plus, Video, Mic, FileText, ChevronRight,
  CheckCircle2, AlertCircle, Clock, RefreshCw, Mail, Calendar
} from 'lucide-react'
import {
  formatMeetingDate,
  formatTimeShort,
  getSourceLabel,
  getRunStatusMeta,
} from './meetingUtils'

function StatusBadge({ meta }) {
  const toneClasses = {
    emerald: 'bg-emerald-50 dark:bg-emerald-950/50 text-emerald-700 dark:text-emerald-300 border-emerald-200 dark:border-emerald-800/70',
    blue: 'bg-blue-50 dark:bg-blue-950/50 text-blue-700 dark:text-blue-300 border-blue-200 dark:border-blue-800/70',
    amber: 'bg-amber-50 dark:bg-amber-950/50 text-amber-700 dark:text-amber-300 border-amber-200 dark:border-amber-800/70',
    rose: 'bg-rose-50 dark:bg-rose-950/50 text-rose-700 dark:text-rose-300 border-rose-200 dark:border-rose-800/70',
    slate: 'bg-slate-100 dark:bg-[#182234] text-slate-600 dark:text-slate-300 border-slate-200 dark:border-[#233048]',
  }
  return (
    <span className={`inline-flex items-center px-2 py-0.5 rounded-md text-xs font-medium border ${toneClasses[meta.tone] || toneClasses.slate}`}>
      {meta.label}
    </span>
  )
}

function SourceIcon({ source }) {
  if (source === 'Google Meet') return <Video className="w-3.5 h-3.5 text-slate-500 dark:text-slate-400" />
  if (source === 'Audio recording') return <Mic className="w-3.5 h-3.5 text-slate-500 dark:text-slate-400" />
  return <FileText className="w-3.5 h-3.5 text-slate-500 dark:text-slate-400" />
}

export default function MeetingHomeView({
  runs = [],
  loadingRuns = false,
  onRefreshRuns,
  onSelectMeeting,
  onAddMeeting,
  googleConnected = false,
  googleEmail = '',
  onConnectGoogle,
}) {
  const [searchQuery, setSearchQuery] = useState('')
  const [statusFilter, setStatusFilter] = useState('all')

  const stats = useMemo(() => {
    let pendingReviews = 0
    let totalCommitments = 0
    let sentCount = 0

    for (const r of runs) {
      if (r.followupDraft?.status === 'awaiting_review' || r.followupDraft?.status === 'connection_required') {
        pendingReviews += 1
      }
      if (r.followupDraft?.status === 'sent') {
        sentCount += 1
      }
      const ourCount = r.actions?.our_commitments?.length || 0
      const contactCount = r.actions?.contact_commitments?.length || 0
      totalCommitments += ourCount + contactCount
    }

    return {
      totalMeetings: runs.length,
      pendingReviews,
      totalCommitments,
      sentCount,
    }
  }, [runs])

  const filteredRuns = useMemo(() => {
    const q = searchQuery.trim().toLowerCase()
    return runs.filter((run) => {
      if (statusFilter === 'needs_review') {
        const st = run.followupDraft?.status
        if (st !== 'awaiting_review' && st !== 'connection_required') return false
      } else if (statusFilter === 'sent') {
        if (run.followupDraft?.status !== 'sent' && run.followupDraft?.status !== 'approved') return false
      } else if (statusFilter === 'completed') {
        if (run.status === 'failed') return false
        if (!run.extraction && !run.actions && run.status !== 'processed') return false
      } else if (statusFilter === 'failed') {
        if (run.status !== 'failed') return false
      }

      if (!q) return true
      const title = (run.objective || run.conversationData?.conversation_title || '').toLowerCase()
      const contact = (run.contact_name || run.conversationData?.contact_name || run.centralMemory?.contact_name || '').toLowerCase()
      const summary = (run.extraction?.summary || '').toLowerCase()
      return title.includes(q) || contact.includes(q) || summary.includes(q)
    })
  }, [runs, searchQuery, statusFilter])

  return (
    <div className="space-y-6">
      {/* Real Data Summary Strip */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <div className="bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] rounded-xl p-4">
          <div className="text-xs font-medium text-slate-500 dark:text-slate-400">Meetings captured</div>
          <div className="text-2xl font-semibold text-slate-900 dark:text-white mt-1 tabular-nums">
            {stats.totalMeetings}
          </div>
        </div>

        <div className="bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] rounded-xl p-4">
          <div className="text-xs font-medium text-slate-500 dark:text-slate-400">Follow-ups to review</div>
          <div className="text-2xl font-semibold text-slate-900 dark:text-white mt-1 tabular-nums">
            {stats.pendingReviews}
          </div>
        </div>

        <div className="bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] rounded-xl p-4">
          <div className="text-xs font-medium text-slate-500 dark:text-slate-400">Commitments tracked</div>
          <div className="text-2xl font-semibold text-slate-900 dark:text-white mt-1 tabular-nums">
            {stats.totalCommitments}
          </div>
        </div>

        <div className="bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] rounded-xl p-4 flex flex-col justify-between">
          <div className="text-xs font-medium text-slate-500 dark:text-slate-400">Google / Gmail account</div>
          {googleConnected ? (
            <div className="flex items-center gap-1.5 text-sm font-medium text-emerald-700 dark:text-emerald-400 mt-1 truncate">
              <CheckCircle2 className="w-4 h-4 shrink-0" />
              <span className="truncate">{googleEmail || 'Connected'}</span>
            </div>
          ) : (
            <button
              type="button"
              onClick={onConnectGoogle}
              className="mt-1 text-left text-sm font-medium text-blue-600 dark:text-blue-400 hover:underline cursor-pointer"
            >
              Connect Google account →
            </button>
          )}
        </div>
      </div>

      {/* Empty State for First-Time Users */}
      {!loadingRuns && runs.length === 0 ? (
        <div className="bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] rounded-xl p-8 sm:p-10 text-center space-y-6">
          <div className="max-w-md mx-auto space-y-2">
            <h2 className="text-base font-semibold text-slate-900 dark:text-white">
              Add your first meeting
            </h2>
            <p className="text-sm text-slate-500 dark:text-slate-400 leading-relaxed">
              Send the notetaker to a Google Meet call, upload a recording, or paste meeting notes to get an instant summary, commitments, and follow-up email draft.
            </p>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 max-w-2xl mx-auto text-left">
            <button
              type="button"
              onClick={() => onAddMeeting('google_meet')}
              className="p-4 rounded-xl border border-slate-200 dark:border-[#233048] hover:border-blue-400 dark:hover:border-blue-600 bg-slate-50/50 dark:bg-[#0e1420] transition-colors cursor-pointer space-y-2"
            >
              <Video className="w-4 h-4 text-blue-600 dark:text-blue-400" />
              <div className="text-sm font-medium text-slate-900 dark:text-white">Join Google Meet</div>
              <div className="text-xs text-slate-500 dark:text-slate-400">Send notetaker to record and summarize automatically.</div>
            </button>

            <button
              type="button"
              onClick={() => onAddMeeting('audio_upload')}
              className="p-4 rounded-xl border border-slate-200 dark:border-[#233048] hover:border-blue-400 dark:hover:border-blue-600 bg-slate-50/50 dark:bg-[#0e1420] transition-colors cursor-pointer space-y-2"
            >
              <Mic className="w-4 h-4 text-blue-600 dark:text-blue-400" />
              <div className="text-sm font-medium text-slate-900 dark:text-white">Upload recording</div>
              <div className="text-xs text-slate-500 dark:text-slate-400">Transcribe MP3, WAV, M4A, or MPEG audio files.</div>
            </button>

            <button
              type="button"
              onClick={() => onAddMeeting('paste_transcript')}
              className="p-4 rounded-xl border border-slate-200 dark:border-[#233048] hover:border-blue-400 dark:hover:border-blue-600 bg-slate-50/50 dark:bg-[#0e1420] transition-colors cursor-pointer space-y-2"
            >
              <FileText className="w-4 h-4 text-blue-600 dark:text-blue-400" />
              <div className="text-sm font-medium text-slate-900 dark:text-white">Paste notes</div>
              <div className="text-xs text-slate-500 dark:text-slate-400">Paste a transcript or try a sample conversation.</div>
            </button>
          </div>
        </div>
      ) : (
        /* Meetings List Card */
        <div className="bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] rounded-xl shadow-2xs overflow-hidden">
          {/* Search & Filters Toolbar */}
          <div className="p-4 border-b border-slate-200 dark:border-[#233048] flex flex-col md:flex-row md:items-center justify-between gap-3">
            <div className="relative flex-1 max-w-md">
              <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
              <input
                type="text"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Search by meeting title, contact, or summary..."
                className="w-full pl-9 pr-3 py-2 text-sm bg-slate-50/80 dark:bg-[#0b0f17] border border-slate-200 dark:border-[#233048] rounded-lg text-slate-900 dark:text-white placeholder-slate-400 focus:outline-none focus:border-blue-500"
              />
            </div>

            <div className="flex items-center gap-1.5 flex-wrap">
              {[
                { id: 'all', label: 'All' },
                { id: 'needs_review', label: 'Needs review' },
                { id: 'sent', label: 'Sent / Approved' },
                { id: 'completed', label: 'Completed' },
                { id: 'failed', label: 'Needs attention' },
              ].map((f) => (
                <button
                  key={f.id}
                  type="button"
                  onClick={() => setStatusFilter(f.id)}
                  className={`px-2.5 py-1.5 rounded-lg text-xs font-medium transition-colors cursor-pointer ${
                    statusFilter === f.id
                      ? 'bg-slate-900 text-white dark:bg-slate-100 dark:text-slate-900'
                      : 'text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-[#182234]'
                  }`}
                >
                  {f.label}
                </button>
              ))}

              {onRefreshRuns && (
                <button
                  type="button"
                  onClick={onRefreshRuns}
                  disabled={loadingRuns}
                  title="Refresh meetings"
                  className="p-1.5 rounded-lg text-slate-500 hover:text-slate-800 dark:hover:text-white hover:bg-slate-100 dark:hover:bg-[#182234] transition-colors cursor-pointer ml-1"
                >
                  <RefreshCw className={`w-4 h-4 ${loadingRuns ? 'animate-spin' : ''}`} />
                </button>
              )}
            </div>
          </div>

          {/* List Body */}
          {loadingRuns && runs.length === 0 ? (
            <div className="py-12 text-center text-sm text-slate-500 dark:text-slate-400">
              Loading meetings...
            </div>
          ) : filteredRuns.length === 0 ? (
            <div className="py-12 px-4 text-center space-y-2">
              <p className="text-sm font-medium text-slate-700 dark:text-slate-300">
                No matching meetings found
              </p>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                Try clearing your search or switching the status filter.
              </p>
            </div>
          ) : (
            <div className="divide-y divide-slate-100 dark:divide-[#1e293b]">
              {filteredRuns.map((run) => {
                const title = run.objective || run.conversationData?.conversation_title || 'Untitled Meeting'
                const contact =
                  run.centralMemory?.contact_name ||
                  run.contact_name ||
                  run.conversationData?.contact_name ||
                  'Participants'
                const dateLabel = formatMeetingDate(
                  run.conversationData?.conversation_date || run.timestamp
                )
                const timeLabel = formatTimeShort(run.timestamp)
                const source = getSourceLabel(run)
                const statusMeta = getRunStatusMeta(run)
                const ourCount = run.actions?.our_commitments?.length || 0
                const waitCount = run.actions?.contact_commitments?.length || 0
                const summarySnippet = run.extraction?.summary || ''

                return (
                  <button
                    key={run.runId || run.instance_id}
                    type="button"
                    onClick={() => onSelectMeeting(run)}
                    className="w-full text-left px-5 py-4 hover:bg-slate-50/90 dark:hover:bg-[#161f30]/60 transition-colors cursor-pointer flex items-start justify-between gap-4 group"
                  >
                    <div className="min-w-0 flex-1 space-y-1.5">
                      <div className="flex items-center gap-2.5 flex-wrap">
                        <span className="text-sm font-semibold text-slate-900 dark:text-white group-hover:text-blue-600 dark:group-hover:text-blue-400 transition-colors truncate">
                          {title}
                        </span>
                        <StatusBadge meta={statusMeta} />
                      </div>

                      <div className="flex items-center gap-3 text-xs text-slate-500 dark:text-slate-400 flex-wrap">
                        <span className="font-medium text-slate-700 dark:text-slate-300">{contact}</span>
                        <span>•</span>
                        <span className="inline-flex items-center gap-1">
                          <Calendar className="w-3.5 h-3.5 text-slate-400" />
                          <span>{dateLabel}{timeLabel ? `, ${timeLabel}` : ''}</span>
                        </span>
                        <span>•</span>
                        <span className="inline-flex items-center gap-1">
                          <SourceIcon source={source} />
                          <span>{source}</span>
                        </span>
                      </div>

                      {summarySnippet && (
                        <p className="text-xs text-slate-600 dark:text-slate-400 line-clamp-1 leading-relaxed">
                          {summarySnippet}
                        </p>
                      )}
                    </div>

                    <div className="flex items-center gap-4 shrink-0 self-center">
                      {(ourCount > 0 || waitCount > 0) && (
                        <div className="hidden sm:flex items-center gap-2 text-xs text-slate-500 dark:text-slate-400">
                          {ourCount > 0 && (
                            <span className="px-2 py-0.5 rounded bg-slate-100 dark:bg-[#182234] text-slate-700 dark:text-slate-300 font-medium">
                              {ourCount} yours
                            </span>
                          )}
                          {waitCount > 0 && (
                            <span className="px-2 py-0.5 rounded bg-slate-100 dark:bg-[#182234] text-slate-700 dark:text-slate-300 font-medium">
                              {waitCount} waiting
                            </span>
                          )}
                        </div>
                      )}
                      <ChevronRight className="w-4 h-4 text-slate-400 group-hover:text-slate-700 dark:group-hover:text-slate-200 transition-colors" />
                    </div>
                  </button>
                )
              })}
            </div>
          )}
        </div>
      )}
    </div>
  )
}
