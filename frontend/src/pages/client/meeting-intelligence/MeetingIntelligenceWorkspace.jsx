// frontend/src/pages/client/meeting-intelligence/MeetingIntelligenceWorkspace.jsx
// Dedicated, business-friendly workspace for Meeting Intelligence.

import React, { useState, useEffect, useCallback, useRef } from 'react'
import {
  ArrowLeft, Plus, Radio, CheckCircle2, AlertTriangle, ShieldCheck,
  Edit3, GitBranch, Loader2, ExternalLink, X
} from 'lucide-react'
import AutomaticIngestionModal from '../AutomaticIngestionModal'
import CentralMemoryQueryCard from '../CentralMemoryQueryCard'
import DailyBriefingCard from '../DailyBriefingCard'
import BusinessContextCard from '../BusinessContextCard'
import MeetingHomeView from './MeetingHomeView'
import AddMeetingPanel from './AddMeetingPanel'
import MeetingDetailView from './MeetingDetailView'

const INITIAL_FORM_DATA = {
  input_mode: 'paste_transcript',
  transcript: '',
  recording: null,
  meet_url: '',
  conversation_title: '',
  contact_name: '',
  conversation_type: 'Online Meeting',
  language: 'Auto Detect',
  conversation_date: '',
}

function buildSteps(statuses = ['active', 'pending', 'pending', 'pending', 'pending'], details = []) {
  const labels = [
    'Saving meeting details',
    'Transcribing & summarizing discussion',
    'Updating relationship history',
    'Identifying commitments & next steps',
    'Drafting follow-up email',
  ]
  return labels.map((label, idx) => ({
    id: `step_${idx + 1}`,
    label,
    status: statuses[idx] || 'pending',
    detail: details[idx] || '',
  }))
}

