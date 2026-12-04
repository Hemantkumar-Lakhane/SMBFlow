/**
 * Execution Evidence & Compliance Audit Trail
 * Cryptographically hashed records of autonomous decisions, pipeline outputs,
 * and human authorization logs across all multi-agent workflows.
 */

import { useState, useEffect, useCallback } from 'react'
import { useNavigate } from 'react-router-dom'
import { FileSearch, Search } from 'lucide-react'
import { useAuth } from '../../contexts/AuthContext'
import { timeAgo, fmtCost } from '../../utils/helpers'

const POLL_MS = 15000

// ── Modal ─────────────────────────────────────────────────────────────────────
function Modal({ open, onClose, title, children }) {
  useEffect(() => {
    if (!open) return
    const h = e => { if (e.key === 'Escape') onClose() }
    document.addEventListener('keydown', h)
    return () => document.removeEventListener('keydown', h)
  }, [open, onClose])
  if (!open) return null
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
      <div className="absolute inset-0 bg-slate-950/60 backdrop-blur-xs" onClick={onClose} />
      <div className="relative bg-white dark:bg-[#121826] rounded-2xl shadow-2xl w-full max-w-2xl max-h-[90vh] flex flex-col border border-[#e6dfd5] dark:border-[#233048] transition-colors">
        <div className="flex items-center justify-between px-5 py-4 border-b border-[#e6dfd5] dark:border-[#233048] bg-[#faf8f5] dark:bg-[#0b0f17]/70 rounded-t-2xl">
          <h2 className="text-base font-bold text-stone-900 dark:text-white">{title}</h2>
          <button onClick={onClose} className="text-stone-400 hover:text-stone-600 dark:hover:text-slate-200 text-xl leading-none cursor-pointer">×</button>
        </div>
        <div className="p-5 overflow-y-auto flex-1">{children}</div>
      </div>
    </div>
  )
}

