// AdminWorkflowAssignments — Cross-org workflow assignment manager
import { useState, useEffect, useCallback, useMemo } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import {
  RefreshCw, XCircle, Search, CheckCircle2, Globe,
  Plus, Minus, Building2, Layers, AlertCircle, ChevronRight,
  LayoutGrid, List, ShieldAlert, Check, X, Clock, UserCheck,
  Sparkles, Unlock
} from 'lucide-react'
import { useAuth } from '../../contexts/AuthContext'
import { useWebSocket } from '../../contexts/WSContext'
import { EmptyState } from '../../components/ui'
import { timeAgo } from '../../utils/helpers'

// ── helpers ───────────────────────────────────────────────────────────────────
const INDUSTRY_LABELS = {
  saas:        'SaaS / Growth',
  healthcare:  'Healthcare / Medical Tourism',
  finance:     'Finance',
  real_estate: 'Real Estate',
  retail:      'Retail',
  general:     'General',
}

function industryLabel(ind) {
  return INDUSTRY_LABELS[ind] || (ind ? ind.charAt(0).toUpperCase() + ind.slice(1) : 'Unknown')
}

// ── Assignment toggle cell ────────────────────────────────────────────────────
function AssignCell({ assigned, loading, onAssign, onRevoke }) {
  if (loading) {
    return (
      <div className="flex items-center justify-center">
        <div className="w-4 h-4 rounded-full border-2 border-slate-300 dark:border-slate-600 border-t-blue-500 animate-spin" />
      </div>
    )
  }
  if (assigned) {
    return (
      <button onClick={onRevoke} title="Revoke access"
        className="group flex items-center justify-center w-7 h-7 rounded-lg bg-emerald-50 dark:bg-emerald-950/40 border border-emerald-200 dark:border-emerald-900/50 hover:bg-rose-50 dark:hover:bg-rose-950/40 hover:border-rose-200 dark:hover:border-rose-900/50 transition-all">
        <CheckCircle2 size={14} className="text-emerald-500 group-hover:hidden" />
        <Minus size={13} className="text-rose-500 hidden group-hover:block" />
      </button>
    )
  }
  return (
    <button onClick={onAssign} title="Assign workflow"
      className="flex items-center justify-center w-7 h-7 rounded-lg bg-slate-50 dark:bg-[#162030] border border-slate-200 dark:border-[#2a3850] hover:bg-blue-50 dark:hover:bg-blue-950/40 hover:border-blue-200 dark:hover:border-blue-900/50 transition-all">
      <Plus size={13} className="text-slate-400 hover:text-blue-500" />
    </button>
  )
}