export default function MeetingIntelligenceWorkspace({
  api,
  user,
  isAdmin = false,
  navigate,
  searchParams,
  workflow,
  targetKey,
  deepRunId,
  autoRunParam = false,
  connections = [],
  handleConnectGoogleOAuth,
  connectionSuccessToast = null,
  connectionErrorToast = null,
  isQaTest = false,
  qaPassed = false,
  markingQa = false,
  qaToast = null,
  setQaToast,
  handleMarkAsTested,
  handleSendForEdit,
}) {
  // Primary workspace tab: 'meetings' | 'memory' | 'briefing' | 'context'
  const [workspaceTab, setWorkspaceTab] = useState('meetings')
  // Sub-view within 'meetings' tab: 'home' | 'add' | 'detail'
  const [meetingsView, setMeetingsView] = useState('home')

  const [runsHistory, setRunsHistory] = useState([])
  const [loadingRuns, setLoadingRuns] = useState(true)
  const [activeMeeting, setActiveMeeting] = useState(null)
  const [formData, setFormData] = useState(() => ({
    ...INITIAL_FORM_DATA,
    conversation_date: new Date().toISOString().split('T')[0],
  }))

  const [synthesizing, setSynthesizing] = useState(false)
  const [progressSteps, setProgressSteps] = useState(() => buildSteps())
  const [draftActionLoading, setDraftActionLoading] = useState(false)
  const [draftToast, setDraftToast] = useState(null)
  const [showCaptureHub, setShowCaptureHub] = useState(false)
  const [googleStatus, setGoogleStatus] = useState({ connected: false, email: '' })

  const hasAutoRunRef = useRef(false)
  const historyStorageKey = `smbflow_runs_history_${workflow?.key || 'meeting_intelligence_followup'}`

  const persistRunsToCache = useCallback(
    (runs) => {
      try {
        localStorage.setItem(historyStorageKey, JSON.stringify(runs.slice(0, 20)))
      } catch (_) {}
    },
    [historyStorageKey]
  )

  // Check Google / Gmail status across connections & dedicated endpoint
  useEffect(() => {
    let mounted = true
    const gConn = connections.find(
      (c) =>
        ['gmail', 'google_workspace', 'google_meet'].includes((c.tool_name || '').toLowerCase()) &&
        (c.status === 'connected' || c.status === 'active')
    )
    if (gConn) {
      setGoogleStatus({
        connected: true,
        email: gConn.config?.connected_email || gConn.display_name || 'Google Workspace',
      })
    } else {
      api
        .get('/workflows/meeting-intelligence/google/status')
        .then((res) => {
          if (mounted && res?.connected) {
            setGoogleStatus({
              connected: true,
              email: res.display_name || 'Google Workspace',
            })
          }
        })
        .catch(() => {})
    }
    return () => {
      mounted = false
    }
  }, [connections, api])

  // Sync a single meeting run with backend PostgreSQL state
  const syncMeetingRun = useCallback(
    async (runId, fallbackRun = null) => {
      if (!runId) return fallbackRun
      try {
        const res = await api.get(`/workflows/meeting-intelligence/runs/${runId}`)
        if (res && res.instance_id) {
          let draft = res.followup_draft
          if (!draft && res.actions && res.status === 'processed') {
            try {
              const draftRes = await api.post('/workflows/meeting-intelligence/followup-draft', {
                instance_id: runId,
              })
              if (draftRes?.draft) draft = draftRes.draft
            } catch (_) {}
          }

          const isNode2Done = res.status === 'processed' || !!res.extraction
          const isNode3Done = isNode2Done && !!res.central_memory
          const isNode4Done = isNode3Done && !!res.actions
          const isNode5ADone = !!draft
          const ourCount = res.actions?.our_commitments?.length || fallbackRun?.actions?.our_commitments?.length || 0
          const waitCount = res.actions?.contact_commitments?.length || fallbackRun?.actions?.contact_commitments?.length || 0

          const syncedResult = {
            ...(fallbackRun || {}),
            runId: res.instance_id,
            instance_id: res.instance_id,
            timestamp: res.started_at || fallbackRun?.timestamp || new Date().toISOString(),
            status: res.status,
            isMeetingIntelligence: true,
            workflowTitle: workflow?.displayTitle || workflow?.title || 'Meeting Intelligence',
            objective: res.conversation_data?.conversation_title || fallbackRun?.objective || 'Meeting',
            contact_name: res.conversation_data?.contact_name || res.central_memory?.contact_name || fallbackRun?.contact_name,
            conversationData: res.conversation_data || fallbackRun?.conversationData,
            transcriptText: res.transcript_text || fallbackRun?.transcriptText,
            detectedLanguage: res.detected_language || fallbackRun?.detectedLanguage || 'English',
            transcriptionStatus: res.transcription_status || 'completed',
            extraction: res.extraction || fallbackRun?.extraction,
            centralMemory: res.central_memory || fallbackRun?.centralMemory,
            actions: res.actions || fallbackRun?.actions,
            followupDraft: draft || null,
            meetingPrep: res.meeting_prep || fallbackRun?.meetingPrep || null,
            contactResearch: res.contact_research || fallbackRun?.contactResearch || null,
            sourceProvenance:
              res.source_provenance ||
              res.conversation_data?.source_provenance ||
              fallbackRun?.sourceProvenance,
            modelUsed: res.model_used || fallbackRun?.modelUsed,
            nodeExecution: [
              { id: 'n1', title: 'Meeting captured', status: 'Completed', executed: true, note: 'Audio or notes saved' },
              { id: 'n2', title: 'Summary & takeaways', status: isNode2Done ? 'Completed' : 'Pending', executed: isNode2Done, note: isNode2Done ? 'Transcript & summary extracted' : 'Pending' },
              { id: 'n3', title: 'Relationship history', status: isNode3Done ? 'Completed' : 'Pending', executed: isNode3Done, note: isNode3Done ? `Updated memory for ${res.central_memory?.contact_name || 'contact'}` : 'Pending' },
              { id: 'n4', title: 'Commitments & next steps', status: isNode4Done ? 'Completed' : 'Pending', executed: isNode4Done, note: isNode4Done ? `${ourCount} your commitments, ${waitCount} waiting on participant` : 'Pending' },
              { id: 'n5', title: 'Follow-up email', status: isNode5ADone ? 'Ready' : 'Pending', executed: isNode5ADone, note: isNode5ADone ? `Draft status: ${draft.status || 'awaiting_review'}` : 'Pending' },
            ],
            outputs: res.conversation_data || fallbackRun?.outputs,
          }

          setRunsHistory((prev) => {
            const updated = [syncedResult, ...prev.filter((h) => (h.runId || h.instance_id) !== runId)].slice(0, 20)
            persistRunsToCache(updated)
            return updated
          })

          return syncedResult
        }
      } catch (err) {
        console.warn('Failed to sync meeting run:', err)
      }
      return fallbackRun
    },
    [api, workflow, persistRunsToCache]
  )

  const loadRuns = useCallback(async () => {
    setLoadingRuns(true)
    try {
      let localCleaned = []
      try {
        const saved = JSON.parse(localStorage.getItem(historyStorageKey) || '[]')
        localCleaned = saved.filter(
          (h) =>
            h.status !== 'failed' &&
            !h.errorMessage?.includes('Invalid audio') &&
            !h.objective?.includes('Executive Client Architecture')
        )
        localStorage.setItem(historyStorageKey, JSON.stringify(localCleaned))
      } catch (_) {}

      const remoteRuns = await api.get('/workflows/meeting-intelligence/runs').catch(() => null)
      if (Array.isArray(remoteRuns)) {
        const map = new Map()
        remoteRuns.forEach((r) => {
          const id = r.runId || r.instance_id
          if (id) map.set(id, r)
        })
        localCleaned.forEach((r) => {
          const id = r.runId || r.instance_id
          if (id && !map.has(id)) map.set(id, r)
        })
        const merged = Array.from(map.values()).slice(0, 20)
        setRunsHistory(merged)
        persistRunsToCache(merged)
      } else {
        setRunsHistory(localCleaned)
      }
    } finally {
      setLoadingRuns(false)
    }
  }, [api, historyStorageKey, persistRunsToCache])

  useEffect(() => {
    loadRuns()
  }, [loadRuns])

  // Deep link support (?run_id=... or ?instance_id=...)
  useEffect(() => {
    if (!deepRunId) return
    let mounted = true
    ;(async () => {
      setWorkspaceTab('meetings')
      setMeetingsView('detail')
      const synced = await syncMeetingRun(deepRunId)
      if (mounted && synced) {
        setActiveMeeting(synced)
      }
    })()
    return () => {
      mounted = false
    }
  }, [deepRunId, syncMeetingRun])

  const handleSelectMeeting = useCallback(
    async (run) => {
      if (!run) return
      const id = typeof run === 'string' ? run : run.runId || run.instance_id
      setWorkspaceTab('meetings')
      setMeetingsView('detail')
      if (typeof run === 'object') {
        setActiveMeeting(run)
        if (run.outputs || run.conversationData) {
          setFormData((prev) => ({ ...prev, ...(run.outputs || run.conversationData) }))
        }
      }
      const synced = await syncMeetingRun(id, typeof run === 'object' ? run : null)
      if (synced) {
        setActiveMeeting(synced)
        if (synced.outputs || synced.conversationData) {
          setFormData((prev) => ({ ...prev, ...(synced.outputs || synced.conversationData) }))
        }
      }
    },
    [syncMeetingRun]
  )

  const handleOpenAddMeeting = useCallback((mode = 'paste_transcript') => {
    setFormData({
      ...INITIAL_FORM_DATA,
      input_mode: mode || 'paste_transcript',
      conversation_date: new Date().toISOString().split('T')[0],
    })
    setWorkspaceTab('meetings')
    setMeetingsView('add')
  }, [])

  const handleFormChange = useCallback((field, value) => {
    setFormData((prev) => ({ ...prev, [field]: value }))
  }, [])

  // Execute sequential pipeline (Capture -> Process -> Memory -> Actions -> Follow-up Draft)
  const executePipeline = useCallback(
    async (overrideFormData = null) => {
      const currentData = overrideFormData || formData
      const activeMode =
        currentData.input_mode ||
        (currentData.recording?.stored_path ? 'audio_upload' : currentData.meet_url ? 'google_meet' : 'paste_transcript')

      const effectiveTitle =
        currentData.conversation_title?.trim() ||
        (activeMode === 'google_meet'
          ? `Google Meet (${(currentData.meet_url || '').replace(/https?:\/\/meet\.google\.com\/?/, '')})`
          : activeMode === 'audio_upload'
          ? currentData.recording?.filename || 'Uploaded Recording'
          : 'Meeting Notes')
      const effectiveContact = currentData.contact_name?.trim() || 'Meeting Attendees'
      const effectiveType = currentData.conversation_type?.trim() || 'Online Meeting'
      const effectiveRecording = activeMode === 'audio_upload' ? currentData.recording : null
      const effectiveDate = currentData.conversation_date || new Date().toISOString().split('T')[0]

      setSynthesizing(true)
      setWorkspaceTab('meetings')
      setMeetingsView('add')
      setProgressSteps(buildSteps(['active', 'pending', 'pending', 'pending', 'pending'], ['Validating and saving meeting input...']))

      let captureRes = null
      try {
        captureRes = await api.post('/workflows/meeting-intelligence/capture', {
          conversation_title: effectiveTitle,
          contact_name: effectiveContact,
          conversation_type: effectiveType,
          input_mode: activeMode,
          recording: effectiveRecording,
          transcript: activeMode === 'paste_transcript' ? currentData.transcript : null,
          meet_url: activeMode === 'google_meet' ? currentData.meet_url : null,
          language: currentData.language || 'Auto Detect',
          conversation_date: effectiveDate,
        })
      } catch (err) {
        setSynthesizing(false)
        setActiveMeeting({
          runId: `failed_${Date.now()}`,
          timestamp: new Date().toISOString(),
          status: 'failed',
          isMeetingIntelligence: true,
          objective: effectiveTitle,
          conversationData: { ...currentData, conversation_title: effectiveTitle, contact_name: effectiveContact },
          errorMessage: err?.message || 'Could not save meeting details.',
        })
        setMeetingsView('detail')
        return
      }

      const runId = captureRes?.instance_id

      // Step 2: Process Conversation
      setProgressSteps(
        buildSteps(
          ['completed', 'active', 'pending', 'pending', 'pending'],
          ['Saved', 'Extracting summary, participants, and key decisions...']
        )
      )

      let processRes = null
      try {
        processRes = await api.post('/workflows/meeting-intelligence/process-conversation', {
          instance_id: runId,
        })
      } catch (procErr) {
        setSynthesizing(false)
        setActiveMeeting({
          runId,
          instance_id: runId,
          timestamp: new Date().toISOString(),
          status: 'failed',
          isMeetingIntelligence: true,
          objective: effectiveTitle,
          conversationData: {
            ...currentData,
            conversation_title: effectiveTitle,
            contact_name: effectiveContact,
            conversation_type: effectiveType,
            conversation_date: effectiveDate,
          },
          errorMessage: procErr?.message || 'Could not transcribe or summarize this meeting.',
        })
        setMeetingsView('detail')
        return
      }

      const detectedLang = processRes?.detected_language || 'Auto Detect'

      // Step 3: Relationship History
      setProgressSteps(
        buildSteps(
          ['completed', 'completed', 'active', 'pending', 'pending'],
          ['Saved', `Summary ready (${detectedLang})`, `Updating relationship profile for ${effectiveContact}...`]
        )
      )

      let memoryRes = null
      try {
        memoryRes = await api.post('/workflows/meeting-intelligence/central-memory', {
          instance_id: runId,
        })
      } catch (memErr) {
        setSynthesizing(false)
        setActiveMeeting({
          runId,
          instance_id: runId,
          timestamp: new Date().toISOString(),
          status: 'failed',
          isMeetingIntelligence: true,
          objective: effectiveTitle,
          conversationData: { ...currentData, conversation_title: effectiveTitle, contact_name: effectiveContact },
          transcriptText: processRes?.transcript_text,
          detectedLanguage: detectedLang,
          extraction: processRes?.extraction,
          errorMessage: memErr?.message || 'Could not update relationship history.',
        })
        setMeetingsView('detail')
        return
      }

      const contactName = memoryRes?.memory?.contact?.name || memoryRes?.memory?.contact_name || effectiveContact
      const totalConvs = memoryRes?.memory?.contact?.total_conversations || memoryRes?.memory?.total_conversations || 1

      // Step 4: Action Generator
      setProgressSteps(
        buildSteps(
          ['completed', 'completed', 'completed', 'active', 'pending'],
          ['Saved', `Summary ready (${detectedLang})`, `${contactName} (${totalConvs} conversations)`, 'Identifying commitments and next steps...']
        )
      )

      let actionRes = null
      try {
        actionRes = await api.post('/workflows/meeting-intelligence/action-generator', {
          instance_id: runId,
        })
      } catch (actErr) {
        setSynthesizing(false)
        setActiveMeeting({
          runId,
          instance_id: runId,
          timestamp: new Date().toISOString(),
          status: 'failed',
          isMeetingIntelligence: true,
          objective: effectiveTitle,
          conversationData: { ...currentData, conversation_title: effectiveTitle, contact_name: effectiveContact },
          transcriptText: processRes?.transcript_text,
          detectedLanguage: detectedLang,
          extraction: processRes?.extraction,
          centralMemory: memoryRes?.memory,
          errorMessage: actErr?.message || 'Could not extract action items.',
        })
        setMeetingsView('detail')
        return
      }

      // Step 5: Follow-up Draft
      setProgressSteps(
        buildSteps(
          ['completed', 'completed', 'completed', 'completed', 'active'],
          ['Saved', `Summary ready (${detectedLang})`, `${contactName}`, 'Commitments ready', 'Drafting follow-up email for your review...']
        )
      )

      let draftRes = null
      try {
        draftRes = await api.post('/workflows/meeting-intelligence/followup-draft', {
          instance_id: runId,
        })
      } catch (draftErr) {
        console.warn('Follow-up draft error:', draftErr)
      }

      const followupDraftItem = draftRes?.draft || null
      const numOurCmts = actionRes?.our_commitments?.length || 0
      const numContactCmts = actionRes?.contact_commitments?.length || 0

      const completedMeeting = {
        runId,
        instance_id: runId,
        timestamp: new Date().toISOString(),
        status: 'processed',
        isMeetingIntelligence: true,
        workflowTitle: workflow?.displayTitle || workflow?.title || 'Meeting Intelligence',
        objective: effectiveTitle,
        contact_name: contactName,
        conversationData: {
          conversation_title: effectiveTitle,
          contact_name: effectiveContact,
          conversation_type: effectiveType,
          input_mode: activeMode,
          recording: effectiveRecording,
          transcript: currentData.transcript,
          meet_url: currentData.meet_url,
          language: currentData.language,
          conversation_date: effectiveDate,
          source_provenance: captureRes?.source_provenance,
        },
        sourceProvenance: captureRes?.source_provenance,
        transcriptText: processRes?.transcript_text,
        detectedLanguage: detectedLang,
        transcriptionStatus: processRes?.transcription_status || 'completed',
        extraction: processRes?.extraction,
        centralMemory: memoryRes?.memory,
        actions: actionRes,
        followupDraft: followupDraftItem,
        modelUsed: processRes?.model_used,
        nodeExecution: [
          { id: 'n1', title: 'Meeting captured', status: 'Completed', executed: true, note: 'Audio or notes saved' },
          { id: 'n2', title: 'Summary & takeaways', status: 'Completed', executed: true, note: `Transcribed (${detectedLang}) and summarized` },
          { id: 'n3', title: 'Relationship history', status: 'Completed', executed: true, note: `${contactName} (${totalConvs} conversations)` },
          { id: 'n4', title: 'Commitments & next steps', status: 'Completed', executed: true, note: `${numOurCmts} your commitments, ${numContactCmts} waiting on participant` },
          { id: 'n5', title: 'Follow-up email', status: followupDraftItem ? 'Ready' : 'Pending', executed: !!followupDraftItem, note: followupDraftItem ? 'Draft ready for review' : 'Pending' },
        ],
        outputs: currentData,
      }

      setRunsHistory((prev) => {
        const updated = [completedMeeting, ...prev.filter((h) => (h.runId || h.instance_id) !== runId)].slice(0, 20)
        persistRunsToCache(updated)
        return updated
      })

      setActiveMeeting(completedMeeting)
      setSynthesizing(false)
      setMeetingsView('detail')
    },
    [api, formData, workflow, persistRunsToCache]
  )

  // Support ?auto_run=true deep link
  useEffect(() => {
    if (autoRunParam && !hasAutoRunRef.current && !synthesizing) {
      hasAutoRunRef.current = true
      const seed = {
        ...INITIAL_FORM_DATA,
        input_mode: 'paste_transcript',
        transcript: `[00:00] Sarah (Client Lead): Thanks for joining today to finalize the enterprise rollout plan.\n[00:20] Marcus (Engineering): I commit to completing the API specifications by Tuesday.\n[00:45] Sarah: Perfect. Let us schedule a follow-up demonstration next Thursday at 2:00 PM.`,
        conversation_title: 'Enterprise Rollout & Strategy Review',
        contact_name: 'Sarah Jenkins, Marcus Chen',
        conversation_date: new Date().toISOString().split('T')[0],
      }
      setFormData(seed)
      executePipeline(seed)
    }
  }, [autoRunParam, synthesizing, executePipeline])

  // Follow-up Draft Human-in-the-Loop Action Handler
  const handleDraftAction = useCallback(
    async (action, extraPayload = {}) => {
      const currentDraft = activeMeeting?.followupDraft
      if (!currentDraft?.id) return
      setDraftActionLoading(true)
      try {
        const payload = { action, ...extraPayload }
        const res = await api.post(
          `/workflows/meeting-intelligence/followup-draft/${currentDraft.id}/action`,
          payload
        )
        if (res?.draft) {
          const updatedMeeting = { ...activeMeeting, followupDraft: res.draft }
          setActiveMeeting(updatedMeeting)
          setRunsHistory((prev) => {
            const updated = prev.map((r) =>
              (r.runId || r.instance_id) === activeMeeting.runId ? updatedMeeting : r
            )
            persistRunsToCache(updated)
            return updated
          })
          setDraftToast(res.message || 'Follow-up draft updated.')
          setTimeout(() => setDraftToast(null), 5000)
        }
      } catch (err) {
        setDraftToast(err?.response?.data?.detail || err?.message || 'Action failed.')
        setTimeout(() => setDraftToast(null), 5000)
      } finally {
        setDraftActionLoading(false)
      }
    },
    [api, activeMeeting, persistRunsToCache]
  )

  return (
    <div className="w-full min-h-full bg-[#fafafa] dark:bg-[#0b0f17] text-slate-900 dark:text-slate-100 pb-16 font-sans">
      {/* QA Banner (if Admin QA mode) */}
      {isQaTest && (
        <div className="max-w-6xl mx-auto px-4 sm:px-6 pt-4">
          <div className="p-3.5 bg-white dark:bg-[#121826] border border-blue-200 dark:border-blue-800 rounded-xl flex flex-col md:flex-row md:items-center justify-between gap-3 shadow-2xs">
            <div className="flex items-center gap-3">
              <ShieldCheck className="w-5 h-5 text-blue-600 shrink-0" />
              <div>
                <div className="text-xs font-semibold text-slate-900 dark:text-white flex items-center gap-2">
                  <span>QA Testing Session</span>
                  {qaPassed && (
                    <span className="px-2 py-0.5 rounded text-[11px] font-medium bg-emerald-50 dark:bg-emerald-950/50 text-emerald-700 dark:text-emerald-300 border border-emerald-200 dark:border-emerald-800">
                      Passed
                    </span>
                  )}
                </div>
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  Verify Meeting Intelligence flows and record your QA review.
                </p>
              </div>
            </div>
            <div className="flex items-center gap-2 flex-wrap">
              <button
                type="button"
                onClick={() => navigate('/admin/workflows/qa-center')}
                className="px-3 py-1.5 rounded-lg border border-slate-200 dark:border-[#233048] text-xs font-medium text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-[#182234] cursor-pointer"
              >
                Back to QA Center
              </button>
              <button
                type="button"
                disabled={markingQa}
                onClick={handleSendForEdit}
                className="px-3 py-1.5 rounded-lg border border-rose-200 dark:border-rose-800 bg-rose-50 dark:bg-rose-950/30 text-rose-700 dark:text-rose-300 text-xs font-medium inline-flex items-center gap-1.5 cursor-pointer"
              >
                <AlertTriangle className="w-3.5 h-3.5" />
                <span>Send for Edit</span>
              </button>
              <button
                type="button"
                disabled={markingQa || qaPassed}
                onClick={handleMarkAsTested}
                className="px-3.5 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-700 disabled:opacity-60 text-white text-xs font-medium inline-flex items-center gap-1.5 cursor-pointer"
              >
                {markingQa ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <CheckCircle2 className="w-3.5 h-3.5" />}
                <span>{qaPassed ? 'QA Passed' : 'Mark as Tested'}</span>
              </button>
            </div>
          </div>
        </div>
      )}

      {qaToast && (
        <div className="max-w-6xl mx-auto px-4 sm:px-6 pt-3">
          <div className="p-3 bg-emerald-50 dark:bg-emerald-950/40 border border-emerald-200 dark:border-emerald-800 text-xs text-emerald-800 dark:text-emerald-200 rounded-lg flex items-center justify-between">
            <span>{qaToast}</span>
            <button type="button" onClick={() => setQaToast && setQaToast(null)} className="cursor-pointer">
              <X className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>
      )}

      {/* Clean Page Header */}
      <header className="bg-white dark:bg-[#121826] border-b border-slate-200 dark:border-[#233048]">
        <div className="max-w-6xl mx-auto px-4 sm:px-6 py-4 space-y-4">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div className="flex items-start gap-3">
              <button
                type="button"
                onClick={() => navigate('/workflows')}
                className="mt-0.5 p-1.5 rounded-lg border border-slate-200 dark:border-[#233048] text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-[#182234] transition-colors cursor-pointer"
                title="Back to Workflows"
              >
                <ArrowLeft className="w-4 h-4" />
              </button>
              <div>
                <h1 className="text-lg sm:text-xl font-semibold text-slate-900 dark:text-white tracking-tight">
                  Meeting Intelligence
                </h1>
                <p className="text-xs sm:text-sm text-slate-500 dark:text-slate-400 mt-0.5">
                  Turn meetings into summaries, clear commitments, relationship history, and ready-to-review follow-ups.
                </p>
              </div>
            </div>

            <div className="flex items-center gap-2 flex-wrap">
              {isAdmin && (
                <>
                  <button
                    type="button"
                    onClick={() => navigate(`/workflows/builder?workflow=${targetKey}`)}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-200 dark:border-[#233048] bg-white dark:bg-[#121826] hover:bg-slate-50 dark:hover:bg-[#182234] text-xs font-medium text-slate-700 dark:text-slate-200 cursor-pointer"
                  >
                    <Edit3 className="w-3.5 h-3.5 text-slate-500" />
                    <span>Edit in Builder</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => navigate('/admin/workflows/assignments')}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-200 dark:border-[#233048] bg-white dark:bg-[#121826] hover:bg-slate-50 dark:hover:bg-[#182234] text-xs font-medium text-slate-700 dark:text-slate-200 cursor-pointer"
                  >
                    <GitBranch className="w-3.5 h-3.5 text-slate-500" />
                    <span>Assignments</span>
                  </button>
                </>
              )}

              <button
                type="button"
                onClick={() => setShowCaptureHub(true)}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-200 dark:border-[#233048] bg-white dark:bg-[#121826] hover:bg-slate-50 dark:hover:bg-[#182234] text-xs font-medium text-slate-700 dark:text-slate-200 transition-colors cursor-pointer"
              >
                <Radio className="w-3.5 h-3.5 text-slate-500" />
                <span>Automated capture</span>
              </button>

              <button
                type="button"
                onClick={() => handleOpenAddMeeting('paste_transcript')}
                className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-medium transition-colors cursor-pointer"
              >
                <Plus className="w-3.5 h-3.5" />
                <span>Add meeting</span>
              </button>
            </div>
          </div>

          {/* Primary Navigation Tabs */}
          <nav className="flex items-center gap-1 -mb-4 overflow-x-auto" aria-label="Meeting Intelligence sections">
            {[
              { id: 'meetings', label: 'Meetings' },
              { id: 'memory', label: 'Ask history' },
              { id: 'briefing', label: 'Daily briefing' },
              { id: 'context', label: 'Company context' },
            ].map((tab) => {
              const active = workspaceTab === tab.id
              return (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => {
                    setWorkspaceTab(tab.id)
                    if (tab.id === 'meetings' && meetingsView === 'add' && !synthesizing) {
                      setMeetingsView('home')
                    }
                  }}
                  className={`px-3.5 py-2.5 text-sm font-medium border-b-2 transition-colors cursor-pointer whitespace-nowrap ${
                    active
                      ? 'border-blue-600 text-slate-900 dark:text-white'
                      : 'border-transparent text-slate-500 dark:text-slate-400 hover:text-slate-800 dark:hover:text-slate-200'
                  }`}
                >
                  {tab.label}
                </button>
              )
            })}
          </nav>
        </div>
      </header>

      {/* OAuth Feedback Toasts */}
      {(connectionSuccessToast || connectionErrorToast) && (
        <div className="max-w-6xl mx-auto px-4 sm:px-6 pt-4">
          {connectionSuccessToast && (
            <div className="p-3 rounded-lg bg-emerald-50 dark:bg-emerald-950/40 border border-emerald-200 dark:border-emerald-800 text-xs text-emerald-800 dark:text-emerald-200 flex items-center gap-2">
              <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" />
              <span>{connectionSuccessToast}</span>
            </div>
          )}
          {connectionErrorToast && (
            <div className="p-3 rounded-lg bg-rose-50 dark:bg-rose-950/40 border border-rose-200 dark:border-rose-800 text-xs text-rose-800 dark:text-rose-200 flex items-center gap-2">
              <AlertTriangle className="w-4 h-4 text-rose-600 shrink-0" />
              <span>{connectionErrorToast}</span>
            </div>
          )}
        </div>
      )}

      {/* Main Content Area */}
      <main className="max-w-6xl mx-auto px-4 sm:px-6 pt-6">
        {workspaceTab === 'meetings' && (
          <>
            {meetingsView === 'home' && (
              <MeetingHomeView
                runs={runsHistory}
                loadingRuns={loadingRuns}
                onRefreshRuns={loadRuns}
                onSelectMeeting={handleSelectMeeting}
                onAddMeeting={handleOpenAddMeeting}
                googleConnected={googleStatus.connected}
                googleEmail={googleStatus.email}
                onConnectGoogle={handleConnectGoogleOAuth}
              />
            )}

            {meetingsView === 'add' && (
              <AddMeetingPanel
                formData={formData}
                onChange={handleFormChange}
                onReset={() =>
                  setFormData({
                    ...INITIAL_FORM_DATA,
                    input_mode: formData.input_mode || 'paste_transcript',
                    conversation_date: new Date().toISOString().split('T')[0],
                  })
                }
                onCancel={() => setMeetingsView(activeMeeting ? 'detail' : 'home')}
                onSubmit={() => executePipeline()}
                onOpenCaptureHub={() => setShowCaptureHub(true)}
                onMeetingCompleted={(instanceId) => {
                  loadRuns()
                  handleSelectMeeting(instanceId)
                }}
                synthesizing={synthesizing}
                progressSteps={progressSteps}
                api={api}
                hasExistingMeetings={runsHistory.length > 0 || Boolean(activeMeeting)}
              />
            )}

            {meetingsView === 'detail' && (
              <MeetingDetailView
                meeting={activeMeeting}
                runsHistory={runsHistory}
                onSelectMeeting={handleSelectMeeting}
                onBackToList={() => setMeetingsView('home')}
                onAddMeeting={() => handleOpenAddMeeting('paste_transcript')}
                onEditAndRerun={() => setMeetingsView('add')}
                onRetry={() => executePipeline()}
                onDraftAction={handleDraftAction}
                draftActionLoading={draftActionLoading}
                draftToast={draftToast}
                onOpenActionCenter={() => navigate('/escalations')}
                onConnectGoogle={handleConnectGoogleOAuth}
                onRefreshMeeting={(id) => handleSelectMeeting(id)}
                synthesizing={synthesizing}
                api={api}
              />
            )}
          </>
        )}

        {workspaceTab === 'memory' && (
          <div className="max-w-4xl mx-auto">
            <CentralMemoryQueryCard
              contactName={activeMeeting?.centralMemory?.contact_name || null}
              contactId={activeMeeting?.centralMemory?.contact_id || null}
            />
          </div>
        )}

        {workspaceTab === 'briefing' && (
          <div className="max-w-5xl mx-auto">
            <DailyBriefingCard />
          </div>
        )}

        {workspaceTab === 'context' && (
          <div className="max-w-4xl mx-auto">
            <BusinessContextCard />
          </div>
        )}
      </main>

      {/* Automated Capture & Webhooks Modal */}
      {showCaptureHub && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/50 backdrop-blur-xs">
          <div className="bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] rounded-xl p-6 shadow-xl max-w-4xl w-full max-h-[90vh] overflow-hidden flex flex-col">
            <div className="flex justify-end -mt-2 -mr-2 mb-1">
              <button
                type="button"
                onClick={() => setShowCaptureHub(false)}
                className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 dark:hover:text-slate-200 hover:bg-slate-100 dark:hover:bg-[#182234] cursor-pointer"
                title="Close"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <AutomaticIngestionModal
              onClose={() => setShowCaptureHub(false)}
              onLoadRun={(runId) => {
                setShowCaptureHub(false)
                handleSelectMeeting(runId)
              }}
              initialTab="google_meet"
            />
          </div>
        </div>
      )}
    </div>
  )
}