// ── Evidence Detail Modal ─────────────────────────────────────────────────────
function EvidenceModal({ artifact, open, onClose, api }) {
  const navigate = useNavigate()
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(false)

  useEffect(() => {
    if (!open || !artifact) return
    setLoading(true)
    api.get(`/evidence/${encodeURIComponent(artifact.filename)}/content`)
      .then(setData).catch(() => {}).finally(() => setLoading(false))
  }, [open, artifact?.filename])

  const d = data?.data || {}
  const outcome = d.outcome || {}

  return (
    <Modal open={open} onClose={onClose} title={artifact?.filename || 'Evidence'}>
      {loading ? (
        <div className="flex items-center justify-center h-40 text-stone-400 dark:text-slate-500">Loading…</div>
      ) : (
        <div className="space-y-4">
          {/* Metrics */}
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
            {[
              { label: 'Status', value: d.status || '—' },
              { label: 'Total Cost', value: d.total_cost_usd ? fmtCost(d.total_cost_usd) : '—' },
              { label: 'Tokens In', value: d.total_tokens_in?.toLocaleString() || '—' },
              { label: 'Workflow', value: d.workflow_name || artifact?.workflow_name || '—' },
            ].map(({ label, value }) => (
              <div key={label} className="bg-[#faf8f5] dark:bg-[#0b0f17] border border-[#e6dfd5] dark:border-[#233048] rounded-xl p-3">
                <p className="text-[10px] text-stone-500 dark:text-slate-400 mb-1 uppercase tracking-wider">{label}</p>
                <p className="text-sm font-semibold text-stone-900 dark:text-white truncate">{value}</p>
              </div>
            ))}
          </div>

          {/* Situation summary */}
          {outcome.situation_summary && (
            <div className="p-3 bg-amber-50/70 dark:bg-amber-950/30 border border-amber-200 dark:border-amber-800/50 rounded-xl">
              <p className="text-xs font-semibold text-amber-800 dark:text-amber-300 mb-1">Summary</p>
              <p className="text-sm text-stone-700 dark:text-slate-300">{outcome.situation_summary}</p>
            </div>
          )}

          {/* Step runs */}
          {(d.agent_runs || []).length > 0 && (
            <div>
              <p className="text-xs font-semibold text-stone-500 dark:text-slate-400 uppercase tracking-wider mb-2">Workflow Steps</p>
              <div className="space-y-2">
                {d.agent_runs.map((r, i) => (
                  <div key={i} className="flex items-center justify-between p-3 bg-[#faf8f5] dark:bg-[#0b0f17] rounded-xl border border-[#e6dfd5] dark:border-[#233048]">
                    <div>
                      <p className="text-sm font-medium text-stone-900 dark:text-white">{r.agent_type || r.node_id}</p>
                      <p className="text-xs text-stone-400 dark:text-slate-500 font-mono">{r.node_id}</p>
                    </div>
                    <div className="text-right text-xs text-stone-500 dark:text-slate-400">
                      <span className={r.status === 'success' ? 'text-emerald-600 dark:text-emerald-400 font-semibold' : 'text-red-500 font-semibold'}>
                        {r.status}
                      </span>
                      {r.cost_usd > 0 && <p className="text-amber-600 dark:text-amber-400">{fmtCost(r.cost_usd)}</p>}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          <div className="flex gap-2 pt-2 border-t border-[#e6dfd5] dark:border-[#233048]">
            {d.run_id && (
              <button onClick={() => { onClose(); navigate(`/workflows/${d.run_id}`) }}
                className="px-4 py-2 bg-stone-900 hover:bg-stone-800 dark:bg-amber-600 dark:hover:bg-amber-500 text-white text-sm font-semibold rounded-xl transition-colors cursor-pointer">
                View Full Run →
              </button>
            )}
            <button onClick={onClose} className="px-4 py-2 border border-[#e6dfd5] dark:border-[#233048] text-stone-600 dark:text-slate-300 text-sm font-semibold rounded-xl hover:bg-[#faf8f5] dark:hover:bg-[#182234] transition-colors cursor-pointer">Close</button>
          </div>
        </div>
      )}
    </Modal>
  )
}

// ── Main ──────────────────────────────────────────────────────────────────────
export default function EvidencePage() {
  const { api }                   = useAuth()
  const navigate                  = useNavigate()
  const [artifacts, setArtifacts] = useState([])
  const [loading,   setLoading]   = useState(true)
  const [search,    setSearch]    = useState('')
  const [selected,  setSelected]  = useState(null)

  const load = useCallback(async () => {
    try {
      const data = await api.get('/evidence')
      setArtifacts(Array.isArray(data) ? data : [])
    } finally { setLoading(false) }
  }, [api])

  useEffect(() => {
    load()
    const t = setInterval(load, POLL_MS)
    return () => clearInterval(t)
  }, [load])

  const filtered = artifacts.filter(a =>
    !search ||
    a.filename.toLowerCase().includes(search.toLowerCase()) ||
    (a.workflow_name || '').toLowerCase().includes(search.toLowerCase())
  )

  const COLS = ['TIMESTAMP','WORKFLOW','RECORD ID','STATUS','OUTCOME','SOURCE']

  return (
    <div className="p-6 bg-[#faf8f5] dark:bg-[#0b0f17] bg-dot-pattern text-stone-900 dark:text-slate-100 min-h-full font-sans transition-colors">
      {/* Header */}
      <div className="mb-6">
        <h1 className="text-2xl font-bold text-stone-900 dark:text-white">Evidence</h1>
        <p className="text-sm text-stone-500 dark:text-slate-400 mt-0.5">Audit trail of AI recommendations and actions taken</p>
      </div>

      {/* Search + count */}
      <div className="flex items-center justify-between mb-4 gap-3">
        <div className="relative">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-stone-400 dark:text-slate-500" />
          <input
            value={search}
            onChange={e => setSearch(e.target.value)}
            placeholder="Search evidence records..."
            className="pl-9 pr-4 py-2 border border-[#e6dfd5] dark:border-[#233048] rounded-xl text-sm bg-white dark:bg-[#121826] text-stone-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-amber-500/40 w-64 transition-colors"
          />
        </div>
        <span className="text-sm text-stone-500 dark:text-slate-400">{filtered.length} records</span>
      </div>

      {/* Table */}
      <div className="bg-white dark:bg-[#121826] border border-[#e6dfd5] dark:border-[#233048] rounded-2xl shadow-xs overflow-hidden transition-colors">
        <table className="w-full">
          <thead>
            <tr className="border-b border-[#e6dfd5] dark:border-[#233048] bg-[#faf8f5] dark:bg-[#0b0f17]/70">
              {COLS.map(c => (
                <th key={c} className="px-5 py-3.5 text-left text-xs font-semibold text-stone-500 dark:text-slate-400 uppercase tracking-wider">{c}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {loading ? (
              <tr><td colSpan={6} className="px-5 py-8 text-center text-sm text-stone-400 dark:text-slate-500">Loading…</td></tr>
            ) : filtered.length === 0 ? (
              <tr>
                <td colSpan={6} className="px-5 py-16 text-center">
                  <div className="flex flex-col items-center gap-3">
                    <FileSearch className="w-10 h-10 text-stone-300 dark:text-slate-600" />
                    <div>
                        <p className="text-sm font-medium text-stone-500 dark:text-slate-400">No workflow evidence yet</p>
                      <p className="text-xs text-stone-400 dark:text-slate-500 mt-1">
                        Evidence appears here after a workflow runs in your workspace.
                      </p>
                    </div>
                    <button type="button" onClick={() => navigate('/workflows')} className="px-4 py-2 rounded-lg bg-blue-600 hover:bg-blue-500 text-white text-xs font-semibold">
                      Run your first workflow
                    </button>
                  </div>
                </td>
              </tr>
            ) : (
              filtered.map((a) => (
                <tr key={a.filename} onClick={() => setSelected(a)}
                  className="border-b border-[#e6dfd5]/60 dark:border-[#1a2336] hover:bg-[#faf8f5] dark:hover:bg-[#182234]/60 cursor-pointer transition-colors last:border-0">
                  <td className="px-5 py-3.5 text-sm text-stone-500 dark:text-slate-400 font-mono">{timeAgo(a.created)}</td>
                  <td className="px-5 py-3.5 text-sm text-stone-900 dark:text-white font-medium">{a.workflow_name || '—'}</td>
                  <td className="px-5 py-3.5 text-sm text-stone-500 dark:text-slate-400 font-mono text-xs">{a.filename.slice(0,20)}</td>
                  <td className="px-5 py-3.5 text-sm text-stone-500 dark:text-slate-400">—</td>
                  <td className="px-5 py-3.5 text-sm text-stone-500 dark:text-slate-400">
                    {a.status ? <span className={`font-semibold ${a.status === 'completed' ? 'text-emerald-600 dark:text-emerald-400' : a.status === 'failed' ? 'text-red-500' : 'text-stone-600 dark:text-slate-300'}`}>{a.status}</span> : '—'}
                  </td>
                  <td className="px-5 py-3.5 text-xs">
                    <span className={`px-2.5 py-0.5 rounded-full font-medium ${a.type === 'epi' ? 'bg-emerald-50 dark:bg-emerald-950/50 text-emerald-700 dark:text-emerald-300 border border-emerald-200 dark:border-emerald-800/50' : 'bg-amber-50 dark:bg-amber-950/50 text-amber-800 dark:text-amber-300 border border-amber-200 dark:border-amber-800/50'}`}>
                      {a.type === 'epi' ? 'Verified' : 'Summary'}
                    </span>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      <EvidenceModal artifact={selected} open={!!selected} onClose={() => setSelected(null)} api={api} />
    </div>
  )
}