// ── Org-focused view ──────────────────────────────────────────────────────────
function OrgFocusView({ org, api, assignments, onAssign, onRevoke, pendingCells, onClose }) {
  const [applicable, setApplicable] = useState(null)
  const [loadingApplicable, setLoadingApplicable] = useState(true)
  const [applicableError, setApplicableError] = useState(null)

  useEffect(() => {
    if (!org) return
    setLoadingApplicable(true)
    setApplicableError(null)
    api.get(`/admin/organizations/${org.id}/workflows/applicable`)
      .then(d => setApplicable(d?.workflows || []))
      .catch(e => setApplicableError(e?.response?.data?.detail || e.message || 'Failed to load applicable workflows'))
      .finally(() => setLoadingApplicable(false))
  }, [org, api])

  const assignmentSet = useMemo(() => {
    const s = new Set()
    assignments.forEach(a => {
      if (a.organization_id === org?.id && a.status === 'active') s.add(a.workflow_id)
    })
    return s
  }, [assignments, org])

  const global_wfs   = useMemo(() => (applicable || []).filter(w => (w.scope || 'GLOBAL') === 'GLOBAL'), [applicable])
  const industry_wfs = useMemo(() => (applicable || []).filter(w => w.scope === 'INDUSTRY'), [applicable])

  if (!org) return null

  function WorkflowRow({ wf }) {
    const isGlobal = (wf.scope || 'GLOBAL') === 'GLOBAL'
    const key = `${org.id}:${wf.id}`
    const assigned = isGlobal || assignmentSet.has(wf.id)
    const isLoading = pendingCells.has(key)
    return (
      <div className="flex items-center justify-between py-3 px-4 border-b border-slate-100 dark:border-[#1e2a3f] last:border-0 hover:bg-slate-50/50 dark:hover:bg-[#162030]/50 transition-colors">
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            <p className="text-sm font-medium text-slate-900 dark:text-white">{wf.name}</p>
            {isGlobal && (
              <span className="text-[10px] font-semibold text-indigo-600 dark:text-indigo-400 bg-indigo-500/10 border border-indigo-500/20 px-2 py-0.5 rounded-full">
                Global (All Users)
              </span>
            )}
          </div>
          <p className="text-xs text-slate-400 dark:text-slate-500 font-mono mt-0.5">{wf.key}</p>
        </div>
        <div className="flex items-center gap-2 ml-3">
          {assigned && (
            <span className="text-[10px] font-semibold text-emerald-600 dark:text-emerald-400 bg-emerald-500/10 border border-emerald-500/20 px-2 py-0.5 rounded-full">
              {isGlobal ? 'Global Access' : 'Assigned'}
            </span>
          )}
          {isGlobal ? (
            <div className="flex items-center justify-center w-7 h-7 rounded-lg bg-emerald-50 dark:bg-emerald-950/40 border border-emerald-200 dark:border-emerald-900/50" title="Global workflow is automatically active for all users & organizations">
              <CheckCircle2 size={14} className="text-emerald-500" />
            </div>
          ) : (
            <AssignCell
              assigned={assigned}
              loading={isLoading}
              onAssign={() => onAssign(org.id, wf.id, key)}
              onRevoke={() => onRevoke(org.id, wf.id, key)}
            />
          )}
        </div>
      </div>
    )
  }

  function Section({ title, icon: Icon, workflows, accentClass }) {
    if (workflows.length === 0) return null
    return (
      <div className="bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] rounded-2xl overflow-hidden shadow-2xs">
        <div className={`flex items-center gap-2 px-4 py-3 border-b border-slate-100 dark:border-[#1e2a3f] ${accentClass}`}>
          <Icon size={14} />
          <h3 className="text-xs font-semibold uppercase tracking-wide">{title}</h3>
          <span className="ml-auto text-xs font-medium opacity-70">{workflows.length} workflow{workflows.length !== 1 ? 's' : ''}</span>
        </div>
        <div>
          {workflows.map(wf => <WorkflowRow key={wf.id} wf={wf} />)}
        </div>
      </div>
    )
  }

  return (
    <div className="flex flex-col gap-4">
      {/* Org header */}
      <div className="flex items-center justify-between bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] rounded-2xl px-5 py-4 shadow-2xs">
        <div className="flex items-center gap-3">
          <div className="w-10 h-10 rounded-xl bg-blue-500/10 border border-blue-500/20 flex items-center justify-center shrink-0">
            <span className="text-blue-600 dark:text-blue-400 text-sm font-bold">{(org.name || '?')[0].toUpperCase()}</span>
          </div>
          <div>
            <p className="text-sm font-bold text-slate-900 dark:text-white">{org.name}</p>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              Industry: <span className="font-medium text-slate-700 dark:text-slate-300">{industryLabel(org.industry)}</span>
              {org.plan_name && <> · Plan: <span className="font-medium text-slate-700 dark:text-slate-300">{org.plan_name}</span></>}
            </p>
          </div>
        </div>
        <button onClick={onClose}
          className="text-xs text-slate-500 dark:text-slate-400 hover:text-slate-700 dark:hover:text-white bg-slate-50 dark:bg-[#162030] border border-slate-200 dark:border-[#2a3850] rounded-xl px-3 py-1.5 transition-colors">
          ← Back to All Orgs
        </button>
      </div>

      {/* Info note */}
      <div className="flex items-start gap-2.5 px-4 py-3 bg-amber-500/10 border border-amber-500/20 rounded-2xl text-xs text-amber-700 dark:text-amber-300">
        <AlertCircle size={14} className="shrink-0 mt-0.5 text-amber-500" />
        <p className="leading-relaxed">
          Showing workflows applicable to <strong>{industryLabel(org.industry)}</strong> organizations.
          Finance, Retail, and other industry workflows are hidden because they don't apply to this vertical.
          Plan entitlement is still required for a workflow to be executable.
        </p>
      </div>

      {loadingApplicable ? (
        <div className="flex items-center justify-center h-32 text-slate-400 text-sm">Loading applicable workflows…</div>
      ) : applicableError ? (
        <div className="flex items-center gap-2 px-4 py-3 bg-red-500/10 border border-red-500/20 rounded-xl text-sm text-red-600 dark:text-red-400">
          <XCircle size={14} />{applicableError}
        </div>
      ) : applicable?.length === 0 ? (
        <div className="text-center py-10 text-slate-400 text-sm">No applicable workflows found for this organization's industry.</div>
      ) : (
        <>
          <Section
            title={`${industryLabel(org.industry)} Workflows`}
            icon={Building2}
            workflows={industry_wfs}
            accentClass="bg-amber-500/10 text-amber-600 dark:text-amber-400"
          />
          <Section
            title="Global Workflows"
            icon={Globe}
            workflows={global_wfs}
            accentClass="bg-indigo-500/10 text-indigo-600 dark:text-indigo-400"
          />
        </>
      )}
    </div>
  )
}

