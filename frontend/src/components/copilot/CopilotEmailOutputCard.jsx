import React, { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { ArrowUpRight, Copy, Check, ChevronDown, ChevronUp, Mail } from 'lucide-react'
import ToolLogo from '../common/ToolLogo'

export default function CopilotEmailOutputCard({ workflowOutput }) {
  const navigate = useNavigate()
  const [priorityFilter, setPriorityFilter] = useState('all')
  const [expandedId, setExpandedId] = useState(null)
  const [copiedId, setCopiedId] = useState(null)

  if (!workflowOutput || !Array.isArray(workflowOutput.emails)) return null

  const emails = workflowOutput.emails
  const kpis = workflowOutput.kpis || {}

  const filtered = emails.filter(e => {
    if (priorityFilter === 'all') return true
    const p = (e.priority || 'normal').toLowerCase()
    if (priorityFilter === 'high') return p === 'urgent' || p === 'high'
    if (priorityFilter === 'medium') return p === 'normal' || p === 'medium'
    if (priorityFilter === 'low') return p === 'low'
    return true
  })

  function handleCopyDraft(e, id, text) {
    e.stopPropagation()
    if (!text) return
    navigator.clipboard?.writeText(text)
    setCopiedId(id)
    setTimeout(() => setCopiedId(null), 1800)
  }

  function priorityPill(priority) {
    const p = (priority || 'normal').toLowerCase()
    if (p === 'urgent' || p === 'high') {
      return 'bg-rose-50 dark:bg-rose-950/60 text-rose-700 dark:text-rose-300 border-rose-200 dark:border-rose-800'
    }
    if (p === 'low') {
      return 'bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-400 border-slate-200 dark:border-slate-700'
    }
    return 'bg-amber-50 dark:bg-amber-950/60 text-amber-700 dark:text-amber-300 border-amber-200 dark:border-amber-800'
  }

  return (
    <div className="mt-3 rounded-2xl border border-slate-200 dark:border-[#233048] bg-slate-50/80 dark:bg-[#0d1320] overflow-hidden">
      {/* Header Summary */}
      <div className="px-4 py-3 border-b border-slate-200 dark:border-[#233048] bg-white dark:bg-[#121826] flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2.5">
          <div className="w-7 h-7 rounded-lg bg-slate-50 dark:bg-[#182234] border border-slate-200 dark:border-[#233048] flex items-center justify-center shrink-0">
            <ToolLogo name="gmail" className="w-4 h-4" />
          </div>
          <div>
            <div className="text-xs font-bold text-slate-900 dark:text-white">
              Gmail Triage Output {workflowOutput.connectedEmail ? `• ${workflowOutput.connectedEmail}` : ''}
            </div>
            <div className="text-[11px] text-slate-500 dark:text-slate-400">
              {kpis.scannedCount ?? emails.length} threads scanned • {kpis.urgentCount ?? 0} high priority • {kpis.draftsReadyCount ?? 0} drafts prepared
            </div>
          </div>
        </div>

        {/* Priority Filter Pills */}
        <div className="flex items-center gap-1 bg-slate-100 dark:bg-[#182234] p-0.5 rounded-lg border border-slate-200 dark:border-[#233048] text-[11px] font-semibold">
          {[
            { id: 'all', label: `All (${emails.length})` },
            { id: 'high', label: 'High' },
            { id: 'medium', label: 'Medium' },
            { id: 'low', label: 'Low' },
          ].map(tab => (
            <button
              key={tab.id}
              type="button"
              onClick={() => setPriorityFilter(tab.id)}
              className={`px-2 py-1 rounded-md transition-all cursor-pointer ${
                priorityFilter === tab.id
                  ? 'bg-white dark:bg-[#121826] text-blue-600 dark:text-blue-400 shadow-2xs'
                  : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white'
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>
      </div>

      {/* Scrollable Email Threads */}
      <div className="max-h-[400px] overflow-y-auto divide-y divide-slate-200/80 dark:divide-[#1e2a3f]">
        {filtered.length === 0 ? (
          <div className="p-6 text-center text-xs text-slate-500 dark:text-slate-400">
            No emails match this priority filter.
          </div>
        ) : (
          filtered.map((item, idx) => {
            const itemKey = item.id || `email-${idx}`
            const isExpanded = expandedId === itemKey
            const pLabel = item.priorityLabel || ((item.priority || 'normal').charAt(0).toUpperCase() + (item.priority || 'normal').slice(1))
            const bullets = Array.isArray(item.summaryBullets) ? item.summaryBullets : []

            return (
              <div key={itemKey} className="p-3.5 bg-white/70 dark:bg-[#101624] hover:bg-white dark:hover:bg-[#141c2e] transition-colors">
                <div
                  onClick={() => setExpandedId(isExpanded ? null : itemKey)}
                  className="flex items-start justify-between gap-3 cursor-pointer"
                >
                  <div className="min-w-0 space-y-1">
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className={`text-[10px] font-bold px-2 py-0.5 rounded-full border ${priorityPill(item.priority)}`}>
                        {pLabel}
                      </span>
                      <span className="text-xs font-bold text-slate-900 dark:text-white truncate">
                        {item.senderName || item.senderEmail || 'Sender'}
                      </span>
                      {item.category && (
                        <span className="text-[10px] text-slate-500 dark:text-slate-400 bg-slate-100 dark:bg-[#182234] px-1.5 py-0.5 rounded">
                          {item.category}
                        </span>
                      )}
                    </div>
                    <p className="text-xs font-semibold text-slate-800 dark:text-slate-200 truncate">
                      {item.subject}
                    </p>
                    {bullets.length > 0 ? (
                      <ul className="text-[11px] text-slate-600 dark:text-slate-300 space-y-0.5 list-disc list-inside">
                        {bullets.slice(0, 2).map((b, bIdx) => (
                          <li key={bIdx} className="truncate">{b}</li>
                        ))}
                      </ul>
                    ) : item.keyInsight ? (
                      <p className="text-[11px] text-slate-600 dark:text-slate-300 line-clamp-2">
                        {item.keyInsight}
                      </p>
                    ) : null}
                  </div>

                  <div className="flex items-center gap-1.5 shrink-0 text-slate-400 mt-0.5">
                    {item.draftReply && (
                      <span className="text-[10px] font-semibold text-blue-600 dark:text-blue-400 bg-blue-50 dark:bg-blue-950/60 border border-blue-200 dark:border-blue-800 px-2 py-0.5 rounded-md">
                        Draft Ready
                      </span>
                    )}
                    {isExpanded ? <ChevronUp className="w-4 h-4" /> : <ChevronDown className="w-4 h-4" />}
                  </div>
                </div>

                {isExpanded && (
                  <div className="mt-3 pt-3 border-t border-slate-200/80 dark:border-[#233048] space-y-2.5 text-xs">
                    {bullets.length > 0 && (
                      <div>
                        <p className="text-[10px] font-bold uppercase tracking-wider text-slate-400 mb-1">Action Items & Summary</p>
                        <ul className="space-y-1 text-[11px] text-slate-700 dark:text-slate-300 list-disc list-inside">
                          {bullets.map((b, bIdx) => (
                            <li key={bIdx}>{b}</li>
                          ))}
                        </ul>
                      </div>
                    )}

                    {item.draftReply && (
                      <div className="p-3 rounded-xl bg-slate-50 dark:bg-[#0b0f17] border border-slate-200 dark:border-[#233048]">
                        <div className="flex items-center justify-between gap-2 mb-1.5">
                          <span className="text-[10px] font-bold uppercase tracking-wider text-blue-600 dark:text-blue-400 flex items-center gap-1">
                            <Mail className="w-3 h-3" />
                            Suggested Draft Reply
                          </span>
                          <button
                            type="button"
                            onClick={(e) => handleCopyDraft(e, itemKey, item.draftReply)}
                            className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] text-[10px] font-semibold text-slate-700 dark:text-slate-300 hover:border-blue-400 cursor-pointer"
                          >
                            {copiedId === itemKey ? <Check className="w-3 h-3 text-emerald-500" /> : <Copy className="w-3 h-3" />}
                            <span>{copiedId === itemKey ? 'Copied' : 'Copy Draft'}</span>
                          </button>
                        </div>
                        <p className="text-[11px] text-slate-700 dark:text-slate-300 whitespace-pre-wrap leading-relaxed">
                          {item.draftReply}
                        </p>
                      </div>
                    )}
                  </div>
                )}
              </div>
            )
          })
        )}
      </div>

      {/* Footer Actions */}
      <div className="px-4 py-2.5 border-t border-slate-200 dark:border-[#233048] bg-white dark:bg-[#121826] flex flex-wrap items-center justify-between gap-2">
        <button
          type="button"
          onClick={() => navigate('/workflows/email_summarizer')}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 bg-blue-600 hover:bg-blue-500 text-white rounded-lg text-xs font-semibold transition-all cursor-pointer"
        >
          <span>Open Full Triage Workspace</span>
          <ArrowUpRight className="w-3.5 h-3.5" />
        </button>
        <button
          type="button"
          onClick={() => navigate('/escalations')}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 bg-slate-100 dark:bg-[#182234] hover:bg-slate-200 dark:hover:bg-[#233048] text-slate-700 dark:text-slate-300 rounded-lg text-xs font-semibold border border-slate-200 dark:border-[#233048] transition-all cursor-pointer"
        >
          <span>View in Action Center</span>
          <ArrowUpRight className="w-3.5 h-3.5 text-slate-400" />
        </button>
      </div>
    </div>
  )
}
