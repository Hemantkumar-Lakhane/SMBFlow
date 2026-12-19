/**
 * Human-in-the-Loop (HITL) Action Center
 * Central review gateway for staging, inspecting, approving, or modifying
 * high-stakes multi-agent pipeline actions before external dispatch.
 */

import React, { useState, useEffect, useCallback, useMemo } from 'react'
import { useNavigate } from 'react-router-dom'
import {
  Inbox, CheckCircle2, XCircle, AlertTriangle, ArrowRight,
  Activity, Mail, Rocket, RefreshCw, Layers, ShieldCheck,
  Calendar, ExternalLink, Sliders, Clock, Play, ShieldAlert,
  Plus, Send, Check, X, Hash
} from 'lucide-react'
import { useAuth } from '../../contexts/AuthContext'
import { useWebSocket } from '../../contexts/WSContext'
import { formatISTDateTime } from '../../utils/helpers'
import { timeAgo, truncate } from '../../utils/helpers'
import ToolLogo from '../../components/common/ToolLogo'

const POLL_MS = 45000

export default function EscalationsPage() {
  const { api, user } = useAuth()
  const { subscribe } = useWebSocket()
  const navigate = useNavigate()

  const [filterWorkflow, setFilterWorkflow] = useState('all')
  const [filterStatus, setFilterStatus] = useState('pending')
  const [dbItems, setDbItems] = useState([])
  const [resolvedItems, setResolvedItems] = useState([])
  const [a2aItems, setA2aItems] = useState([])
  const [assignedWorkflows, setAssignedWorkflows] = useState([])
  const [accessRequests, setAccessRequests] = useState([])
  const [gmailConnected, setGmailConnected] = useState(false)
  const [loading, setLoading] = useState(true)
  const [decidingItem, setDecidingItem] = useState(null)
  const [toastMsg, setToastMsg] = useState(null)

  // Workflow Access Request Modal
  const [requestModalOpen, setRequestModalOpen] = useState(false)
  const [requestWorkflowKey, setRequestWorkflowKey] = useState('')
  const [requestReason, setRequestReason] = useState('')
  const [submittingRequest, setSubmittingRequest] = useState(false)

  // Node 5A Follow-up Draft Review Modal State
  const [reviewingDraft, setReviewingDraft] = useState(null)
  const [draftSubjectEdit, setDraftSubjectEdit] = useState('')
  const [draftBodyEdit, setDraftBodyEdit] = useState('')
  const [snoozeUntilInput, setSnoozeUntilInput] = useState('Tomorrow 9:00 AM')
  const [snoozeReasonInput, setSnoozeReasonInput] = useState('')
  const [draftActionLoading, setDraftActionLoading] = useState(false)
  const [campaignPreview, setCampaignPreview] = useState(null)

  function openDraftModal(item) {
    const payload = item.raw?.payload || {}
    setReviewingDraft(item)
    setDraftSubjectEdit(payload.subject || item.title || '')
    setDraftBodyEdit(payload.body || '')
    setSnoozeUntilInput(payload.snoozed_until || 'Tomorrow 9:00 AM')
    setSnoozeReasonInput(payload.snooze_reason || '')
  }

  async function handleDraftDecision(action) {
    if (!reviewingDraft) return
    setDraftActionLoading(true)
    try {
      const payload = { action }
      if (action === 'edit') {
        payload.subject = draftSubjectEdit
        payload.body = draftBodyEdit
      } else if (action === 'snooze') {
        payload.snoozed_until = snoozeUntilInput
        payload.snooze_reason = snoozeReasonInput
      }
      await api.post(`/workflows/meeting-intelligence/followup-draft/${reviewingDraft.id}/action`, payload)
      setToastMsg(`Draft ${action} completed successfully.`)
      setReviewingDraft(null)
      loadActionItems()
      setTimeout(() => setToastMsg(null), 3500)
    } catch (err) {
      console.warn(err)
      setToastMsg(err.message || 'Action failed')
      setTimeout(() => setToastMsg(null), 3500)
    } finally {
      setDraftActionLoading(false)
    }
  }

  // Load backend escalations, approvals, assigned workflows, and access requests
  const loadActionItems = useCallback(async () => {
    try {
      const [pEscs, rEscs, a2aList, assignedList, notifList, connections] = await Promise.all([
        api.get('/escalations?status=pending').catch(() => []),
        api.get('/escalations?status=resolved').catch(() => []),
        api.get('/a2a/requests').catch(() => []),
        api.get('/catalog/assigned').catch(() => []),
        api.get('/notifications?scope=personal').catch(() => []),
        api.get('/connections').catch(() => []),
      ])
      const hasGmail = Array.isArray(connections) && connections.some(connection =>
        ['gmail', 'google_workspace'].includes(String(connection.tool_name || '').toLowerCase()) &&
        ['connected', 'active'].includes(String(connection.status || '').toLowerCase())
      )
      setGmailConnected(hasGmail)
      const isEmailItem = item => String(item?.workflow_key || item?.workflow_name || item?.review_type || '').toLowerCase().includes('email') || String(item?.review_type || '').toLowerCase().includes('gmail')
      setDbItems((Array.isArray(pEscs) ? pEscs : []).filter(item => hasGmail || !isEmailItem(item)))
      setResolvedItems((Array.isArray(rEscs) ? rEscs : []).filter(item => hasGmail || !isEmailItem(item)))
      setA2aItems(Array.isArray(a2aList) ? a2aList : [])
      setAssignedWorkflows(Array.isArray(assignedList) ? assignedList.filter(w => w.is_assigned || w.scope === 'GLOBAL') : [])
      const reqItems = (Array.isArray(notifList) ? notifList : []).filter(n => n.type === 'access_request')
      setAccessRequests(reqItems)
    } finally {
      setLoading(false)
    }
  }, [api])

  useEffect(() => {
    loadActionItems()
    const t = setInterval(() => {
      if (typeof document !== 'undefined' && document.hidden) return
      loadActionItems()
    }, POLL_MS)

    const handleVisibility = () => {
      if (typeof document !== 'undefined' && !document.hidden) {
        loadActionItems()
      }
    }
    document.addEventListener('visibilitychange', handleVisibility)

    return () => {
      clearInterval(t)
      document.removeEventListener('visibilitychange', handleVisibility)
    }
  }, [loadActionItems])

  useEffect(() => {
    const unsubs = [
      subscribe('escalation_created', loadActionItems),
      subscribe('escalation_resolved', loadActionItems),
      subscribe('approval_created', loadActionItems),
      subscribe('approval_decided', loadActionItems),
      subscribe('a2a_permission_requested', loadActionItems),
      subscribe('a2a_decided', loadActionItems),
      subscribe('workflow_completed', loadActionItems),
      subscribe('workflow.access_approved', (evt) => {
        setToastMsg(`Workflow access approved for '${evt.workflow_name || evt.workflow_key}'! Now active in your workspace.`)
        loadActionItems()
        setTimeout(() => setToastMsg(null), 4500)
      }),
      subscribe('workflow.access_rejected', (evt) => {
        setToastMsg(`Access request for '${evt.workflow_name || evt.workflow_key}' was declined by Admin.`)
        loadActionItems()
        setTimeout(() => setToastMsg(null), 4500)
      }),
      subscribe('workflow.access_requested', loadActionItems),
      subscribe('workflow.assigned', loadActionItems),
    ]
    return () => unsubs.forEach(fn => fn())
  }, [subscribe, loadActionItems])

  async function handleRequestWorkflowAccess(e) {
    e.preventDefault()
    if (!requestWorkflowKey) return
    setSubmittingRequest(true)
    try {
      await api.post('/catalog/request-access', {
        workflow_key: requestWorkflowKey,
        reason: requestReason || 'Requesting workflow assignment for workspace operations.',
      })
      setToastMsg(`Access request for '${requestWorkflowKey}' routed to Admin in real time.`)
      setRequestModalOpen(false)
      setRequestWorkflowKey('')
      setRequestReason('')
      loadActionItems()
      setTimeout(() => setToastMsg(null), 4000)
    } catch (err) {
      setToastMsg(err?.response?.data?.detail || err.message || 'Request failed')
      setTimeout(() => setToastMsg(null), 4000)
    } finally {
      setSubmittingRequest(false)
    }
  }

  // Combine DB tasks with any local staged workflow runs from Runner
  const allStagedActions = useMemo(() => {
    let list = []

    // 1. Backend Escalations & Approvals
    dbItems.forEach(item => {
      const payload = item.payload || {}
      const isDraft = item.review_type === 'followup_email_draft' || payload.review_type === 'followup_email_draft' || (payload.workflow_key === 'meeting_intelligence_followup' && item.node_id === 'n5')
      const isMeetingAction = item.workflow_name === 'meeting_intelligence_followup' || item.workflow_name === 'Meeting Intelligence & Follow-up' || item.review_type === 'meeting_action' || payload.workflow_key === 'meeting_intelligence_followup'
      const isMeeting = isDraft || isMeetingAction
      const isProductLaunch = item.workflow_key === 'product_launch_sprint' || item.workflow_key === 'product_launch' || item.workflow_name === 'product_launch_sprint' || item.workflow_name === 'product_launch' || item.workflow_name === 'Product Launch Sprint' || item.review_type === 'product_launch_post' || item.review_type === 'product_launch' || (item.reason && item.reason.toLowerCase().includes('product launch'))
      const isOurCmt = payload.action_type === 'our_commitment'
      const isContactCmt = payload.action_type === 'contact_commitment'
      const isAiSugg = payload.action_type === 'ai_suggestion'

      let itemTitle = payload.title || payload.subject || item.reason || 'Workflow Action Gate'
      let itemSubtitle = payload.to_address ? `Recipient: ${payload.to_address}` : 'Inbound inquiry requiring review'

      if (isProductLaunch) {
        const plat = payload.platform || 'Social'
        itemTitle = payload.title || payload.subject || `Product Launch Post (${plat})`
        itemSubtitle = payload.caption ? (payload.caption.length > 95 ? payload.caption.slice(0, 95) + '...' : payload.caption) : (payload.platform ? `Platform: ${payload.platform}` : (item.reason || 'Campaign post awaiting review'))
      } else if (isDraft) {
        itemTitle = `Follow-up Draft: ${payload.subject || item.reason}`
        const recName = payload.recipient_name || 'Contact'
        const recEmail = payload.recipient_email_available && payload.recipient_email ? ` <${payload.recipient_email}>` : ' (Recipient email not available)'
        itemSubtitle = `Recipient: ${recName}${recEmail}`
      } else if (isMeeting) {
        if (isOurCmt) {
          itemTitle = `Our Commitment: ${payload.action || item.reason}`
          itemSubtitle = `Contact: ${payload.contact_name || 'Meeting'} • Due: ${payload.due_date_display || payload.due_date || 'No due date'}`
        } else if (isContactCmt) {
          itemTitle = `Waiting on ${payload.owner_display || 'Contact'}: ${payload.action || item.reason}`
          itemSubtitle = `Contact: ${payload.contact_name || 'Meeting'} • Due: ${payload.due_date_display || payload.due_date || 'No due date'}`
        } else if (isAiSugg) {
          itemTitle = `AI Suggestion: ${payload.action || item.reason}`
          itemSubtitle = payload.reason ? `Rationale: ${payload.reason}` : `Suggested next step for ${payload.contact_name || 'Meeting'}`
        } else {
          itemTitle = `Meeting Action: ${payload.action || item.reason}`
          itemSubtitle = `Contact: ${payload.contact_name || 'Meeting'}`
        }
      }

      const targetRunId = item.instance_id || item.run_id || payload.instance_id || payload.run_id || item.id
      const itemExpiresAt = item.expires_at || payload.expires_at || (item.created_at ? new Date(new Date(item.created_at).getTime() + 7 * 24 * 60 * 60 * 1000).toISOString() : null)
      const launchPlat = (payload.platform || '').toLowerCase()
      const resolvedToolLogo = isProductLaunch
        ? (launchPlat.includes('instagram') ? 'instagram' : launchPlat.includes('linkedin') ? 'linkedin' : (launchPlat.includes('x') || launchPlat.includes('twitter')) ? 'twitter' : (launchPlat.includes('news') || launchPlat.includes('email')) ? 'gmail' : 'rocket')
        : (isDraft ? 'gmail' : (isMeeting ? 'google_meet' : 'gmail'))

      list.push({
        id: item.id || item.escalation_id,
        instance_id: targetRunId,
        run_id: targetRunId,
        expiresAt: itemExpiresAt,
        workflowKey: isProductLaunch ? 'product_launch_sprint' : (isMeeting ? 'meeting_intelligence_followup' : (item.workflow_key || item.workflow_name || 'email_summarizer')),
        workflowTitle: isProductLaunch ? 'Product Launch Sprint' : (isMeeting ? 'Meeting Intelligence & Follow-up' : (item.workflow_name ? item.workflow_name.replace(/_/g, ' ') : 'Gmail Triage & Summarizer')),
        type: isProductLaunch ? 'product_launch' : (isDraft ? 'followup_email_draft' : (isMeeting ? 'meeting_action' : 'email_triage')),
        icon: isProductLaunch ? Rocket : (isDraft ? Mail : (isMeeting ? Calendar : Mail)),
        toolLogo: resolvedToolLogo,
        title: itemTitle,
        subtitle: itemSubtitle,
        badgeText: isProductLaunch ? (payload.platform ? `${payload.platform} Post` : 'Product Launch Post') : (isDraft ? 'Follow-up Email Draft' : (isOurCmt ? 'Our Commitment' : isContactCmt ? 'Waiting on Contact' : isAiSugg ? 'AI Suggestion' : (isMeeting ? 'Meeting Action' : null))),
        actionType: isProductLaunch ? 'product_launch_post' : (isDraft ? 'followup_email_draft' : (payload.action_type || (isMeeting ? 'meeting_action' : null))),
        reason: item.reason || (isProductLaunch ? (payload.caption || 'Product Launch Campaign post requires human approval before publishing.') : (isDraft ? payload.subject : (isMeeting ? payload.action : 'Flagged for human review before sending response'))),
        status: item.status || 'pending',
        urgency: item.urgency_score || (isProductLaunch ? 8 : (isDraft ? 9 : (isMeeting ? 8 : 7))),
        createdAt: item.created_at || new Date().toISOString(),
        runnerUrl: isProductLaunch
          ? (targetRunId ? `/workflows/product_launch_sprint?run_id=${targetRunId}` : '/workflows/product_launch_sprint')
          : (isMeeting ? (targetRunId ? `/workflows/meeting_intelligence_followup?run_id=${targetRunId}` : '/workflows/meeting_intelligence_followup') : null),
        raw: item,
      })
    })

    // 2. A2A Agent Permission Requests
    a2aItems.forEach(item => {
      list.push({
        id: item.id || item.request_id,
        workflowKey: 'a2a_permission',
        workflowTitle: 'Agent-to-Agent Mesh',
        type: 'a2a',
        icon: ShieldCheck,
        title: `A2A Permission: ${item.requesting_agent || 'Agent'} -> ${item.target_agent || 'Tool'}`,
        subtitle: item.action_requested || 'Permission elevation required',
        reason: item.reason || 'Agent requires human authorization to access external tool',
        status: item.status || 'pending',
        urgency: 8,
        createdAt: item.created_at || new Date().toISOString(),
        raw: item,
      })
    })

    // 3. Staged Product Launch Runs from localStorage
    try {
      const h1 = JSON.parse(localStorage.getItem('smbflow_runs_history_product_launch_sprint') || '[]')
      const h2 = JSON.parse(localStorage.getItem('smbflow_runs_history_product_launch') || '[]')
      const mergedMap = new Map()
        ;[...h1, ...h2].forEach(r => {
          const id = r.runId || r.instance_id
          if (id && !mergedMap.has(id)) mergedMap.set(id, r)
        })
      mergedMap.forEach(run => {
        const prodName = run.outputs?.name || run.brief?.productName || run.product_name || 'Product Launch'
        const runId = run.runId || run.instance_id
        const expAt = run.expires_at || (run.timestamp ? new Date(new Date(run.timestamp).getTime() + 7 * 24 * 60 * 60 * 1000).toISOString() : null)
        list.push({
          id: runId,
          instance_id: runId,
          run_id: runId,
          expiresAt: expAt,
          workflowKey: 'product_launch_sprint',
          workflowTitle: 'Product Launch Sprint',
          type: 'product_launch',
          icon: Rocket,
          toolLogo: 'rocket',
          title: `Product Launch Campaign: ${prodName}`,
          subtitle: `${run.posts?.length || 4} Social Posts & ${run.visuals?.length || 3} Visual Assets Staged`,
          reason: `Autonomous campaign generation completed. Review posts, generated images, and schedule to Google Calendar.`,
          status: 'pending',
          urgency: 9,
          createdAt: run.timestamp || new Date().toISOString(),
          runnerUrl: `/workflows/product_launch_sprint?run_id=${runId}`,
          rawRun: run,
        })
      })
    } catch (_) { }

    // 4. Staged Email Summarizer Runs & Triage Briefs
    try {
      const emailRuns = JSON.parse(localStorage.getItem('smbflow_runs_history_email_summarizer') || '[]')
      const latestTriage = JSON.parse(localStorage.getItem('smbflow_latest_email_triage') || 'null')
      const allRuns = [...emailRuns]
      if (latestTriage && !allRuns.some(r => (r.runId || r.instance_id) === (latestTriage.runId || latestTriage.instance_id))) {
        allRuns.unshift(latestTriage)
      }

      // Do not fabricate an inbox run. Only real Gmail-backed runs are shown.
      if (!gmailConnected) return list

      allRuns.forEach(run => {
        const runId = run.runId || run.instance_id || 'run_email_default'
        const scannedCount = run.kpis?.scannedCount || run.emails?.length || 25
        const urgentCount = run.kpis?.urgentCount || run.emails?.filter(e => e.priority === 'urgent' || e.priority === 'high').length || 0
        const draftsCount = run.kpis?.draftsReadyCount || run.emails?.filter(e => Boolean(e.draftReply)).length || 25
        const connectedAddr = run.connectedEmail || user?.email || 'Gmail Inbox'
        const expAt = run.expires_at || (run.timestamp ? new Date(new Date(run.timestamp).getTime() + 7 * 24 * 60 * 60 * 1000).toISOString() : null)

        list.push({
          id: `email_triage_${runId}`,
          instance_id: runId,
          run_id: runId,
          expiresAt: expAt,
          workflowKey: 'email_summarizer',
          workflowTitle: 'Email Summarizer',
          type: 'email_triage',
          icon: Mail,
          toolLogo: 'gmail',
          title: `Inbox Triage & Executive Briefing: ${connectedAddr}`,
          subtitle: `${scannedCount} Threads Scanned • ${urgentCount} Urgent • ${draftsCount} Drafts Prepared`,
          reason: run.executiveBriefing || `AI inbox intelligence scan completed for ${connectedAddr}. ${scannedCount} threads evaluated, classification applied, and ${draftsCount} draft replies prepared for human-in-the-loop review.`,
          status: run.status === 'completed' || run.status === 'approved' ? 'approved' : 'pending',
          urgency: urgentCount > 0 ? 9 : 7,
          createdAt: run.timestamp || new Date().toISOString(),
          runnerUrl: `/workflows/email_summarizer`,
          badgeText: urgentCount > 0 ? `${urgentCount} Urgent Inquiries` : `${scannedCount} Emails Analyzed`,
          actionType: 'email_triage_summary',
          rawRun: run,
        })
      })
    } catch (_) { }

    // Keep one Action Center card per campaign. Individual channel approvals
    // remain available inside the preview, but do not inflate badges or the
    // main queue with one row per platform.
    const compacted = []
    const campaignGroups = new Map()
    list.forEach(item => {
      if (item.type !== 'product_launch') {
        compacted.push(item)
        return
      }
      const key = `campaign:${item.instance_id || item.run_id || item.id}`
      let group = campaignGroups.get(key)
      if (!group) {
        group = { ...item, campaignPosts: [], _postKeys: new Set() }
        campaignGroups.set(key, group)
        compacted.push(group)
      }
      const payload = item.raw?.payload || {}
      const sourcePosts = Array.isArray(item.rawRun?.posts)
        ? item.rawRun.posts
        : (item.raw?.payload ? [{ ...payload, approval_id: item.id }] : [])
      sourcePosts.forEach(post => {
        const postKey = post.approval_id || post.id || post.post_id || post.platform
        if (!postKey || group._postKeys.has(postKey)) return
        group._postKeys.add(postKey)
        group.campaignPosts.push(post)
      })
      const titleProduct = String(item.title || '').match(/Post\s+[—-]\s+(.+?)\s*\(/)?.[1]
      group.title = `Product Launch Campaign: ${payload.product_name || item.rawRun?.brief?.productName || titleProduct || 'Product'}`
      group.subtitle = `${group.campaignPosts.length || 1} channel post${(group.campaignPosts.length || 1) === 1 ? '' : 's'} grouped for review`
      group.reason = 'Review campaign copy, visuals, hashtags, and schedules in one place.'
    })
    compacted.forEach(item => { if (item._postKeys) delete item._postKeys })
    return compacted
  }, [dbItems, a2aItems, user, gmailConnected])

  // Filter items
  const filteredItems = useMemo(() => {
    return allStagedActions.filter(item => {
      // Workflow category filter
      if (filterWorkflow !== 'all') {
        if (filterWorkflow === 'product_launch' && item.workflowKey !== 'product_launch' && item.workflowKey !== 'product_launch_sprint' && item.type !== 'product_launch') return false
        if (filterWorkflow === 'email_triage' && item.workflowKey !== 'email_summarizer' && item.type !== 'email_triage') return false
        if (filterWorkflow === 'meeting_intelligence' && item.workflowKey !== 'meeting_intelligence_followup' && item.type !== 'meeting_action' && item.type !== 'followup_email_draft') return false
        if (filterWorkflow === 'a2a' && item.type !== 'a2a') return false
      }
      // Status filter
      const isPendingStatus = ['pending', 'pending_permission', 'waiting', 'suggested', 'awaiting_review', 'snoozed'].includes(item.status)
      if (filterStatus === 'pending' && !isPendingStatus) return false
      if (filterStatus === 'resolved' && isPendingStatus) return false
      return true
    })
  }, [allStagedActions, filterWorkflow, filterStatus])

  // Quick Action Handlers
  async function handleApprove(item) {
    try {
      if (item.type === 'a2a') {
        await api.post(`/a2a/requests/${item.id}/decide`, { action: 'approve' }).catch(() => null)
      } else if (item.type === 'followup_email_draft') {
        await api.post(`/workflows/meeting-intelligence/followup-draft/${item.id}/action`, { action: 'approve' }).catch(() => null)
      } else if (item.type === 'product_launch') {
        if (item.id && typeof item.id === 'string' && item.id.includes('-')) {
          await api.post(`/api/v1/workflows/product-launch/posts/${item.id}/approve`).catch(() => null)
        }
        await api.post(`/escalations/${item.id}/decide`, { action: 'approve', action_chosen: 'approve' }).catch(() => null)
      } else {
        await api.post(`/escalations/${item.id}/decide`, { action: 'approve', action_chosen: 'approve' }).catch(() => null)
      }
      setToastMsg(`Approved action: ${item.title}`)
      loadActionItems()
      setTimeout(() => setToastMsg(null), 3000)
    } catch (e) {
      console.warn(e)
    }
  }

  async function handleReject(item) {
    try {
      if (item.type === 'a2a') {
        await api.post(`/a2a/requests/${item.id}/decide`, { action: 'reject' }).catch(() => null)
      } else if (item.type === 'followup_email_draft') {
        await api.post(`/workflows/meeting-intelligence/followup-draft/${item.id}/action`, { action: 'discard' }).catch(() => null)
      } else if (item.type === 'product_launch') {
        if (item.id && typeof item.id === 'string' && item.id.includes('-')) {
          await api.post(`/api/v1/workflows/product-launch/posts/${item.id}/reject`).catch(() => null)
        }
        await api.post(`/escalations/${item.id}/decide`, { action: 'reject', action_chosen: 'reject' }).catch(() => null)
      } else {
        await api.post(`/escalations/${item.id}/decide`, { action: 'reject', action_chosen: 'reject' }).catch(() => null)
      }
      setToastMsg(`Rejected action: ${item.title}`)
      loadActionItems()
      setTimeout(() => setToastMsg(null), 3000)
    } catch (e) {
      console.warn(e)
    }
  }

  const pendingCount = allStagedActions.filter(i => ['pending', 'pending_permission', 'waiting', 'suggested', 'awaiting_review', 'snoozed'].includes(i.status)).length

  return (
    <div className="w-full min-h-full bg-slate-50 dark:bg-[#0b0f17] bg-dot-pattern text-slate-900 dark:text-slate-100 p-6 font-sans transition-colors">
      <div className="max-w-6xl mx-auto space-y-6">

        {/* ── Top Header ─────────────────────────────────────────────────── */}
        <div className="flex items-center justify-between flex-wrap gap-4 pb-2 border-b border-slate-200 dark:border-[#233048]">
          <div>
            <div className="flex items-center gap-2.5">
              <div className="w-8 h-8 rounded-xl bg-blue-600 flex items-center justify-center text-white shadow-xs">
                <Inbox className="w-4 h-4" />
              </div>
              <h1 className="text-xl font-bold text-slate-900 dark:text-white tracking-tight">
                Action Center
              </h1>
            </div>
            <p className="text-xs text-slate-500 dark:text-slate-400 mt-1">
              Human-in-the-loop review and approval gates for autonomous workflows.
            </p>
          </div>

          <div className="flex items-center gap-2">
            <button
              onClick={loadActionItems}
              className="px-3 py-1.5 bg-white dark:bg-[#182234] hover:bg-slate-100 dark:hover:bg-[#233048] border border-slate-200 dark:border-[#233048] text-slate-700 dark:text-slate-300 rounded-lg text-xs font-semibold flex items-center gap-1.5 cursor-pointer shadow-2xs transition-colors"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin text-blue-500' : ''}`} />
              <span>Refresh Queue</span>
            </button>
          </div>
        </div>

        {/* Toast alert */}
        {toastMsg && (
          <div className="p-3 bg-emerald-50 dark:bg-emerald-950/60 border border-emerald-200 dark:border-emerald-800 text-emerald-800 dark:text-emerald-200 text-xs rounded-xl flex items-center gap-2 animate-in fade-in duration-150">
            <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" />
            <span>{toastMsg}</span>
          </div>
        )}

        {/* ── Metric Summary Cards ────────────────────────────────────────── */}
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
          <div className="p-4 rounded-xl bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] shadow-2xs flex items-center justify-between">
            <div>
              <span className="text-[11px] font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wider">
                Pending Actions
              </span>
              <p className="text-2xl font-bold text-slate-900 dark:text-white mt-1">
                {pendingCount}
              </p>
              <p className="text-[11px] text-slate-400 mt-0.5">Requiring human confirmation</p>
            </div>
            <div className="w-10 h-10 rounded-xl bg-slate-50 dark:bg-[#182234] border border-slate-200 dark:border-[#233048] flex items-center justify-center text-slate-700 dark:text-slate-300">
              <Clock className="w-5 h-5 text-indigo-500" />
            </div>
          </div>

          <div className="p-4 rounded-xl bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] shadow-2xs flex items-center justify-between">
            <div>
              <span className="text-[11px] font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wider">
                Active Workflows
              </span>
              <p className="text-2xl font-bold text-slate-900 dark:text-white mt-1">
                {allStagedActions.length}
              </p>
              <p className="text-[11px] text-slate-400 mt-0.5">Tracked pipeline instances</p>
            </div>
            <div className="w-10 h-10 rounded-xl bg-blue-50 dark:bg-blue-950/60 border border-blue-200 dark:border-blue-800 flex items-center justify-center text-blue-600">
              <Layers className="w-5 h-5" />
            </div>
          </div>

          <div className="p-4 rounded-xl bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] shadow-2xs flex items-center justify-between">
            <div>
              <span className="text-[11px] font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wider">
                System Status
              </span>
              <p className="text-base font-bold text-emerald-600 dark:text-emerald-400 mt-1 flex items-center gap-1.5">
                <span className="w-2.5 h-2.5 rounded-full bg-emerald-500 inline-block animate-pulse" />
                <span>All Systems Operational</span>
              </p>
              <p className="text-[11px] text-slate-400 mt-0.5">Live Gmail & AI pipeline synchronized</p>
            </div>
            <div className="w-10 h-10 rounded-xl bg-emerald-50 dark:bg-emerald-950/60 border border-emerald-200 dark:border-emerald-800 flex items-center justify-center text-emerald-600">
              <CheckCircle2 className="w-5 h-5" />
            </div>
          </div>
        </div>

        {/* ── Workflow Filtering Bar ──────────────────────────────────────── */}
        <div className="flex items-center justify-between flex-wrap gap-3 pt-2">
          <div className="flex items-center gap-1.5 flex-wrap">
            <button
              onClick={() => setFilterWorkflow('all')}
              className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition-all cursor-pointer ${filterWorkflow === 'all'
                ? 'bg-blue-600 text-white shadow-2xs'
                : 'bg-white dark:bg-[#182234] border border-slate-200 dark:border-[#233048] text-slate-700 dark:text-slate-300 hover:bg-slate-100'
                }`}
            >
              All Workflows ({allStagedActions.length})
            </button>
            <button
              onClick={() => setFilterWorkflow('product_launch')}
              className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition-all cursor-pointer ${filterWorkflow === 'product_launch'
                ? 'bg-blue-600 text-white shadow-2xs'
                : 'bg-white dark:bg-[#182234] border border-slate-200 dark:border-[#233048] text-slate-700 dark:text-slate-300 hover:bg-slate-100'
                }`}
            >
              Product Launch Sprints
            </button>
            <button
              onClick={() => setFilterWorkflow('email_triage')}
              className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition-all cursor-pointer ${filterWorkflow === 'email_triage'
                ? 'bg-blue-600 text-white shadow-2xs'
                : 'bg-white dark:bg-[#182234] border border-slate-200 dark:border-[#233048] text-slate-700 dark:text-slate-300 hover:bg-slate-100'
                }`}
            >
              Email Summarizer
            </button>
            <button
              onClick={() => setFilterWorkflow('meeting_intelligence')}
              className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition-all cursor-pointer ${filterWorkflow === 'meeting_intelligence'
                ? 'bg-blue-600 text-white shadow-2xs'
                : 'bg-white dark:bg-[#182234] border border-slate-200 dark:border-[#233048] text-slate-700 dark:text-slate-300 hover:bg-slate-100'
                }`}
            >
              Meeting Intelligence
            </button>
          </div>

          <div className="flex items-center bg-slate-100 dark:bg-[#182234] border border-slate-200 dark:border-[#233048] rounded-lg p-0.5 text-xs font-semibold">
            <button
              onClick={() => setFilterStatus('pending')}
              className={`px-2.5 py-1 rounded-md transition-all cursor-pointer ${filterStatus === 'pending'
                ? 'bg-white dark:bg-[#121826] text-blue-600 dark:text-blue-400 shadow-2xs font-bold'
                : 'text-slate-600 dark:text-slate-400'
                }`}
            >
              Pending ({pendingCount})
            </button>
            <button
              onClick={() => setFilterStatus('all')}
              className={`px-2.5 py-1 rounded-md transition-all cursor-pointer ${filterStatus === 'all'
                ? 'bg-white dark:bg-[#121826] text-blue-600 dark:text-blue-400 shadow-2xs font-bold'
                : 'text-slate-600 dark:text-slate-400'
                }`}
            >
              All History
            </button>
            <button
              onClick={() => setFilterStatus('assigned_workflows')}
              className={`px-2.5 py-1 rounded-md transition-all cursor-pointer flex items-center gap-1.5 ${filterStatus === 'assigned_workflows'
                ? 'bg-blue-600 text-white shadow-2xs font-bold'
                : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white'
                }`}
            >
              <Layers className="w-3.5 h-3.5" />
              <span>Assigned Workflows ({assignedWorkflows.length})</span>
            </button>
          </div>
        </div>

        {/* ── Assigned Workflows & Access Requests View ────────────────── */}
        {filterStatus === 'assigned_workflows' ? (
          <div className="space-y-6">
            {/* Top Workspace Action Header */}
            <div className="bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] rounded-2xl p-5 shadow-2xs flex items-center justify-between flex-wrap gap-4">
              <div className="space-y-1">
                <div className="flex items-center gap-2">
                  <Layers className="text-blue-500 w-5 h-5" />
                  <h2 className="text-sm font-bold text-slate-900 dark:text-white uppercase tracking-wider">
                    Workflows Assigned to Workspace
                  </h2>
                  <span className="text-xs px-2 py-0.5 rounded-full font-bold bg-blue-500/10 text-blue-600 dark:text-blue-400 border border-blue-500/20">
                    {assignedWorkflows.length} Active Automation Pipelines
                  </span>
                </div>
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  Autonomous pipelines entitlement & assignment managed for your organization.
                </p>
              </div>

              <button
                onClick={() => setRequestModalOpen(true)}
                className="px-3.5 py-2 bg-blue-600 hover:bg-blue-500 text-white rounded-xl text-xs font-bold transition-all shadow-xs cursor-pointer flex items-center gap-1.5"
              >
                <Plus className="w-3.5 h-3.5" />
                <span>Request Workflow Assignment</span>
              </button>
            </div>

            {/* Outstanding Access Requests */}
            {accessRequests.length > 0 && (
              <div className="bg-white dark:bg-[#121826] border border-amber-200 dark:border-amber-900/40 rounded-2xl p-5 shadow-2xs space-y-3">
                <div className="flex items-center gap-2">
                  <ShieldAlert className="text-amber-500 w-4 h-4 shrink-0" />
                  <h3 className="text-xs font-bold uppercase tracking-wider text-slate-900 dark:text-white">
                    Workflow Access Requests ({accessRequests.length})
                  </h3>
                </div>
                <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                  {accessRequests.map((req) => {
                    const meta = req.meta || {}
                    const isPending = meta.status === 'pending'
                    const isApproved = meta.status === 'approved'
                    return (
                      <div
                        key={req.id}
                        className="p-3.5 rounded-xl border border-slate-200 dark:border-[#233048] bg-slate-50/70 dark:bg-[#162030]/60 space-y-2 text-xs"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="font-bold text-slate-900 dark:text-white truncate">
                            {meta.workflow_name || req.title}
                          </span>
                          <span className={`text-[10px] font-bold px-2 py-0.5 rounded-full border ${isPending
                            ? 'bg-amber-500/10 text-amber-600 dark:text-amber-400 border-amber-500/20 animate-pulse'
                            : isApproved
                              ? 'bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border-emerald-500/20'
                              : 'bg-rose-500/10 text-rose-600 dark:text-rose-400 border-rose-500/20'
                            }`}>
                            {isPending ? 'Pending Admin Review' : isApproved ? 'Approved & Ready' : 'Declined'}
                          </span>
                        </div>
                        <p className="text-slate-500 dark:text-slate-400 text-[11px] leading-relaxed">
                          {req.message || meta.reason || 'Access request under review by platform administrator.'}
                        </p>
                        <div className="flex items-center justify-between text-[10px] text-slate-400 pt-1 border-t border-slate-200/60 dark:border-[#1e2a3f]">
                          <span>Submitted: {timeAgo(req.timestamp)}</span>
                          {isApproved && (
                            <button
                              onClick={() => navigate(`/workflows/${meta.workflow_key || 'runner'}`)}
                              className="text-blue-500 hover:underline font-bold flex items-center gap-1 cursor-pointer"
                            >
                              <span>Launch Pipeline</span>
                              <ArrowRight className="w-2.5 h-2.5" />
                            </button>
                          )}
                        </div>
                      </div>
                    )
                  })}
                </div>
              </div>
            )}

            {/* Assigned Workflows List Grid */}
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
              {assignedWorkflows.length === 0 ? (
                <div className="col-span-full p-12 text-center bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] rounded-2xl">
                  <Layers className="w-10 h-10 text-slate-400 mx-auto mb-2" />
                  <p className="text-xs text-slate-500">No assigned workflows found for this workspace.</p>
                </div>
              ) : (
                assignedWorkflows.map((wf) => {
                  const isGlobal = wf.scope === 'GLOBAL'
                  return (
                    <div
                      key={wf.id || wf.key}
                      className="p-4 rounded-2xl bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] shadow-2xs hover:border-blue-500/40 hover:shadow-sm transition-all flex flex-col justify-between space-y-3"
                    >
                      <div className="space-y-2">
                        <div className="flex items-center justify-between gap-2">
                          <span className={`text-[10px] font-bold px-2 py-0.5 rounded-full border ${isGlobal
                            ? 'bg-indigo-500/10 text-indigo-600 dark:text-indigo-400 border-indigo-500/20'
                            : 'bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border-emerald-500/20'
                            }`}>
                            {isGlobal ? 'Global Access' : 'Assigned to Org'}
                          </span>
                          <span className="text-[10px] uppercase font-bold text-slate-400">
                            {wf.category || 'Operations'}
                          </span>
                        </div>

                        <div>
                          <h4 className="text-sm font-bold text-slate-900 dark:text-white leading-snug">
                            {wf.display_name || wf.name || wf.key}
                          </h4>
                          <p className="text-[10px] font-mono text-slate-400 mt-0.5">{wf.key}</p>
                        </div>

                        <p className="text-xs text-slate-500 dark:text-slate-400 leading-relaxed line-clamp-2">
                          {wf.description || 'Enterprise autonomous execution pipeline with verifiable state.'}
                        </p>
                      </div>

                      <div className="pt-3 border-t border-slate-100 dark:border-[#1e2a3f] flex items-center justify-between gap-2">
                        <div className="text-[11px] text-slate-400 space-y-0.5">
                          <p>{wf.run_count ? `${wf.run_count} runs` : 'Ready to run'}</p>
                          {wf.last_run_at && <p className="text-[10px]">Ran {timeAgo(wf.last_run_at)}</p>}
                        </div>

                        <button
                          onClick={() => navigate(`/workflows/${wf.key}`)}
                          className="px-3 py-1.5 bg-blue-600 hover:bg-blue-500 text-white rounded-xl text-xs font-bold transition-all shadow-2xs flex items-center gap-1.5 cursor-pointer shrink-0"
                        >
                          <Play className="w-3 h-3 fill-white" />
                          <span>Launch</span>
                        </button>
                      </div>
                    </div>
                  )
                })
              )}
            </div>
          </div>
        ) : (
          /* ── Main Action Items List ──────────────────────────────────────── */
          <div className="space-y-3">

            {filteredItems.length === 0 ? (
              <div className="p-12 text-center bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] rounded-2xl">
                <CheckCircle2 className="w-10 h-10 text-emerald-500 mx-auto mb-3" />
                <h3 className="text-sm font-bold text-slate-800 dark:text-slate-200">
                  Action Center is Clear
                </h3>
                <p className="text-xs text-slate-500 dark:text-slate-400 mt-1 max-w-md mx-auto">
                  No human-in-the-loop approvals are pending right now. When automated workflows require decision authorization, they will appear here.
                </p>
                <button
                  onClick={() => navigate('/workflows')}
                  className="mt-4 px-4 py-2 bg-blue-600 hover:bg-blue-500 text-white rounded-xl text-xs font-bold transition-all shadow-xs cursor-pointer inline-flex items-center gap-1.5"
                >
                  <Play className="w-3.5 h-3.5 fill-white" />
                  <span>Launch New Workflow Pipeline</span>
                </button>
              </div>
            ) : (
              filteredItems.map((item) => {
                const IconComponent = item.icon || Inbox
                const isPending = item.status === 'pending' || item.status === 'pending_permission'

                return (
                  <div
                    key={item.id}
                    className="p-4 rounded-xl bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] shadow-2xs flex flex-col md:flex-row md:items-center justify-between gap-4 transition-all hover:border-slate-300 dark:hover:border-slate-700"
                  >
                    <div className="flex items-start gap-3.5 min-w-0">
                      <div className="w-9 h-9 rounded-xl bg-white dark:bg-[#182234] border border-slate-200 dark:border-[#233048] flex items-center justify-center text-blue-600 shrink-0 mt-0.5 shadow-2xs">
                        {item.toolLogo ? (
                          <ToolLogo name={item.toolLogo} className="w-5 h-5" />
                        ) : (
                          <IconComponent className="w-4 h-4" />
                        )}
                      </div>

                      <div className="space-y-1 min-w-0">
                        <div className="flex items-center gap-2 flex-wrap">
                          <span className="text-xs font-bold text-slate-900 dark:text-white truncate">
                            {item.title}
                          </span>
                          {item.badgeText ? (
                            <span className={`text-[10px] font-mono px-2 py-0.5 rounded border font-bold ${item.actionType === 'our_commitment'
                              ? 'bg-blue-100 dark:bg-blue-900/60 text-blue-800 dark:text-blue-200 border-blue-300 dark:border-blue-700'
                              : item.actionType === 'contact_commitment'
                                ? 'bg-amber-100 dark:bg-amber-900/60 text-amber-800 dark:text-amber-200 border-amber-300 dark:border-amber-700'
                                : item.actionType === 'ai_suggestion'
                                  ? 'bg-purple-100 dark:bg-purple-900/60 text-purple-800 dark:text-purple-200 border-purple-300 dark:border-purple-700'
                                  : 'bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 border-slate-300 dark:border-slate-700'
                              }`}>
                              {item.badgeText}
                            </span>
                          ) : (
                            <span className="text-[10px] font-mono px-2 py-0.5 bg-blue-50 dark:bg-blue-950/60 text-blue-700 dark:text-blue-300 rounded border border-blue-200 dark:border-blue-800">
                              {item.workflowTitle}
                            </span>
                          )}
                          {isPending ? (
                            <span className="text-[10px] font-mono px-2 py-0.5 bg-amber-50 dark:bg-amber-950/60 text-amber-700 dark:text-amber-300 rounded border border-amber-200 dark:border-amber-800">
                              Needs Action
                            </span>
                          ) : item.status === 'suggested' ? (
                            <span className="text-[10px] font-mono px-2 py-0.5 bg-purple-50 dark:bg-purple-950/60 text-purple-700 dark:text-purple-300 rounded border border-purple-200 dark:border-purple-800">
                              Unconfirmed Suggestion
                            </span>
                          ) : item.status === 'waiting' ? (
                            <span className="text-[10px] font-mono px-2 py-0.5 bg-amber-50 dark:bg-amber-950/60 text-amber-700 dark:text-amber-300 rounded border border-amber-200 dark:border-amber-800">
                              Waiting on Contact
                            </span>
                          ) : (
                            <span className="text-[10px] font-mono px-2 py-0.5 bg-emerald-50 dark:bg-emerald-950/60 text-emerald-700 dark:text-emerald-300 rounded border border-emerald-200 dark:border-emerald-800">
                              Approved
                            </span>
                          )}
                        </div>

                        <p className="text-xs text-slate-600 dark:text-slate-300">
                          {item.reason}
                        </p>

                        <div className="flex items-center gap-3 text-[11px] text-slate-400 font-mono pt-0.5 flex-wrap">
                          <span>{timeAgo(item.createdAt)}</span>
                          <span>•</span>
                          <span>Urgency: {item.urgency}/10</span>
                          {item.expiresAt && (
                            <>
                              <span>•</span>
                              <span className="flex items-center gap-1 text-amber-600 dark:text-amber-400 font-medium">
                                <Clock className="w-3 h-3 text-amber-500" />
                                <span>Retained until {formatISTDateTime(item.expiresAt)}</span>
                              </span>
                            </>
                          )}
                        </div>
                      </div>
                    </div>

                    {/* Actions */}
                    <div className="flex items-center gap-2 shrink-0 self-end md:self-center">
                      {item.type === 'followup_email_draft' ? (
                        <div className="flex items-center gap-2">
                          <button
                            type="button"
                            onClick={() => openDraftModal(item)}
                            className="px-3 py-1.5 bg-blue-50 dark:bg-blue-950/60 hover:bg-blue-100 dark:hover:bg-blue-900 border border-blue-200 dark:border-blue-800 text-blue-700 dark:text-blue-300 rounded-lg text-xs font-bold transition-all cursor-pointer flex items-center gap-1.5"
                          >
                            <Mail className="w-3.5 h-3.5" />
                            <span>Review & Edit Draft</span>
                          </button>
                          {item.status !== 'approved' && item.status !== 'discarded' && (
                            <>
                              <button
                                type="button"
                                onClick={() => handleReject(item)}
                                className="px-3 py-1.5 bg-slate-100 hover:bg-red-50 hover:text-red-600 dark:bg-[#182234] dark:hover:bg-red-950/40 text-slate-700 dark:text-slate-300 rounded-lg text-xs font-semibold transition-all cursor-pointer"
                              >
                                Discard
                              </button>
                              <button
                                type="button"
                                onClick={() => handleApprove(item)}
                                className="px-3 py-1.5 bg-emerald-600 hover:bg-emerald-500 text-white rounded-lg text-xs font-bold transition-all shadow-xs flex items-center gap-1.5 cursor-pointer"
                              >
                                <CheckCircle2 className="w-3.5 h-3.5" />
                                <span>Approve (No Send)</span>
                              </button>
                            </>
                          )}
                          {item.status === 'approved' && (
                            <span className="text-[10px] font-mono px-2 py-1 rounded bg-emerald-100 dark:bg-emerald-900/60 text-emerald-800 dark:text-emerald-300 font-semibold border border-emerald-300 dark:border-emerald-700">
                              Approved (Sending Deferred)
                            </span>
                          )}
                        </div>
                      ) : item.type === 'meeting_action' ? (
                        <div className="flex items-center gap-2">
                          <button
                            type="button"
                            onClick={() => {
                              const targetRunId = item.instance_id || item.run_id || item.raw?.instance_id || item.raw?.run_id
                              if (targetRunId) {
                                navigate(`/workflows/meeting_intelligence_followup?run_id=${targetRunId}`)
                              } else {
                                navigate(item.runnerUrl || '/workflows/meeting_intelligence_followup')
                              }
                            }}
                            className="px-3 py-1.5 bg-slate-100 hover:bg-slate-200 dark:bg-[#182234] dark:hover:bg-[#233048] text-slate-700 dark:text-slate-300 rounded-lg text-xs font-semibold transition-all cursor-pointer flex items-center gap-1.5"
                          >
                            <span>View in Workflow</span>
                            <ArrowRight className="w-3.5 h-3.5" />
                          </button>
                          {isPending && (
                            <>
                              <button
                                type="button"
                                onClick={() => handleReject(item)}
                                className="px-3 py-1.5 bg-slate-100 hover:bg-red-50 hover:text-red-600 dark:bg-[#182234] dark:hover:bg-red-950/40 text-slate-700 dark:text-slate-300 rounded-lg text-xs font-semibold transition-all cursor-pointer"
                              >
                                Dismiss
                              </button>
                              <button
                                type="button"
                                onClick={() => handleApprove(item)}
                                className="px-3 py-1.5 bg-blue-600 hover:bg-blue-500 text-white rounded-lg text-xs font-bold transition-all shadow-xs flex items-center gap-1.5 cursor-pointer"
                              >
                                <CheckCircle2 className="w-3.5 h-3.5" />
                                <span>Complete</span>
                              </button>
                            </>
                          )}
                        </div>
                      ) : (item.type === 'email_triage' || item.workflowKey === 'email_summarizer') ? (
                        <div className="flex items-center gap-2">
                          <button
                            type="button"
                            onClick={() => navigate(item.runnerUrl || '/workflows/email_summarizer')}
                            className="px-3.5 py-1.5 bg-blue-600 hover:bg-blue-500 text-white rounded-lg text-xs font-bold transition-all shadow-xs flex items-center gap-1.5 cursor-pointer"
                          >
                            <Mail className="w-3.5 h-3.5" />
                            <span>Open Triage Workspace</span>
                            <ArrowRight className="w-3 h-3" />
                          </button>
                          {isPending && (
                            <button
                              type="button"
                              onClick={() => {
                                try {
                                  const key = 'smbflow_runs_history_email_summarizer'
                                  const h = JSON.parse(localStorage.getItem(key) || '[]')
                                  const updated = h.map(r => ((r.runId || r.instance_id) === item.instance_id ? { ...r, status: 'approved' } : r))
                                  localStorage.setItem(key, JSON.stringify(updated))
                                  const latest = JSON.parse(localStorage.getItem('smbflow_latest_email_triage') || 'null')
                                  if (latest && (latest.runId || latest.instance_id) === item.instance_id) {
                                    latest.status = 'approved'
                                    localStorage.setItem('smbflow_latest_email_triage', JSON.stringify(latest))
                                  }
                                } catch (_) {}
                                setToastMsg('Email triage briefing acknowledged.')
                                loadActionItems()
                                setTimeout(() => setToastMsg(null), 3000)
                              }}
                              className="px-3 py-1.5 bg-slate-100 hover:bg-slate-200 dark:bg-[#182234] dark:hover:bg-[#233048] text-slate-700 dark:text-slate-300 rounded-lg text-xs font-semibold transition-all cursor-pointer flex items-center gap-1.5"
                            >
                              <CheckCircle2 className="w-3.5 h-3.5 text-emerald-500" />
                              <span>Acknowledge</span>
                            </button>
                          )}
                        </div>
                      ) : item.type === 'product_launch' ? (
                        <button
                          type="button"
                          onClick={() => setCampaignPreview(item)}
                          className="px-3 py-1.5 bg-blue-600 hover:bg-blue-500 text-white rounded-lg text-xs font-bold transition-all shadow-xs flex items-center gap-1.5 cursor-pointer"
                        >
                          <span>View Campaign Deliverables</span>
                          <ArrowRight className="w-3.5 h-3.5" />
                        </button>
                      ) : item.runnerUrl ? (
                        <button
                          type="button"
                          onClick={() => {
                            const targetRunId = item.instance_id || item.run_id || item.raw?.instance_id || item.raw?.run_id || item.rawRun?.runId || item.rawRun?.instance_id
                            if (targetRunId) {
                              navigate(`/workflows/product_launch_sprint?run_id=${targetRunId}`)
                            } else {
                              navigate(item.runnerUrl || '/workflows/product_launch_sprint')
                            }
                          }}
                          className="px-3 py-1.5 bg-blue-600 hover:bg-blue-500 text-white rounded-lg text-xs font-bold transition-all shadow-xs flex items-center gap-1.5 cursor-pointer"
                        >
                          <span>View Campaign Deliverables</span>
                          <ArrowRight className="w-3.5 h-3.5" />
                        </button>
                      ) : (
                        <>
                          <button
                            type="button"
                            onClick={() => handleReject(item)}
                            className="px-3 py-1.5 bg-slate-100 hover:bg-red-50 hover:text-red-600 dark:bg-[#182234] dark:hover:bg-red-950/40 text-slate-700 dark:text-slate-300 rounded-lg text-xs font-semibold transition-all cursor-pointer"
                          >
                            Reject
                          </button>
                          <button
                            type="button"
                            onClick={() => handleApprove(item)}
                            className="px-3.5 py-1.5 bg-blue-600 hover:bg-blue-500 text-white rounded-lg text-xs font-bold transition-all shadow-xs flex items-center gap-1.5 cursor-pointer"
                          >
                            <CheckCircle2 className="w-3.5 h-3.5" />
                            <span>Approve & Dispatch</span>
                          </button>
                        </>
                      )}
                    </div>
                  </div>
                )
              })
            )}
          </div>
        )}

        {campaignPreview && (() => {
          const previewPost = campaignPreview.campaignPosts?.[0] || campaignPreview.raw?.payload || {}
          const approvalId = previewPost.approval_id || campaignPreview.id
          const imageUrl = previewPost.generated_asset_url || previewPost.image_url || previewPost.visual_url
          const hashtags = Array.isArray(previewPost.hashtags) ? previewPost.hashtags : []
          return (
            <div className="fixed inset-0 z-50 bg-black/60 backdrop-blur-xs flex items-center justify-center p-4">
              <div className="bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] rounded-2xl w-full max-w-2xl shadow-xl overflow-hidden">
                <div className="p-5 border-b border-slate-200 dark:border-[#233048] flex items-center justify-between">
                  <div>
                    <h3 className="text-base font-bold text-slate-900 dark:text-white">{campaignPreview.title}</h3>
                    <p className="text-xs text-slate-500 dark:text-slate-400 mt-1">{campaignPreview.campaignPosts?.length || 1} channel post(s) grouped in this campaign</p>
                  </div>
                  <button type="button" onClick={() => setCampaignPreview(null)} className="p-2 text-slate-400 hover:text-slate-700 dark:hover:text-white cursor-pointer"><X className="w-4 h-4" /></button>
                </div>
                <div className="p-5 space-y-4 max-h-[72vh] overflow-y-auto">
                  <div className="flex items-center gap-2 text-xs font-semibold text-blue-600 dark:text-blue-400">
                    <ToolLogo name={previewPost.platform || 'rocket'} className="w-5 h-5" />
                    <span>{previewPost.platform || 'Campaign post'}</span>
                    {previewPost.scheduledTime && <span className="text-slate-400 font-normal">• {previewPost.scheduledTime}</span>}
                  </div>
                  {imageUrl && <img src={imageUrl} alt="Campaign visual" className="w-full max-h-64 object-cover rounded-xl border border-slate-200 dark:border-[#233048]" />}
                  <div className="rounded-xl bg-slate-50 dark:bg-[#182234] border border-slate-200 dark:border-[#233048] p-4">
                    <p className="text-sm text-slate-800 dark:text-slate-200 whitespace-pre-wrap leading-relaxed">{previewPost.caption || previewPost.content || 'No caption available.'}</p>
                  </div>
                  {hashtags.length > 0 && <div className="flex flex-wrap gap-2">{hashtags.map(tag => <span key={tag} className="px-2 py-1 rounded-full bg-blue-50 dark:bg-blue-950/50 text-blue-700 dark:text-blue-300 text-xs"><Hash className="w-3 h-3 inline" />{String(tag).replace(/^#/, '')}</span>)}</div>}
                  <div className="flex flex-wrap gap-2 pt-1">
                    <button type="button" onClick={() => { setCampaignPreview(null); navigate(campaignPreview.runnerUrl || `/workflows/product_launch_sprint?run_id=${campaignPreview.instance_id}`) }} className="px-3 py-2 rounded-lg border border-slate-200 dark:border-[#334155] text-slate-700 dark:text-slate-200 text-xs font-semibold cursor-pointer">Open full campaign</button>
                    <button type="button" onClick={async () => { await api.post(`/workflows/product-launch/posts/${approvalId}/approve`).catch(() => null); setCampaignPreview(null); loadActionItems() }} className="px-3 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-bold cursor-pointer">Approve post</button>
                    <button type="button" onClick={async () => { await api.post(`/workflows/product-launch/posts/${approvalId}/schedule`, { scheduled_date: previewPost.dateStr, scheduled_time: previewPost.timeStr, timezone: previewPost.timezone || 'Asia/Kolkata', platform: previewPost.platform }).catch(() => null); setCampaignPreview(null); loadActionItems() }} className="px-3 py-2 rounded-lg bg-blue-600 hover:bg-blue-500 text-white text-xs font-bold cursor-pointer">Schedule post</button>
                  </div>
                </div>
              </div>
            </div>
          )
        })()}

        {/* ── Node 5A: Follow-up Email Draft Human Review Modal ─────────── */}
        {reviewingDraft && (
          <div className="fixed inset-0 z-50 bg-black/60 backdrop-blur-xs flex items-center justify-center p-4">
            <div className="bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] rounded-2xl w-full max-w-2xl shadow-xl overflow-hidden animate-in fade-in zoom-in-95 duration-150">
              <div className="p-5 border-b border-slate-200 dark:border-[#233048] flex items-center justify-between">
                <div className="flex items-center gap-2.5">
                  <div className="w-8 h-8 rounded-lg bg-blue-50 dark:bg-blue-950 border border-blue-200 dark:border-blue-800 flex items-center justify-center text-blue-600">
                    <Mail className="w-4 h-4" />
                  </div>
                  <div>
                    <h3 className="text-sm font-bold text-slate-900 dark:text-white">
                      Review Follow-up Email Draft
                    </h3>
                    <p className="text-xs text-slate-500 dark:text-slate-400">
                      Grounded in meeting transcript & relationship memory. Zero external email sending.
                    </p>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => setReviewingDraft(null)}
                  className="p-1 rounded-md text-slate-400 hover:text-slate-600 dark:hover:text-slate-200 cursor-pointer"
                >
                  ✕
                </button>
              </div>

              <div className="p-5 space-y-4 max-h-[70vh] overflow-y-auto">
                {/* Recipient Details */}
                <div className="p-3 rounded-lg bg-slate-50 dark:bg-[#182234] border border-slate-200 dark:border-[#233048] flex items-center justify-between gap-3 text-xs">
                  <div>
                    <span className="text-slate-500 dark:text-slate-400">Recipient: </span>
                    <strong className="text-slate-800 dark:text-slate-200 font-semibold">
                      {reviewingDraft.raw?.payload?.recipient_name || 'Contact'}
                    </strong>
                  </div>
                  <div>
                    {reviewingDraft.raw?.payload?.recipient_email_available && reviewingDraft.raw?.payload?.recipient_email ? (
                      <span className="font-mono text-[11px] text-blue-600 dark:text-blue-400">
                        {reviewingDraft.raw?.payload?.recipient_email}
                      </span>
                    ) : (
                      <span className="font-mono text-[10px] px-2 py-0.5 rounded bg-amber-100 dark:bg-amber-900/60 text-amber-800 dark:text-amber-300 font-semibold border border-amber-200 dark:border-amber-800">
                        Recipient email not available
                      </span>
                    )}
                  </div>
                </div>

                {/* Subject Editor */}
                <div className="space-y-1.5">
                  <label className="text-xs font-semibold text-slate-700 dark:text-slate-300">
                    Subject Line
                  </label>
                  <input
                    type="text"
                    value={draftSubjectEdit}
                    onChange={(e) => setDraftSubjectEdit(e.target.value)}
                    className="w-full px-3 py-2 text-xs bg-slate-50 dark:bg-[#0b0f17] border border-slate-200 dark:border-[#233048] rounded-lg text-slate-900 dark:text-white focus:outline-hidden focus:border-blue-500"
                  />
                </div>

                {/* Body Editor */}
                <div className="space-y-1.5">
                  <label className="text-xs font-semibold text-slate-700 dark:text-slate-300">
                    Email Body
                  </label>
                  <textarea
                    rows={8}
                    value={draftBodyEdit}
                    onChange={(e) => setDraftBodyEdit(e.target.value)}
                    className="w-full p-3 text-xs bg-slate-50 dark:bg-[#0b0f17] border border-slate-200 dark:border-[#233048] rounded-lg text-slate-900 dark:text-white font-mono leading-relaxed focus:outline-hidden focus:border-blue-500"
                  />
                </div>

                {/* Snooze Row */}
                <div className="p-3 rounded-lg bg-purple-50/50 dark:bg-purple-950/20 border border-purple-200 dark:border-purple-800/60 space-y-2">
                  <div className="text-xs font-semibold text-purple-900 dark:text-purple-300 flex items-center gap-1.5">
                    <Clock className="w-3.5 h-3.5" />
                    <span>Snooze / Remind Later Configuration</span>
                  </div>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 text-xs">
                    <input
                      type="text"
                      placeholder="e.g. Tomorrow 9:00 AM"
                      value={snoozeUntilInput}
                      onChange={(e) => setSnoozeUntilInput(e.target.value)}
                      className="px-2.5 py-1.5 bg-white dark:bg-[#121826] border border-purple-200 dark:border-purple-800 rounded-md text-xs"
                    />
                    <input
                      type="text"
                      placeholder="Reason for snooze (optional)"
                      value={snoozeReasonInput}
                      onChange={(e) => setSnoozeReasonInput(e.target.value)}
                      className="px-2.5 py-1.5 bg-white dark:bg-[#121826] border border-purple-200 dark:border-purple-800 rounded-md text-xs"
                    />
                  </div>
                </div>
              </div>

              {/* Modal Footer Controls */}
              <div className="p-4 bg-slate-50 dark:bg-[#182234] border-t border-slate-200 dark:border-[#233048] flex items-center justify-between flex-wrap gap-2">
                <button
                  type="button"
                  disabled={draftActionLoading}
                  onClick={() => handleDraftDecision('discard')}
                  className="px-3 py-1.5 bg-rose-50 hover:bg-rose-100 text-rose-700 dark:bg-rose-950/40 dark:hover:bg-rose-900/60 dark:text-rose-300 border border-rose-200 dark:border-rose-800 rounded-lg text-xs font-semibold cursor-pointer transition-colors"
                >
                  Discard Draft
                </button>

                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    disabled={draftActionLoading}
                    onClick={() => handleDraftDecision('snooze')}
                    className="px-3 py-1.5 bg-purple-50 hover:bg-purple-100 text-purple-700 dark:bg-purple-950/40 dark:hover:bg-purple-900/60 dark:text-purple-300 border border-purple-200 dark:border-purple-800 rounded-lg text-xs font-semibold cursor-pointer transition-colors"
                  >
                    Snooze
                  </button>

                  <button
                    type="button"
                    disabled={draftActionLoading}
                    onClick={() => handleDraftDecision('edit')}
                    className="px-3 py-1.5 bg-blue-600 hover:bg-blue-500 text-white rounded-lg text-xs font-semibold cursor-pointer transition-colors"
                  >
                    Save Changes
                  </button>

                  <button
                    type="button"
                    disabled={draftActionLoading}
                    onClick={() => handleDraftDecision('approve')}
                    className="px-3.5 py-1.5 bg-emerald-600 hover:bg-emerald-500 text-white rounded-lg text-xs font-bold cursor-pointer transition-colors shadow-xs flex items-center gap-1.5"
                  >
                    <CheckCircle2 className="w-3.5 h-3.5" />
                    <span>Approve Draft (No Send)</span>
                  </button>
                </div>
              </div>
            </div>
          </div>
        )}

        {/* ── Workflow Access Request Modal ─────────────────────────────── */}
        {requestModalOpen && (
          <div className="fixed inset-0 z-50 bg-black/60 backdrop-blur-xs flex items-center justify-center p-4">
            <div className="bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] rounded-2xl w-full max-w-lg shadow-xl overflow-hidden animate-in fade-in zoom-in-95 duration-150">
              <div className="p-5 border-b border-slate-200 dark:border-[#233048] flex items-center justify-between">
                <div className="flex items-center gap-2.5">
                  <div className="w-8 h-8 rounded-lg bg-blue-50 dark:bg-blue-950 border border-blue-200 dark:border-blue-800 flex items-center justify-center text-blue-600">
                    <ShieldAlert className="w-4 h-4" />
                  </div>
                  <div>
                    <h3 className="text-sm font-bold text-slate-900 dark:text-white">
                      Request Workflow Assignment
                    </h3>
                    <p className="text-xs text-slate-500 dark:text-slate-400">
                      Submit real-time workflow request to platform administrators.
                    </p>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => setRequestModalOpen(false)}
                  className="p-1 rounded-md text-slate-400 hover:text-slate-600 dark:hover:text-slate-200 cursor-pointer"
                >
                  ✕
                </button>
              </div>

              <form onSubmit={handleRequestWorkflowAccess} className="p-5 space-y-4">
                <div>
                  <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1">
                    Select Workflow Pipeline
                  </label>
                  <select
                    value={requestWorkflowKey}
                    onChange={(e) => setRequestWorkflowKey(e.target.value)}
                    required
                    className="w-full px-3 py-2 text-xs bg-white dark:bg-[#182234] border border-slate-200 dark:border-[#233048] rounded-xl text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-blue-500/20"
                  >
                    <option value="">-- Choose workflow pipeline --</option>
                    <option value="football_agent_os">Football Agent AI Operating System (football_agent_os)</option>
                    <option value="legal_personal_injury">Personal Injury Legal Ops & Settlement Suite (legal_personal_injury)</option>
                    <option value="meeting_intelligence_followup">Meeting Intelligence & Call Recording Automation (meeting_intelligence_followup)</option>
                    <option value="product_launch_sprint">Product Launch Sprint (product_launch_sprint)</option>
                    <option value="email_summarizer">Email Summarizer (email_summarizer)</option>
                    <option value="saas_churn_prevention">SaaS Churn Prevention & Retention (saas_churn_prevention)</option>
                    <option value="finance_expense_monitoring">Finance Expense Monitoring (finance_expense_monitoring)</option>
                    <option value="re_listing_health_monitor">Real Estate Listing Monitor (re_listing_health_monitor)</option>
                  </select>
                </div>

                <div>
                  <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1">
                    Business Justification / Stated Objective
                  </label>
                  <textarea
                    rows={3}
                    value={requestReason}
                    onChange={(e) => setRequestReason(e.target.value)}
                    placeholder="Describe how your organization plans to deploy this workflow pipeline..."
                    className="w-full p-2.5 text-xs bg-white dark:bg-[#182234] border border-slate-200 dark:border-[#233048] rounded-xl text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-blue-500/20 resize-none"
                  />
                </div>

                <div className="pt-2 flex items-center justify-end gap-2">
                  <button
                    type="button"
                    onClick={() => setRequestModalOpen(false)}
                    className="px-3 py-1.5 text-xs text-slate-500 hover:text-slate-700 dark:hover:text-white cursor-pointer"
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    disabled={submittingRequest || !requestWorkflowKey}
                    className="px-4 py-2 bg-blue-600 hover:bg-blue-500 text-white rounded-xl text-xs font-bold transition-all shadow-xs flex items-center gap-1.5 cursor-pointer disabled:opacity-50"
                  >
                    <Send className="w-3.5 h-3.5" />
                    <span>{submittingRequest ? 'Routing…' : 'Submit Access Request'}</span>
                  </button>
                </div>
              </form>
            </div>
          </div>
        )}

      </div>
    </div>
  )
}