// ── Matrix view ───────────────────────────────────────────────────────────────
function MatrixView({ catalog, orgs, assignmentMap, catalogStats, filteredOrgs, pendingCells, onAssign, onRevoke, navigate }) {
  return (
    <div className="bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] rounded-2xl overflow-hidden shadow-2xs">
      <div className="overflow-x-auto">
        <table className="text-sm w-full">
          <thead>
            <tr className="border-b border-slate-100 dark:border-[#1e2a3f] bg-slate-50/70 dark:bg-[#162030]/60">
              <th className="px-4 py-3 text-left text-[11px] font-bold text-slate-500 dark:text-slate-400 uppercase tracking-wider sticky left-0 bg-slate-50 dark:bg-[#162030] border-r border-slate-100 dark:border-[#1e2a3f] min-w-[220px]">
                Organization
              </th>
              {catalog.map((wf, i) => {
                const isGlobal = (wf.scope || 'GLOBAL') === 'GLOBAL'
                return (
                  <th key={wf.id} className="px-2 py-3 text-center min-w-[95px] max-w-[95px]">
                    <div className="flex flex-col items-center gap-1">
                      <span className="text-[11px] font-semibold text-slate-700 dark:text-slate-200 leading-tight break-words max-w-[85px] text-center" title={wf.name}>
                        {wf.name.length > 14 ? wf.name.slice(0, 12) + '…' : wf.name}
                      </span>
                      <span className={`text-[9px] px-1.5 py-0.5 rounded-full font-semibold ${isGlobal ? 'bg-indigo-500/10 text-indigo-600 dark:text-indigo-400 border border-indigo-500/20' : 'bg-amber-500/10 text-amber-600 dark:text-amber-400 border border-amber-500/20'}`}>
                        {isGlobal ? 'Global' : wf.industry}
                      </span>
                      <span className="text-[10px] text-slate-400 dark:text-slate-500">
                        {isGlobal ? 'All Orgs' : `${catalogStats[i]?.assignedCount}/${orgs.length}`}
                      </span>
                    </div>
                  </th>
                )
              })}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 dark:divide-[#1a2336]">
            {filteredOrgs.length === 0 ? (
              <tr>
                <td colSpan={catalog.length + 1} className="px-5 py-12 text-center text-slate-400 text-sm">
                  No organizations match your search
                </td>
              </tr>
            ) : filteredOrgs.map(org => {
              const assignedCount = catalog.filter(wf => (wf.scope || 'GLOBAL') === 'GLOBAL' || assignmentMap[`${org.id}:${wf.id}`]).length
              return (
                <tr key={org.id} className="hover:bg-slate-50/60 dark:hover:bg-[#162030]/50 transition-colors">
                  <td className="px-4 py-3 sticky left-0 bg-white dark:bg-[#121826] border-r border-slate-100 dark:border-[#1e2a3f] z-10 min-w-[220px]">
                    <div className="flex items-center gap-2.5">
                      <div className="w-7 h-7 rounded-lg bg-blue-500/10 border border-blue-500/20 flex items-center justify-center shrink-0">
                        <span className="text-blue-600 dark:text-blue-400 text-xs font-bold">{(org.name || '?')[0].toUpperCase()}</span>
                      </div>
                      <div className="min-w-0">
                        <p className="text-xs font-semibold text-slate-900 dark:text-white truncate">{org.name}</p>
                        <p className="text-[10px] text-slate-400 dark:text-slate-500">
                          {industryLabel(org.industry)} · {assignedCount}/{catalog.length}
                        </p>
                      </div>
                      <button onClick={() => navigate(`/admin/organizations/${org.id}`)}
                        className="ml-auto p-1 text-slate-400 hover:text-blue-500 transition-colors shrink-0">
                        <ChevronRight size={13} />
                      </button>
                    </div>
                  </td>
                  {catalog.map(wf => {
                    const isGlobal = (wf.scope || 'GLOBAL') === 'GLOBAL'
                    const key = `${org.id}:${wf.id}`
                    const assigned = isGlobal || !!assignmentMap[key]
                    return (
                      <td key={wf.id} className="px-2 py-3 text-center">
                        {isGlobal ? (
                          <div className="flex items-center justify-center" title="Global workflow (Auto-Assigned to all users)">
                            <div className="flex items-center justify-center w-7 h-7 rounded-lg bg-emerald-50 dark:bg-emerald-950/40 border border-emerald-200 dark:border-emerald-900/50">
                              <CheckCircle2 size={14} className="text-emerald-500" />
                            </div>
                          </div>
                        ) : (
                          <AssignCell
                            assigned={assigned}
                            loading={pendingCells.has(key)}
                            onAssign={() => onAssign(org.id, wf.id, key)}
                            onRevoke={() => onRevoke(org.id, wf.id, key)}
                          />
                        )}
                      </td>
                    )
                  })}
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      <div className="border-t border-slate-100 dark:border-[#1e2a3f] px-5 py-3 flex items-center gap-6 text-xs text-slate-500 dark:text-slate-400 bg-slate-50/50 dark:bg-[#162030]/40 flex-wrap">
        <span className="flex items-center gap-1.5">
          <span className="w-5 h-5 rounded-md bg-emerald-500/10 border border-emerald-500/20 flex items-center justify-center">
            <CheckCircle2 size={11} className="text-emerald-500" />
          </span>
          Assigned (click to revoke)
        </span>
        <span className="flex items-center gap-1.5">
          <span className="w-5 h-5 rounded-md bg-slate-500/10 border border-slate-500/20 flex items-center justify-center">
            <Plus size={11} className="text-slate-400" />
          </span>
          Not assigned
        </span>
        <span className="flex items-center gap-1.5">
          <span className="inline-block w-2.5 h-2.5 rounded-full bg-indigo-500/40" /> Global
        </span>
        <span className="flex items-center gap-1.5">
          <span className="inline-block w-2.5 h-2.5 rounded-full bg-amber-500/40" /> Industry-specific
        </span>
      </div>
    </div>
  )
}

// ── Real-time Access Requests view ──────────────────────────────────────────
function AccessRequestsView({ requests, loading, onApprove, onReject, actionBusyId, navigate }) {
  const [filter, setFilter] = useState('pending') // 'pending' | 'all' | 'decided'
  
  const pendingCount = requests.filter(r => r.status === 'pending').length

  const filtered = useMemo(() => {
    if (filter === 'pending') return requests.filter(r => r.status === 'pending')
    if (filter === 'decided') return requests.filter(r => r.status !== 'pending')
    return requests
  }, [requests, filter])

  return (
    <div className="bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] rounded-2xl overflow-hidden shadow-2xs">
      <div className="p-4 border-b border-slate-100 dark:border-[#1e2a3f] flex items-center justify-between flex-wrap gap-3 bg-slate-50/50 dark:bg-[#162030]/50">
        <div className="flex items-center gap-2">
          <ShieldAlert className="text-amber-500 w-4 h-4 shrink-0" />
          <h3 className="text-xs font-bold uppercase tracking-wider text-slate-900 dark:text-white">
            Workspace Workflow Access Requests
          </h3>
          <span className="text-[10px] px-2 py-0.5 rounded-full font-bold bg-amber-500/10 text-amber-600 dark:text-amber-400 border border-amber-500/20">
            {pendingCount} Pending Review
          </span>
        </div>
        <div className="flex items-center gap-1.5 text-xs bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] p-0.5 rounded-lg shadow-2xs">
          <button
            onClick={() => setFilter('pending')}
            className={`px-2.5 py-1 rounded-md font-semibold transition-all cursor-pointer ${filter === 'pending' ? 'bg-blue-600 text-white shadow-2xs' : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white'}`}
          >
            Pending ({pendingCount})
          </button>
          <button
            onClick={() => setFilter('all')}
            className={`px-2.5 py-1 rounded-md font-semibold transition-all cursor-pointer ${filter === 'all' ? 'bg-blue-600 text-white shadow-2xs' : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white'}`}
          >
            All Requests ({requests.length})
          </button>
          <button
            onClick={() => setFilter('decided')}
            className={`px-2.5 py-1 rounded-md font-semibold transition-all cursor-pointer ${filter === 'decided' ? 'bg-blue-600 text-white shadow-2xs' : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white'}`}
          >
            Resolved ({requests.length - pendingCount})
          </button>
        </div>
      </div>

      {loading ? (
        <div className="p-12 text-center text-xs text-slate-400 flex items-center justify-center gap-2">
          <RefreshCw className="w-4 h-4 animate-spin text-blue-500" />
          <span>Synchronizing access requests…</span>
        </div>
      ) : filtered.length === 0 ? (
        <div className="p-12 text-center text-xs text-slate-400">
          {filter === 'pending' ? 'No pending workflow access requests. All tenant requests are resolved.' : 'No access requests recorded.'}
        </div>
      ) : (
        <div className="divide-y divide-slate-100 dark:divide-[#1e2a3f]">
          {filtered.map(req => {
            const isPending = req.status === 'pending'
            const isApproved = req.status === 'approved'
            const isRejected = req.status === 'rejected'
            const isBusy = actionBusyId === req.id

            return (
              <div key={req.id} className="p-4 hover:bg-slate-50/50 dark:hover:bg-[#162030]/50 transition-colors flex items-start justify-between flex-wrap gap-4">
                <div className="space-y-1.5 flex-1 min-w-[280px]">
                  <div className="flex items-center gap-2 flex-wrap">
                    <span className="text-xs font-bold text-slate-900 dark:text-white">
                      {req.workflow_name || req.workflow_key}
                    </span>
                    <span className="text-[10px] font-mono px-2 py-0.5 rounded-full bg-slate-100 dark:bg-[#1e2a3f] text-slate-600 dark:text-slate-400 border border-slate-200 dark:border-[#2a3850]">
                      {req.workflow_key}
                    </span>
                    {isPending && (
                      <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-amber-500/10 text-amber-600 dark:text-amber-400 border border-amber-500/20">
                        Pending Admin Review
                      </span>
                    )}
                    {isApproved && (
                      <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border border-emerald-500/20">
                        Approved & Assigned
                      </span>
                    )}
                    {isRejected && (
                      <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-rose-500/10 text-rose-600 dark:text-rose-400 border border-rose-500/20">
                        Request Declined
                      </span>
                    )}
                  </div>

                  <p className="text-xs text-slate-600 dark:text-slate-300">
                    <span className="font-semibold text-slate-800 dark:text-slate-200">{req.org_name || 'Workspace'}</span>
                    {' · '}
                    <span className="text-slate-500">{req.user_name || req.user_email}</span>
                    {req.user_name && req.user_email && <span className="text-slate-400 text-[11px]"> ({req.user_email})</span>}
                  </p>

                  {req.reason && (
                    <p className="text-xs text-slate-500 dark:text-slate-400 bg-slate-50 dark:bg-[#182234] p-2 rounded-lg border border-slate-100 dark:border-[#233048]">
                      <span className="font-medium text-slate-700 dark:text-slate-300">Stated Objective:</span> {req.reason}
                    </p>
                  )}

                  <div className="flex items-center gap-3 text-[11px] text-slate-400">
                    <span className="flex items-center gap-1">
                      <Clock size={11} /> {timeAgo(req.created_at)}
                    </span>
                    {req.decided_by && (
                      <span>Decided by: {req.decided_by}</span>
                    )}
                  </div>
                </div>

                <div className="flex items-center gap-2 shrink-0 pt-1">
                  {isPending ? (
                    <>
                      <button
                        onClick={() => onApprove(req)}
                        disabled={isBusy}
                        className="px-3 py-1.5 rounded-lg text-xs font-bold bg-emerald-600 hover:bg-emerald-500 text-white flex items-center gap-1.5 shadow-2xs transition-all cursor-pointer disabled:opacity-50"
                      >
                        <Check size={13} />
                        <span>{isBusy ? 'Assigning…' : 'Approve & Assign'}</span>
                      </button>
                      <button
                        onClick={() => onReject(req)}
                        disabled={isBusy}
                        className="px-3 py-1.5 rounded-lg text-xs font-semibold bg-white dark:bg-[#162030] hover:bg-rose-50 dark:hover:bg-rose-950/40 border border-slate-200 dark:border-[#2a3850] text-rose-600 dark:text-rose-400 flex items-center gap-1.5 transition-all cursor-pointer disabled:opacity-50"
                      >
                        <X size={13} />
                        <span>Reject</span>
                      </button>
                    </>
                  ) : (
                    <button
                      onClick={() => req.org_id && navigate(`/admin/organizations/${req.org_id}`)}
                      className="px-2.5 py-1 text-xs text-slate-500 hover:text-blue-500 border border-slate-200 dark:border-[#2a3850] rounded-lg transition-colors cursor-pointer"
                    >
                      View Org →
                    </button>
                  )}
                </div>
              </div>
            )
          })}
        </div>
      )}
    </div>
  )
}

// ── Main component ─────────────────────────────────────────────────────────────
export default function AdminWorkflowAssignments() {
  const { api } = useAuth()
  const { subscribe } = useWebSocket()
  const navigate = useNavigate()

  const [catalog,        setCatalog]        = useState([])
  const [orgs,           setOrgs]           = useState([])
  const [assignments,    setAssignments]    = useState([])
  const [accessRequests, setAccessRequests] = useState([])
  const [loading,        setLoading]        = useState(true)
  const [search,         setSearch]         = useState('')
  const [workflowSearch, setWorkflowSearch] = useState('')
  const [searchParams] = useSearchParams()
  const initialMode = searchParams.get('tab') === 'requests' ? 'requests' : 'org'
  const [pendingCells,   setPending]        = useState(new Set())
  const [viewMode,       setViewMode]       = useState(initialMode)    // 'org' | 'matrix' | 'requests'
  const [selectedOrg,    setSelectedOrg]    = useState(null)
  const [actionBusyId,   setActionBusyId]   = useState(null)
  const [isAssigningAll, setIsAssigningAll] = useState(false)
  const [toastMsg,       setToastMsg]       = useState(null)
  const [error,          setError]          = useState(null)

  const load = useCallback(async () => {
    setLoading(true); setError(null)
    try {
      const [cat, org, ass, reqs] = await Promise.all([
        api.get('/admin/workflows/catalog'),
        api.get('/admin/organizations'),
        api.get('/admin/workflows/assignments'),
        api.get('/admin/workflows/access-requests').catch(() => []),
      ])
      setCatalog(Array.isArray(cat) ? cat.filter(w => w.active) : [])
      setOrgs(Array.isArray(org) ? org : [])
      setAssignments(Array.isArray(ass) ? ass : [])
      setAccessRequests(Array.isArray(reqs) ? reqs : [])
    } catch (e) {
      setError(e?.response?.data?.detail || e.message || 'Failed to load assignments')
    } finally {
      setLoading(false)
    }
  }, [api])

  useEffect(() => { load() }, [load])

  // Real-time WebSocket synchronization for access requests
  useEffect(() => {
    if (!subscribe) return
    const unsubs = [
      subscribe('workflow.access_requested', (evt) => {
        setAccessRequests(prev => [
          {
            id: evt.approval_id || evt.id || `req_${Date.now()}`,
            workflow_key: evt.workflow_key,
            workflow_name: evt.workflow_name || evt.workflow_key,
            org_id: evt.org_id,
            org_name: evt.org_name || 'Workspace',
            user_email: evt.user_email || 'User',
            user_name: evt.user_name || evt.user_email || 'User',
            reason: evt.reason || 'Access requested',
            status: 'pending',
            created_at: evt.timestamp || new Date().toISOString(),
          },
          ...prev.filter(r => r.id !== (evt.approval_id || evt.id)),
        ])
        setToastMsg(`New workflow request from ${evt.user_email || 'user'}`)
        setTimeout(() => setToastMsg(null), 4000)
      }),
      subscribe('workflow.access_approved', (evt) => {
        setAccessRequests(prev => prev.map(r => r.id === evt.approval_id ? { ...r, status: 'approved', decided_by: evt.approved_by || 'Admin' } : r))
      }),
      subscribe('workflow.access_rejected', (evt) => {
        setAccessRequests(prev => prev.map(r => r.id === evt.approval_id ? { ...r, status: 'rejected', decided_by: evt.rejected_by || 'Admin' } : r))
      }),
    ]
    return () => unsubs.forEach(fn => fn())
  }, [subscribe])

  const assignmentMap = useMemo(() => {
    const m = {}
    assignments.forEach(a => {
      if (a.status === 'active') m[`${a.organization_id}:${a.workflow_id}`] = a
    })
    return m
  }, [assignments])

  const filteredOrgs = useMemo(() => {
    if (!search) return orgs
    const q = search.toLowerCase()
    return orgs.filter(o =>
      o.name?.toLowerCase().includes(q) ||
      o.industry?.toLowerCase().includes(q) ||
      o.plan_name?.toLowerCase().includes(q)
    )
  }, [orgs, search])

  const filteredCatalog = useMemo(() => {
    if (!workflowSearch.trim()) return catalog
    const q = workflowSearch.toLowerCase()
    return catalog.filter(wf =>
      wf.name?.toLowerCase().includes(q) ||
      wf.key?.toLowerCase().includes(q) ||
      wf.industry?.toLowerCase().includes(q)
    )
  }, [catalog, workflowSearch])

  const globalWorkflowCount = useMemo(() =>
    catalog.filter(wf => (wf.scope || 'GLOBAL') === 'GLOBAL').length,
  [catalog])

  const catalogStats = useMemo(() =>
    filteredCatalog.map(wf => {
      const isGlobal = (wf.scope || 'GLOBAL') === 'GLOBAL'
      return {
        id: wf.id,
        assignedCount: isGlobal ? orgs.length : orgs.filter(o => assignmentMap[`${o.id}:${wf.id}`]).length,
      }
    }),
  [filteredCatalog, orgs, assignmentMap])

  async function handleAssign(orgId, workflowId, key) {
    setPending(p => new Set(p).add(key))
    try {
      await api.post(`/admin/organizations/${orgId}/workflows/${workflowId}/assign`, {})
      setAssignments(prev => [
        ...prev.filter(a => !(a.organization_id === orgId && a.workflow_id === workflowId)),
        { organization_id: orgId, workflow_id: workflowId, status: 'active', assigned_at: new Date().toISOString() },
      ])
    } catch (e) {
      setError(`Failed to assign: ${e?.response?.data?.detail || e.message}`)
    } finally {
      setPending(p => { const s = new Set(p); s.delete(key); return s })
    }
  }

  async function handleRevoke(orgId, workflowId, key) {
    setPending(p => new Set(p).add(key))
    try {
      await api.delete(`/admin/organizations/${orgId}/workflows/${workflowId}/assign`)
      setAssignments(prev => prev.filter(a => !(a.organization_id === orgId && a.workflow_id === workflowId)))
    } catch (e) {
      setError(`Failed to revoke: ${e?.response?.data?.detail || e.message}`)
    } finally {
      setPending(p => { const s = new Set(p); s.delete(key); return s })
    }
  }

  async function handleApproveRequest(req) {
    setActionBusyId(req.id)
    try {
      await api.post(`/admin/workflows/access-requests/${req.id}/approve`, {})
      setAccessRequests(prev => prev.map(r => r.id === req.id ? { ...r, status: 'approved', decided_by: 'Admin' } : r))
      setToastMsg(`Approved access for ${req.user_email || 'user'} to '${req.workflow_name || req.workflow_key}'`)
      load()
      setTimeout(() => setToastMsg(null), 4000)
    } catch (err) {
      setError(`Failed to approve request: ${err?.response?.data?.detail || err.message}`)
    } finally {
      setActionBusyId(null)
    }
  }

  async function handleRejectRequest(req) {
    setActionBusyId(req.id)
    try {
      await api.post(`/admin/workflows/access-requests/${req.id}/reject`, {})
      setAccessRequests(prev => prev.map(r => r.id === req.id ? { ...r, status: 'rejected', decided_by: 'Admin' } : r))
      setToastMsg(`Rejected access request for ${req.user_email || 'user'}`)
      setTimeout(() => setToastMsg(null), 4000)
    } catch (err) {
      setError(`Failed to reject request: ${err?.response?.data?.detail || err.message}`)
    } finally {
      setActionBusyId(null)
    }
  }

  async function handleAssignAllToAllOrgs() {
    setIsAssigningAll(true)
    setError(null)
    try {
      const res = await api.post('/admin/workflows/assign-all-organizations')
      setToastMsg(res?.message || 'Granted all workflows to all organizations!')
      await load()
      setTimeout(() => setToastMsg(null), 5000)
    } catch (err) {
      setError(err?.response?.data?.detail || err?.message || 'Failed to assign workflows')
    } finally {
      setIsAssigningAll(false)
    }
  }

  const totalAssignments = assignments.filter(a => a.status === 'active').length + (globalWorkflowCount * orgs.length)
  const pendingRequestsCount = accessRequests.filter(r => r.status === 'pending').length

  return (
    <div className="flex flex-col gap-6 p-6 min-h-full bg-slate-50 dark:bg-[#0b0f17] bg-dot-pattern text-slate-900 dark:text-slate-100 transition-colors">

      {/* Header */}
      <div className="flex items-center justify-between flex-wrap gap-4">
        <div>
          <h1 className="text-xl font-bold text-slate-900 dark:text-white flex items-center gap-2">
            <Layers className="text-blue-500" size={22} />
            Workflow Assignments
          </h1>
          <p className="text-sm text-slate-500 dark:text-slate-400 mt-0.5">
            {loading ? '…' : `${totalAssignments} active assignment${totalAssignments !== 1 ? 's' : ''} · ${orgs.length} organization${orgs.length !== 1 ? 's' : ''}`}
          </p>
        </div>
        <div className="flex items-center gap-2">
          {/* View toggle */}
          <div className="flex items-center bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] rounded-xl overflow-hidden p-0.5 shadow-2xs">
            <button
              onClick={() => { setViewMode('org'); setSelectedOrg(null) }}
              className={`flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-lg transition-colors cursor-pointer ${viewMode === 'org' ? 'bg-blue-600 text-white' : 'text-slate-600 dark:text-slate-400 hover:bg-slate-50 dark:hover:bg-[#162030]'}`}
            >
              <List size={13} /> Org View
            </button>
            <button
              onClick={() => setViewMode('matrix')}
              className={`flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-lg transition-colors cursor-pointer ${viewMode === 'matrix' ? 'bg-blue-600 text-white' : 'text-slate-600 dark:text-slate-400 hover:bg-slate-50 dark:hover:bg-[#162030]'}`}
            >
              <LayoutGrid size={13} /> Matrix
            </button>
            <button
              onClick={() => setViewMode('requests')}
              className={`flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-lg transition-colors cursor-pointer ${viewMode === 'requests' ? 'bg-blue-600 text-white' : 'text-slate-600 dark:text-slate-400 hover:bg-slate-50 dark:hover:bg-[#162030]'}`}
            >
              <ShieldAlert size={13} className={pendingRequestsCount > 0 ? 'text-amber-500' : ''} />
              <span>Access Requests</span>
              {pendingRequestsCount > 0 && (
                <span className="px-1.5 py-0.2 rounded-full text-[10px] font-bold bg-amber-500 text-white animate-pulse">
                  {pendingRequestsCount}
                </span>
              )}
            </button>
          </div>
          <button onClick={load} disabled={loading}
            className="p-2 rounded-xl text-slate-500 dark:text-slate-400 bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] hover:bg-slate-50 dark:hover:bg-[#162030] transition-colors disabled:opacity-50 cursor-pointer shadow-2xs">
            <RefreshCw size={14} className={loading ? 'animate-spin' : ''} />
          </button>
        </div>
      </div>

      {/* Open Access Mode & 1-Click Master Assignment */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 p-4.5 bg-gradient-to-r from-blue-500/10 via-emerald-500/10 to-transparent dark:from-blue-950/40 dark:via-emerald-950/30 dark:to-transparent border border-blue-200/60 dark:border-blue-900/40 rounded-2xl shadow-xs">
        <div className="flex items-start gap-3">
          <div className="w-9 h-9 rounded-xl bg-blue-600/15 dark:bg-blue-500/20 text-blue-600 dark:text-blue-400 flex items-center justify-center shrink-0 mt-0.5">
            <Unlock className="w-4.5 h-4.5" />
          </div>
          <div>
            <div className="flex items-center gap-2 flex-wrap">
              <span className="font-bold text-sm text-slate-900 dark:text-white">
                Open Access Mode
              </span>
              <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-semibold bg-emerald-100 dark:bg-emerald-950/70 text-emerald-700 dark:text-emerald-300 border border-emerald-300/60 dark:border-emerald-800">
                <span className="w-1.5 h-1.5 rounded-full bg-emerald-500 animate-pulse" />
                Active (Assignment Gates Silent)
              </span>
            </div>
            <p className="text-xs text-slate-500 dark:text-slate-400 mt-1 max-w-2xl leading-relaxed">
              All client organizations can run any workflow without approval gates. Use the 1-click button below to instantly populate full database assignments across all organizations in one tap.
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2 shrink-0 self-start sm:self-center">
          <button
            onClick={handleAssignAllToAllOrgs}
            disabled={isAssigningAll || loading}
            className="flex items-center gap-2 px-4 py-2.5 bg-gradient-to-r from-blue-600 to-indigo-600 hover:from-blue-500 hover:to-indigo-500 text-white rounded-xl text-xs font-bold shadow-xs transition-all hover:shadow-md disabled:opacity-50 cursor-pointer"
          >
            {isAssigningAll ? (
              <RefreshCw size={14} className="animate-spin" />
            ) : (
              <Sparkles size={14} className="text-amber-300" />
            )}
            <span>{isAssigningAll ? 'Assigning All Workflows...' : 'Grant All Workflows to All Orgs (1-Click)'}</span>
          </button>
        </div>
      </div>

      {/* Toast Alert */}
      {toastMsg && (
        <div className="flex items-center gap-2 px-4 py-3 bg-emerald-50 dark:bg-emerald-950/60 border border-emerald-200 dark:border-emerald-800 text-emerald-800 dark:text-emerald-200 rounded-xl text-xs font-semibold animate-in fade-in duration-150">
          <CheckCircle2 size={15} className="text-emerald-600 shrink-0" />
          <span>{toastMsg}</span>
        </div>
      )}

      {/* Pending Access Requests Action Banner */}
      {pendingRequestsCount > 0 && viewMode !== 'requests' && (
        <div className="flex items-center justify-between p-4 bg-amber-500/10 border border-amber-500/30 rounded-2xl text-xs text-amber-900 dark:text-amber-200 shadow-xs animate-in fade-in">
          <div className="flex items-center gap-3">
            <div className="w-8 h-8 rounded-xl bg-amber-500/20 text-amber-600 dark:text-amber-400 flex items-center justify-center shrink-0">
              <ShieldAlert className="w-4 h-4" />
            </div>
            <div>
              <div className="font-bold text-sm">
                {pendingRequestsCount} Pending Workflow Access Request{pendingRequestsCount > 1 ? 's' : ''}
              </div>
              <p className="text-amber-700 dark:text-amber-400 text-xs">
                Client workspaces have requested permission to use unassigned workflows.
              </p>
            </div>
          </div>
          <button
            onClick={() => setViewMode('requests')}
            className="px-4 py-2 bg-amber-600 hover:bg-amber-500 text-white rounded-xl font-bold text-xs shadow-sm transition-all cursor-pointer"
          >
            Review & Approve Requests ({pendingRequestsCount}) →
          </button>
        </div>
      )}

      {/* Info banner */}
      <div className="flex items-start gap-3 px-4 py-3 bg-blue-500/10 border border-blue-500/20 rounded-2xl text-xs text-blue-700 dark:text-blue-300">
        <AlertCircle size={15} className="shrink-0 mt-0.5 text-blue-500" />
        <p className="leading-relaxed">
          <span className="font-semibold text-blue-900 dark:text-blue-200">Industry-aware & real-time governance.</span>{' '}
          Workspaces can request unassigned workflows directly from their dashboard.
          Incoming requests route to the <strong className="font-semibold">Access Requests</strong> tab for instant 1-click approval.
        </p>
      </div>

      {error && (
        <div className="flex items-center gap-2 px-4 py-3 bg-red-500/10 border border-red-500/20 rounded-xl text-sm text-red-600 dark:text-red-400">
          <XCircle size={15} className="shrink-0" />{error}
          <button onClick={() => setError(null)} className="ml-auto text-red-400 hover:text-red-600">×</button>
        </div>
      )}

      {loading ? (
        <div className="flex items-center justify-center h-48 text-slate-400 text-sm">Loading assignments…</div>
      ) : viewMode === 'requests' ? (
        <AccessRequestsView
          requests={accessRequests}
          loading={loading}
          onApprove={handleApproveRequest}
          onReject={handleRejectRequest}
          actionBusyId={actionBusyId}
          navigate={navigate}
        />
      ) : catalog.length === 0 ? (
        <EmptyState icon={Layers} title="No workflows in catalog"
          description="Add workflows to the catalog before assigning them."
          action={<button onClick={() => navigate('/admin/workflows/catalog')} className="text-sm text-blue-600 hover:underline font-medium">Go to Workflow Catalog →</button>}
        />
      ) : orgs.length === 0 ? (
        <EmptyState icon={Building2} title="No organizations"
          description="Create organizations to start assigning workflows."
          action={<button onClick={() => navigate('/admin/organizations')} className="text-sm text-blue-600 hover:underline font-medium">Go to Organizations →</button>}
        />
      ) : viewMode === 'matrix' ? (
        <>
          {/* Search bars for matrix: Search Orgs & Search Workflows */}
          <div className="flex flex-wrap items-center gap-3">
            <div className="relative max-w-xs flex-1 min-w-[200px]">
              <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400 pointer-events-none" />
              <input
                type="text"
                placeholder="Search organizations by name…"
                value={search}
                onChange={e => setSearch(e.target.value)}
                className="w-full pl-9 pr-3 py-2 text-sm bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] text-slate-900 dark:text-white rounded-xl focus:outline-none focus:ring-2 focus:ring-blue-500/20 focus:border-blue-500 placeholder-slate-400"
              />
            </div>
            <div className="relative max-w-xs flex-1 min-w-[200px]">
              <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400 pointer-events-none" />
              <input
                type="text"
                placeholder="Search workflows by name…"
                value={workflowSearch}
                onChange={e => setWorkflowSearch(e.target.value)}
                className="w-full pl-9 pr-3 py-2 text-sm bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] text-slate-900 dark:text-white rounded-xl focus:outline-none focus:ring-2 focus:ring-blue-500/20 focus:border-blue-500 placeholder-slate-400"
              />
            </div>
            {(search || workflowSearch) && (
              <button
                onClick={() => { setSearch(''); setWorkflowSearch('') }}
                className="text-xs text-blue-600 dark:text-blue-400 hover:underline font-medium cursor-pointer"
              >
                Clear filters
              </button>
            )}
          </div>
          <MatrixView
            catalog={filteredCatalog}
            orgs={orgs}
            assignmentMap={assignmentMap}
            catalogStats={catalogStats}
            filteredOrgs={filteredOrgs}
            pendingCells={pendingCells}
            onAssign={handleAssign}
            onRevoke={handleRevoke}
            navigate={navigate}
          />
        </>
      ) : selectedOrg ? (
        // Org-focused assignment view
        <OrgFocusView
          org={selectedOrg}
          api={api}
          assignments={assignments}
          onAssign={handleAssign}
          onRevoke={handleRevoke}
          pendingCells={pendingCells}
          onClose={() => setSelectedOrg(null)}
        />
      ) : (
        // Org list — pick an org to manage
        <>
          <div className="flex flex-wrap items-center gap-3">
            <div className="relative max-w-xs flex-1 min-w-[200px]">
              <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400 pointer-events-none" />
              <input
                type="text"
                placeholder="Search organizations by name…"
                value={search}
                onChange={e => setSearch(e.target.value)}
                className="w-full pl-9 pr-3 py-2 text-sm bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] text-slate-900 dark:text-white rounded-xl focus:outline-none focus:ring-2 focus:ring-blue-500/20 focus:border-blue-500 placeholder-slate-400"
              />
            </div>
            {search && (
              <button
                onClick={() => setSearch('')}
                className="text-xs text-blue-600 dark:text-blue-400 hover:underline font-medium cursor-pointer"
              >
                Clear filter
              </button>
            )}
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
            {filteredOrgs.map(org => {
              const explicitAssigned = assignments.filter(a => a.organization_id === org.id && a.status === 'active').length
              const orgAssigned = explicitAssigned + globalWorkflowCount
              return (
                <button key={org.id} onClick={() => setSelectedOrg(org)}
                  className="bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] hover:border-blue-500/50 hover:shadow-sm rounded-2xl p-4 text-left flex items-center gap-3.5 transition-all group cursor-pointer">
                  <div className="w-11 h-11 rounded-xl bg-blue-500/10 border border-blue-500/20 flex items-center justify-center shrink-0">
                    <span className="text-blue-600 dark:text-blue-400 text-sm font-bold">{(org.name || '?')[0].toUpperCase()}</span>
                  </div>
                  <div className="min-w-0 flex-1">
                    <p className="text-sm font-semibold text-slate-900 dark:text-white truncate">{org.name}</p>
                    <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                      {industryLabel(org.industry)}
                    </p>
                    <p className="text-xs text-slate-400 dark:text-slate-500 mt-0.5 font-medium">
                      {orgAssigned} workflow{orgAssigned !== 1 ? 's' : ''} available
                    </p>
                  </div>
                  <ChevronRight size={16} className="text-slate-300 dark:text-slate-600 group-hover:text-blue-500 transition-colors shrink-0" />
                </button>
              )
            })}
          </div>
        </>
      )}
    </div>
  )
}

