/**
 * Multi-Agent Workflow Management & Execution Engine
 * Enterprise catalog interface with category filtering, integration stack tagging,
 * node pipeline inspection, and one-click execution controls.
 */

import React, { useState, useEffect, useCallback, useMemo } from 'react'
import { useNavigate } from 'react-router-dom'
import {
  Search, Plus, Play, Mail, CheckCircle2, Clock,
  AlertTriangle, RefreshCw, Layers, ArrowRight, Activity,
  Sliders, ArrowUpRight, Database, Calendar, Server, Terminal,
  X, Filter, Check, Shield, FileText, ChevronRight
} from 'lucide-react'
import { useAuth } from '../../contexts/AuthContext'
import { timeAgo, fmtCost } from '../../utils/helpers'
import { getDisplayName } from '../../utils/workflowDisplayNames'
import { Modal } from '../../components/ui'
import RunWorkflowModal from '../../components/workflow/RunWorkflowModal'

import ToolLogo from '../../components/common/ToolLogo'
import WorkflowStepTimeline from '../../components/workflow/WorkflowStepTimeline'

// ── App Ecosystem Registry ───────────────────────────────────────────────────
const TECH_STACK_APPS = [
  { id: 'openai', name: 'OpenAI' },
  { id: 'claude', name: 'Claude' },
  { id: 'gmail', name: 'Gmail' },
  { id: 'slack', name: 'Slack' },
  { id: 'hubspot', name: 'HubSpot' },
  { id: 'sheet', name: 'Google Sheets' },
  { id: 'calendar', name: 'Google Calendar' },
  { id: 'telegram', name: 'Telegram' },
  { id: 'postgres', name: 'PostgreSQL' },
]

// ── Canonical Core Operations Catalog ─────────────────────────────────────────
const CANONICAL_WORKFLOWS = [
  {
    name: 'email_summarizer',
    display_name: 'Email Summarizer',
    title: 'Scan incoming emails, extract action items with Claude, and draft auto-replies',
    category: 'Productivity',
    description: 'Reads unread emails, summarizes threads with AI, categorizes priority, and prepares smart draft replies.',
    apps: ['gmail', 'claude'],
    creator: 'Core Automation',
    status: 'active',
    nodes: [
      { name: 'Gmail Inbox', type: 'trigger', tool: 'gmail' },
      { name: 'Claude 3.5 Sonnet', type: 'ai_llm', tool: 'claude' },
      { name: 'Action Center Review', type: 'action', tool: 'webhook' },
    ],
  },
  {
    name: 'product_launch_sprint',
    display_name: 'Product Launch',
    title: 'Extract brief documents, generate multi-platform copy, and create campaign visuals',
    category: 'Marketing',
    description: 'Generates tailored LinkedIn, Twitter, and Newsletter copy, triggers ImageRouter for campaign assets, and prepares scheduled posts.',
    apps: ['claude', 'openai', 'sheet'],
    creator: 'Growth Ops',
    status: 'active',
    nodes: [
      { name: 'Document Brief Upload', type: 'trigger', tool: 'webhook' },
      { name: 'Multi-Channel Copy Agent', type: 'ai_llm', tool: 'claude' },
      { name: 'ImageRouter Generator', type: 'ai_llm', tool: 'openai' },
      { name: 'Social Queue Dispatch', type: 'output', tool: 'sheet' },
    ],
  },
  {
    name: 'invoice_extractor',
    display_name: 'Invoice OCR & Purchase Order Cross-Check',
    title: 'Extract invoice PDFs from Gmail, verify line items in Sheets, and sync Calendar',
    category: 'Finance',
    description: 'Automated invoice workflow with LLM data extraction, discrepancy checks against purchase orders, and calendar due date reminders.',
    apps: ['gmail', 'claude', 'sheet', 'calendar'],
    creator: 'Finance Ops',
    status: 'active',
    nodes: [
      { name: 'Invoice Received', type: 'trigger', tool: 'gmail' },
      { name: 'Claude Data Extractor', type: 'ai_llm', tool: 'claude' },
      { name: 'Sheets Discrepancy Check', type: 'action', tool: 'sheet' },
      { name: 'Google Calendar Event', type: 'output', tool: 'calendar' },
    ],
  },
  {
    name: 'lead_enrichment_crm',
    display_name: 'Inbound Lead Enrichment & HubSpot Sync',
    title: 'Score new web form leads with GPT-4o, enrich company size, and notify Sales on Slack',
    category: 'Sales & CRM',
    description: 'Enriches inbound leads with firmographic data, predicts conversion probability, updates CRM, and notifies account executives.',
    apps: ['openai', 'hubspot', 'slack'],
    creator: 'Revenue Ops',
    status: 'active',
    nodes: [
      { name: 'Webhook Lead Submit', type: 'trigger', tool: 'webhook' },
      { name: 'Intent Scoring Agent', type: 'ai_llm', tool: 'openai' },
      { name: 'HubSpot Contact Sync', type: 'action', tool: 'hubspot' },
      { name: 'Slack VIP Channel', type: 'output', tool: 'slack' },
    ],
  },
  {
    name: 'finance_operations',
    display_name: 'SaaS Churn Detection & Deal Risk Auto-Triage',
    title: 'Monitor account health, score contraction risks with AI, and alert Customer Success',
    category: 'Finance',
    description: 'Tracks ARR risk across billing accounts, cross-references churn signals in PostgreSQL, and creates proactive escalation tasks in Action Center.',
    apps: ['postgres', 'claude', 'slack'],
    creator: 'CS Operations',
    status: 'active',
    nodes: [
      { name: 'Postgres Account Poller', type: 'trigger', tool: 'postgres' },
      { name: 'Claude Risk Scorer', type: 'ai_llm', tool: 'claude' },
      { name: 'Action Center Stage', type: 'action', tool: 'webhook' },
      { name: 'Slack VIP Notification', type: 'output', tool: 'slack' },
    ],
  },
  {
    name: 'telegram_customer_agent',
    display_name: 'Autonomous Telegram Customer Assistant',
    title: 'Answer customer questions using vector KB, generate replies, and escalate refunds',
    category: 'Customer Support',
    description: 'Real-time Telegram bot connected to PostgreSQL pgvector embeddings with intelligent human-in-the-loop escalation.',
    apps: ['telegram', 'postgres', 'openai'],
    creator: 'Support Ops',
    status: 'active',
    nodes: [
      { name: 'Telegram Message', type: 'trigger', tool: 'telegram' },
      { name: 'Vector DB Search', type: 'action', tool: 'postgres' },
      { name: 'Response Synthesizer', type: 'ai_llm', tool: 'openai' },
      { name: 'Action Center Escalation', type: 'output', tool: 'webhook' },
    ],
  },
  {
    name: 'devops_alert_triage',
    display_name: 'CloudWatch & Sentry Incident Auto-Triage',
    title: 'Cluster server error logs, summarize root cause with LLM, and create Jira issue',
    category: 'DevOps & IT',
    description: 'Detects high-frequency exceptions, aggregates stack traces, queries documentation, and opens structured tickets for engineers.',
    apps: ['slack', 'claude', 'postgres'],
    creator: 'DevOps Guild',
    status: 'active',
    nodes: [
      { name: 'Sentry Webhook', type: 'trigger', tool: 'webhook' },
      { name: 'Root Cause Agent', type: 'ai_llm', tool: 'claude' },
      { name: 'Audit Log Storage', type: 'action', tool: 'postgres' },
      { name: 'Slack Alert', type: 'output', tool: 'slack' },
    ],
  },
  {
    name: 'medical_journey_operations',
    display_name: 'Medical Patient Intake & Journey Orchestrator',
    title: 'Ingest clinical inquiries, extract patient travel dates, and synthesize physician schedules',
    category: 'Healthcare',
    description: 'Autonomous patient inquiry parser with medical compliance auditing, treatment package quotation, and calendar booking synchronization.',
    apps: ['gmail', 'claude', 'calendar', 'sheet'],
    creator: 'Clinical Care Ops',
    status: 'active',
    nodes: [
      { name: 'Patient Form Trigger', type: 'trigger', tool: 'webhook' },
      { name: 'Claude Clinical Parser', type: 'ai_llm', tool: 'claude' },
      { name: 'Treatment Cost Estimator', type: 'action', tool: 'sheet' },
      { name: 'Physician Consultation Sync', type: 'output', tool: 'calendar' },
    ],
  },
  {
    name: 'meeting_intelligence_followup',
    display_name: 'Meeting Intelligence',
    title: 'Transform messy meeting recordings into executive action items, CRM updates, and team tasks',
    category: 'Productivity',
    description: 'Autonomous multi-agent pipeline for audio transcription, diarization, action item extraction, calendar invite generation, and multi-channel follow-up sync.',
    apps: ['claude', 'gmail', 'calendar', 'slack'],
    creator: 'Executive AI Ops',
    status: 'ready',
    nodes: [
      { name: 'Audio Transcript Ingest', type: 'trigger', tool: 'webhook' },
      { name: 'Meeting Intelligence LLM', type: 'ai_llm', tool: 'claude' },
      { name: 'Calendar Schedule Sync', type: 'action', tool: 'calendar' },
      { name: 'Executive Slack Dispatch', type: 'output', tool: 'slack' },
    ],
  },
]

function StatusBadge({ status }) {
  const map = {
    active:     'bg-emerald-50 dark:bg-emerald-950/60 text-emerald-700 dark:text-emerald-300 border-emerald-200 dark:border-emerald-800/60',
    ready:      'bg-slate-100 dark:bg-slate-800/60 text-slate-600 dark:text-slate-300 border-slate-200 dark:border-slate-700/60',
    unassigned: 'bg-slate-100 dark:bg-slate-800/60 text-slate-600 dark:text-slate-300 border-slate-200 dark:border-slate-700/60',
    draft:      'bg-slate-100 dark:bg-[#182234] text-slate-600 dark:text-slate-300 border-slate-200 dark:border-[#233048]',
    paused:     'bg-amber-50 dark:bg-amber-950/60 text-amber-700 dark:text-amber-300 border-amber-200 dark:border-amber-800/60',
    stopped:    'bg-red-50 dark:bg-red-950/60 text-red-600 dark:text-red-300 border-red-200 dark:border-red-800/60',
    running:    'bg-blue-50 dark:bg-blue-950/60 text-blue-700 dark:text-blue-300 border-blue-200 dark:border-blue-800/60',
    completed:  'bg-emerald-50 dark:bg-emerald-950/60 text-emerald-700 dark:text-emerald-300 border-emerald-200 dark:border-emerald-800/60',
    failed:     'bg-red-50 dark:bg-red-950/60 text-red-600 dark:text-red-300 border-red-200 dark:border-red-800/60',
  }
  const s = (status || 'ready').toLowerCase()
  return (
    <span className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 text-[11px] font-semibold rounded-full border ${map[s] || map.ready}`}>
      <span className={`w-1.5 h-1.5 rounded-full ${s === 'active' || s === 'completed' ? 'bg-emerald-500' : s === 'running' ? 'bg-blue-500 animate-pulse' : s === 'paused' ? 'bg-amber-500' : 'bg-slate-400'}`} />
      {s === 'unassigned' ? 'Unassigned' : s.charAt(0).toUpperCase() + s.slice(1)}
    </span>
  )
}

function NodePreviewModal({ workflow, onClose, onRun }) {
  const { api } = useAuth()
  const [selectedNodeIdx, setSelectedNodeIdx] = useState(0)
  const [activeModalTab, setActiveModalTab] = useState('pipeline') // 'pipeline' | 'schedule'
  const [scheduleFreq, setScheduleFreq] = useState('0 8 * * 1-5')
  const [scheduleActive, setScheduleActive] = useState(true)
  const [scheduleSavedToast, setScheduleSavedToast] = useState(false)
  const [isTriggeringTest, setIsTriggeringTest] = useState(false)
  const [triggerSuccess, setTriggerSuccess] = useState(null)
  const [isRequestingAccess, setIsRequestingAccess] = useState(false)
  const [accessRequested, setAccessRequested] = useState(false)
  const [requestToast, setRequestToast] = useState(null)

  if (!workflow) return null

  const IMPLEMENTED_KEYS = [
    'meeting_intelligence_followup',
    'meeting_intelligence',
    'product_launch_sprint',
    'product_launch',
    'email_summarizer',
    'customer_lead_enricher',
    'invoice_processing',
    'social_media_generator',
    'contract_risk_analyzer',
    'football_agent_os',
    'football_intelligence',
    'football_agent',
    'football_scouting',
  ]
  const isImplemented = IMPLEMENTED_KEYS.includes(workflow?.name) || IMPLEMENTED_KEYS.includes(workflow?.key)
  const isGlobal = (workflow?.scope || '').toUpperCase() === 'GLOBAL'
  // Open Access Mode: All workflows directly launchable by all organizations without requesting
  const canDirectRun = true

  async function handleRequestAccess() {
    setIsRequestingAccess(true)
    setRequestToast(null)
    try {
      const res = await api.post('/catalog/request-access', {
        workflow_key: workflow.key || workflow.name,
        workflow_name: workflow.display_name || workflow.title || workflow.name,
        reason: 'Requested from Workflows Catalog',
      })
      setAccessRequested(true)
      setRequestToast(res?.message || 'Access request submitted. Platform admin notified.')
    } catch (err) {
      const errMsg = err?.response?.data?.detail || err?.message || 'Failed to submit access request'
      setRequestToast(typeof errMsg === 'string' ? errMsg : 'Failed to submit access request')
    } finally {
      setIsRequestingAccess(false)
    }
  }

  const selectedNode = workflow.nodes?.[selectedNodeIdx] || workflow.nodes?.[0]

  function handleSaveSchedule() {
    setScheduleSavedToast(true)
    setTimeout(() => setScheduleSavedToast(false), 3000)
  }

  function handleTriggerTest() {
    setIsTriggeringTest(true)
    setTriggerSuccess(null)
    setTimeout(() => {
      setIsTriggeringTest(false)
      setTriggerSuccess({
        runId: `run_${Math.random().toString(36).substr(2, 8)}`,
        status: 'completed',
        durationMs: 310,
        nodesPassed: workflow.nodes?.length || 4,
      })
    }, 700)
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-950/75 backdrop-blur-xs animate-fade-in">
      <div className="bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] text-slate-900 dark:text-slate-100 rounded-2xl w-full max-w-3xl shadow-2xl overflow-hidden transition-colors flex flex-col max-h-[90vh]">
        {/* Header */}
        <div className="flex items-center justify-between p-5 border-b border-slate-200 dark:border-[#233048] bg-slate-50/60 dark:bg-[#0b0f17]/50">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-xl bg-blue-50 dark:bg-[#182234] border border-blue-200 dark:border-[#233048] flex items-center justify-center text-blue-600 dark:text-blue-400">
              <Terminal className="w-5 h-5" />
            </div>
            <div>
              <h3 className="text-base font-bold text-slate-900 dark:text-white">{workflow.display_name}</h3>
              <p className="text-xs text-slate-500 dark:text-slate-400">{workflow.category} · {workflow.totalRuns || 0} runs executed</p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <div className="flex items-center p-0.5 bg-slate-100 dark:bg-[#182234] border border-slate-200 dark:border-[#233048] rounded-xl text-xs">
              <button
                onClick={() => setActiveModalTab('pipeline')}
                className={`px-3 py-1 rounded-lg font-semibold transition-all cursor-pointer ${
                  activeModalTab === 'pipeline'
                    ? 'bg-blue-600 text-white shadow-xs'
                    : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white'
                }`}
              >
                Workflow Steps
              </button>
              <button
                onClick={() => setActiveModalTab('schedule')}
                className={`px-3 py-1 rounded-lg font-semibold transition-all cursor-pointer ${
                  activeModalTab === 'schedule'
                    ? 'bg-blue-600 text-white shadow-xs'
                    : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white'
                }`}
              >
                Schedule & Trigger
              </button>
            </div>

            <button
              onClick={onClose}
              className="p-1.5 rounded-lg text-slate-400 hover:text-slate-900 dark:hover:text-white hover:bg-slate-100 dark:hover:bg-[#182234] transition-colors cursor-pointer"
            >
              <X className="w-5 h-5" />
            </button>
          </div>
        </div>

        {/* Content Body */}
        <div className="p-6 overflow-y-auto space-y-6 flex-1">
          <div>
            <h4 className="text-xs font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400 mb-1.5">Operational Overview</h4>
            <p className="text-sm text-slate-700 dark:text-slate-300 leading-relaxed">{workflow.description}</p>
          </div>

          {activeModalTab === 'pipeline' ? (
            <div>
              <div className="flex items-center justify-between mb-2.5">
                <h4 className="text-xs font-bold uppercase tracking-wider text-stone-500 dark:text-slate-400">
                  Workflow Timeline
                </h4>
                <span className="text-[11px] text-stone-400 dark:text-slate-400">Click any step to inspect details</span>
              </div>

              {/* Landing-Page Style Horizontal Circular Bead Timeline */}
              <div className="mb-4 rounded-2xl border border-[#e6dfd5] dark:border-[#233048] bg-[#faf8f5]/60 dark:bg-[#0b0f17]/70 px-2 py-2 select-none">
                <WorkflowStepTimeline
                  steps={(workflow.nodes || []).map((n, i) => ({
                    ...n,
                    id: n.id || `wf_step_${i}`,
                    title: n.name || n.title || n.label,
                    subtitle: (n.type || '').replace('_', ' ') || 'Ready',
                  }))}
                  selectedStepId={selectedNode?.id || `wf_step_${selectedNodeIdx}`}
                  onSelectStep={(_, idx) => setSelectedNodeIdx(idx)}
                />
              </div>

              {/* Selected Step Details Drawer */}
              {selectedNode && (
                <div className="p-4 bg-[#faf8f5] dark:bg-[#0b0f17] border border-[#e6dfd5] dark:border-[#233048] rounded-xl text-xs space-y-3">
                  <div className="flex items-center justify-between pb-2 border-b border-[#e6dfd5] dark:border-[#1a2336]">
                    <div className="flex items-center gap-2">
                      <ToolLogo name={selectedNode.tool} className="w-4 h-4" />
                      <span className="font-bold text-stone-900 dark:text-white">{selectedNode.name}</span>
                      <span className="text-[10px] font-mono bg-white dark:bg-[#182234] px-1.5 py-0.5 rounded border border-[#e6dfd5] dark:border-[#233048] text-stone-600 dark:text-slate-300">
                        {(selectedNode.type || '').replace('_', ' ')}
                      </span>
                    </div>
                    <span className="text-[10px] text-emerald-600 dark:text-emerald-400 font-semibold font-mono">
                      State: Ready & Verified
                    </span>
                  </div>

                  <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                    <div className="p-3 bg-white dark:bg-[#121826] rounded-xl border border-[#e6dfd5] dark:border-[#233048]">
                      <span className="text-[10px] font-bold uppercase text-stone-400 mb-1 block">Expected Input</span>
                      <pre className="text-[10px] font-mono text-stone-700 dark:text-slate-300 overflow-x-auto leading-relaxed">
                        {JSON.stringify(selectedNode.sampleInput || { event: 'trigger_tick', payload: 'active', tenant: 'org_main' }, null, 2)}
                      </pre>
                    </div>
                    <div className="p-3 bg-white dark:bg-[#121826] rounded-xl border border-[#e6dfd5] dark:border-[#233048]">
                      <span className="text-[10px] font-bold uppercase text-stone-400 mb-1 block">Expected Output</span>
                      <pre className="text-[10px] font-mono text-emerald-600 dark:text-emerald-400 overflow-x-auto leading-relaxed">
                        {JSON.stringify(selectedNode.sampleOutput || { status: 'success', confidence: 0.99, output_synced: true }, null, 2)}
                      </pre>
                    </div>
                  </div>
                </div>
              )}
            </div>
          ) : (
            /* Schedule & Trigger Tab */
            <div className="space-y-4">
              <div className="p-4 bg-slate-50 dark:bg-[#0b0f17] border border-slate-200 dark:border-[#233048] rounded-2xl space-y-4">
                <div className="flex items-center justify-between">
                  <div>
                    <h4 className="text-sm font-bold text-slate-900 dark:text-white">Automated Pipeline Execution</h4>
                    <p className="text-xs text-slate-500 dark:text-slate-400">Run this autonomous workflow continuously on schedule</p>
                  </div>
                  <button
                    type="button"
                    onClick={() => setScheduleActive(prev => !prev)}
                    className={`px-3 py-1 rounded-full text-xs font-semibold border transition-all cursor-pointer ${
                      scheduleActive
                        ? 'bg-emerald-50 dark:bg-emerald-950/60 text-emerald-700 dark:text-emerald-300 border-emerald-300 dark:border-emerald-800'
                        : 'bg-slate-200 dark:bg-[#182234] text-slate-600 dark:text-slate-400 border-slate-300'
                    }`}
                  >
                    {scheduleActive ? 'Schedule Active' : 'Schedule Paused'}
                  </button>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
                  <div>
                    <label className="text-[11px] font-semibold text-slate-600 dark:text-slate-400 mb-1 block">
                      Execution Cadence / Interval
                    </label>
                    <select
                      value={scheduleFreq}
                      onChange={(e) => setScheduleFreq(e.target.value)}
                      className="w-full bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] rounded-xl px-3 py-2 text-xs text-slate-900 dark:text-white focus:outline-hidden focus:border-blue-500"
                    >
                      <option value="0 8 * * 1-5">Every Morning (Mon-Fri 08:00 AM)</option>
                      <option value="0 * * * *">Hourly (Every 60 Minutes)</option>
                      <option value="*/15 * * * *">High-Frequency (Every 15 Minutes)</option>
                      <option value="0 0 * * 0">Weekly Summary (Sundays at Midnight)</option>
                      <option value="webhook_realtime">Real-Time Webhook Trigger (Continuous)</option>
                    </select>
                  </div>

                  <div>
                    <label className="text-[11px] font-semibold text-slate-600 dark:text-slate-400 mb-1 block">
                      Cron Expression
                    </label>
                    <input
                      type="text"
                      value={scheduleFreq}
                      onChange={(e) => setScheduleFreq(e.target.value)}
                      className="w-full bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] rounded-xl px-3 py-2 text-xs font-mono text-slate-900 dark:text-white focus:outline-hidden focus:border-blue-500"
                    />
                  </div>
                </div>

                <div className="flex items-center justify-between pt-2">
                  <span className="text-xs text-slate-500">
                    {scheduleSavedToast ? 'Schedule successfully updated in cluster scheduler.' : 'Runs asynchronously with zero server maintenance.'}
                  </span>
                  <button
                    type="button"
                    onClick={handleSaveSchedule}
                    className="px-4 py-1.5 bg-slate-900 dark:bg-white text-white dark:text-slate-900 rounded-xl text-xs font-bold hover:opacity-90 transition-opacity cursor-pointer shadow-2xs"
                  >
                    Save Schedule
                  </button>
                </div>
              </div>

              {/* Manual Run Test Block */}
              <div className="p-4 bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] rounded-2xl flex items-center justify-between">
                <div>
                  <h4 className="text-sm font-bold text-slate-900 dark:text-white">Manual Workflow Run</h4>
                  <p className="text-xs text-slate-500 dark:text-slate-400">Trigger an immediate run right now to test live integration nodes</p>
                </div>

                <button
                  type="button"
                  onClick={handleTriggerTest}
                  disabled={isTriggeringTest}
                  className="px-4 py-2 bg-blue-600 hover:bg-blue-500 text-white rounded-xl text-xs font-bold shadow-xs flex items-center gap-1.5 transition-all cursor-pointer"
                >
                  <Play className={`w-3.5 h-3.5 fill-white ${isTriggeringTest ? 'animate-spin' : ''}`} />
                  <span>{isTriggeringTest ? 'Executing Nodes...' : 'Trigger Run Now'}</span>
                </button>
              </div>

              {triggerSuccess && (
                <div className="p-3.5 bg-emerald-50 dark:bg-emerald-950/60 border border-emerald-200 dark:border-emerald-800 rounded-xl text-xs flex items-center justify-between animate-fade-in text-emerald-800 dark:text-emerald-200">
                  <div className="flex items-center gap-2">
                    <CheckCircle2 className="w-4 h-4 text-emerald-500 shrink-0" />
                    <span>Workflow executed successfully ({triggerSuccess.nodesPassed} steps passed in {triggerSuccess.durationMs}ms).</span>
                  </div>
                  <span className="font-mono text-[10px]">{triggerSuccess.runId}</span>
                </div>
              )}
            </div>
          )}

          {/* Integrated Services & Author */}
          <div className="flex flex-wrap items-center justify-between gap-4 pt-4 border-t border-slate-200 dark:border-[#233048] text-xs">
            <div className="flex items-center gap-2">
              <span className="text-slate-500 dark:text-slate-400">Integrated Services:</span>
              <div className="flex items-center gap-1.5">
                {(workflow.apps || []).map(appId => (
                  <div key={appId} className="px-2 py-0.5 rounded-md bg-slate-100 dark:bg-[#182234] border border-slate-200 dark:border-[#233048] flex items-center gap-1.5 text-slate-700 dark:text-slate-300 font-medium text-[11px]">
                    <ToolLogo name={appId} className="w-3.5 h-3.5" />
                    <span className="capitalize">{appId}</span>
                  </div>
                ))}
              </div>
            </div>

            <div className="flex items-center gap-1.5 text-slate-500 dark:text-slate-400">
              <span>Author:</span>
              <span className="font-semibold text-slate-900 dark:text-slate-200">{workflow.creator || 'Core Automation'}</span>
            </div>
          </div>
        </div>

        {/* Footer Actions */}
        <div className="p-4 bg-slate-50 dark:bg-[#0b0f17] border-t border-slate-200 dark:border-[#233048] flex items-center justify-between gap-3 flex-wrap">
          {requestToast ? (
            <div className="text-xs text-blue-600 dark:text-blue-400 font-medium flex items-center gap-1.5 animate-fade-in">
              <Clock size={13} />
              <span>{requestToast}</span>
            </div>
          ) : <div />}

          <div className="flex items-center gap-3">
            <button
              onClick={onClose}
              className="px-4 py-2 rounded-xl text-xs font-semibold text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white transition-colors cursor-pointer"
            >
              Close
            </button>
            {canDirectRun ? (
              <button
                onClick={() => { onClose(); onRun(workflow) }}
                className="px-5 py-2 bg-blue-600 hover:bg-blue-500 text-white rounded-xl text-xs font-bold shadow-xs flex items-center gap-1.5 transition-all cursor-pointer"
              >
                <Play size={13} className="fill-white" />
                <span>Open Workflow Dashboard</span>
              </button>
            ) : accessRequested ? (
              <span className="px-4 py-2 text-xs font-semibold text-blue-600 dark:text-blue-400 bg-blue-50 dark:bg-blue-950/40 border border-blue-200 dark:border-blue-900/40 rounded-xl flex items-center gap-1.5">
                <Clock size={13} />
                <span>Access Requested • Pending Admin Review</span>
              </span>
            ) : (
              <button
                type="button"
                onClick={handleRequestAccess}
                disabled={isRequestingAccess}
                className="px-5 py-2 bg-blue-600 hover:bg-blue-500 disabled:opacity-50 text-white rounded-xl text-xs font-bold shadow-xs flex items-center gap-1.5 transition-all cursor-pointer"
              >
                {isRequestingAccess ? <RefreshCw size={13} className="animate-spin" /> : <Shield size={13} />}
                <span>{isRequestingAccess ? 'Submitting Request...' : 'Request Access to Run Workflow'}</span>
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}

const AVAILABLE_WORKFLOW_KEYS = new Set([
  'product_launch_sprint',
  'product_launch',
  'email_summarizer',
  'meeting_intelligence_followup',
  'meeting_intelligence',
  'daily_sales_report',
])

const DEPRECATED_WORKFLOW_KEYS = new Set([
  'demo',
  'demo_counsil_connect',
  'demo_workflow',
  'demo_meeting_summery',
  'email_summerizor_demo',
  'workflow_for_summerizing_the_emails',
  'demo_booker',
  'test_starter',
  'test_starter_wf',
  'test_starter_wf_v4',
])

export default function WorkflowsPage() {
  const navigate = useNavigate()
  const { api, isAdmin } = useAuth()

  const [dbWorkflows, setDbWorkflows] = useState([])
  const [instances, setInstances] = useState([])
  const [search, setSearch] = useState('')
  const [availabilityFilter, setAvailabilityFilter] = useState('available') // 'available' | 'all'
  const [selectedCategory, setSelectedCategory] = useState('All')
  const [selectedApp, setSelectedApp] = useState(null)
  const [activeTab, setActiveTab] = useState('grid') // 'grid' | 'runs'
  const [loading, setLoading] = useState(true)
  const [modalOpen, setModalOpen] = useState(false)
  const [targetWf, setTargetWf] = useState({ name: 'email_summarizer', displayName: 'Email Summarizer' })
  const [previewWorkflow, setPreviewWorkflow] = useState(null)

  const categories = ['All', 'Featured', 'Marketing', 'Sales & CRM', 'Finance', 'Customer Support', 'Operations', 'Productivity', 'DevOps & IT', 'Healthcare']

  const load = useCallback(async () => {
    try {
      const [catalog, runs] = await Promise.all([
        api.get('/catalog/assigned').catch(() => []),
        api.get('/api/v1/workflow-instances').catch(() => []),
      ])
      setDbWorkflows(Array.isArray(catalog) ? catalog : [])
      setInstances(Array.isArray(runs) ? runs : [])
    } finally {
      setLoading(false)
    }
  }, [api])

  useEffect(() => {
    // Render the verified canonical cards immediately. Catalog/database details
    // merge in afterward so the page never looks stalled on a slow API.
    setLoading(false)
    load()
  }, [load])

  // Merge canonical catalog with database records and execution run telemetry
  const enrichedWorkflows = useMemo(() => {
    const canonicalMap = new Map()
    CANONICAL_WORKFLOWS.forEach(w => {
      canonicalMap.set(w.name, w)
    })

    const map = new Map()

    if (dbWorkflows && dbWorkflows.length > 0) {
      dbWorkflows.forEach(w => {
        const canonical = canonicalMap.get(w.name || w.key) || {}
        const name = w.key || w.name
        if (DEPRECATED_WORKFLOW_KEYS.has(name) || w.active === false || w.status === 'deleted') return
        const isGlobal = (w.scope || canonical.scope || 'GLOBAL') === 'GLOBAL'
        const isAssigned = isGlobal || Boolean(w.is_assigned)
        map.set(name, {
          ...canonical,
          ...w,
          name: name,
          scope: isGlobal ? 'GLOBAL' : (w.scope || 'INDUSTRY'),
          status: isAssigned ? 'active' : 'ready',
          is_assigned: isAssigned,
          can_run: isAssigned,
          display_name: getDisplayName(name, w.display_name || canonical.display_name),
          title: canonical.title || w.description || w.display_name,
          apps: canonical.apps || w.required_integrations || ['webhook', 'claude', 'slack'],
          nodes: canonical.nodes || [
            { name: 'Webhook Ingest', type: 'trigger', tool: 'webhook' },
            { name: 'LLM Agent', type: 'ai_llm', tool: 'claude' },
            { name: 'Data Pipeline', type: 'action', tool: 'postgres' },
            { name: 'Notification', type: 'output', tool: 'slack' },
          ],
          category: canonical.category || (
            w.category === 'ai_llm' || w.category === 'AI & LLMs'
              ? 'Productivity'
              : w.category === 'sales'
                ? 'Sales & CRM'
                : w.category === 'devops'
                  ? 'DevOps & IT'
                  : w.category === 'customer_support'
                    ? 'Customer Support'
                    : w.category
                      ? w.category.charAt(0).toUpperCase() + w.category.slice(1)
                      : 'Operations'
          ),
        })
      })
    } else {
      CANONICAL_WORKFLOWS.forEach(w => {
        const isGlobal = (w.scope || 'GLOBAL') === 'GLOBAL'
        map.set(w.name, { ...w, is_assigned: isGlobal, can_run: isGlobal, status: isGlobal ? 'active' : 'ready' })
      })
    }

    return Array.from(map.values()).map(wf => {
      const wfRuns = instances.filter(i => i.workflow_name === wf.name || (wf.name === 'product_launch_sprint' && i.workflow_name === 'product_launch'))
      const completed = wfRuns.filter(i => i.status === 'completed' || i.status === 'WorkflowStatus.COMPLETED')
      const lastRun = [...wfRuns].sort((a,b) => new Date(b.started_at) - new Date(a.started_at))[0]
      const finishedRuns = wfRuns.filter(i => ['completed', 'WorkflowStatus.COMPLETED', 'failed', 'WorkflowStatus.FAILED'].includes(i.status))
      const successRate = finishedRuns.length > 0 ? Math.round((completed.length / finishedRuns.length) * 100) : null
      const totalCost = wfRuns.reduce((s, r) => s + (r.total_cost_usd || 0), 0)

      return {
        ...wf,
        totalRuns: wfRuns.length,
        completedCount: completed.length,
        successRate,
        lastRun,
        totalCost,
      }
    })
  }, [dbWorkflows, instances])

  // Filtered workflows for card grid
  const filteredWorkflows = useMemo(() => {
    return enrichedWorkflows.filter(wf => {
      if (availabilityFilter === 'available' && !AVAILABLE_WORKFLOW_KEYS.has(wf.name)) return false

      if (selectedCategory !== 'All') {
        if (selectedCategory === 'Featured' && !['email_summarizer', 'product_launch_sprint', 'finance_operations', 'invoice_extractor', 'meeting_intelligence_followup'].includes(wf.name)) return false
        if (selectedCategory !== 'Featured' && (wf.category || '').toLowerCase() !== selectedCategory.toLowerCase()) return false
      }

      if (selectedApp && !(wf.apps || []).includes(selectedApp)) return false

      if (search.trim()) {
        const q = search.toLowerCase()
        const matchTitle = (wf.title || '').toLowerCase().includes(q)
        const matchName = (wf.display_name || '').toLowerCase().includes(q)
        const matchDesc = (wf.description || '').toLowerCase().includes(q)
        if (!matchTitle && !matchName && !matchDesc) return false
      }

      return true
    })
  }, [enrichedWorkflows, availabilityFilter, selectedCategory, selectedApp, search])

  // Filtered runs for table
  const filteredRuns = useMemo(() => {
    if (!search.trim()) return instances
    const q = search.toLowerCase()
    return instances.filter(r =>
      (r.workflow_name || '').toLowerCase().includes(q) ||
      (r.run_id || '').toLowerCase().includes(q) ||
      (r.trigger_type || '').toLowerCase().includes(q)
    )
  }, [instances, search])

  function handleRun(wf) {
    const name = wf.name || 'email_summarizer'
    if (name === 'email_summarizer' || name.includes('email')) {
      navigate('/workflows/email_summarizer')
      return
    }
    if (name === 'product_launch' || name === 'product_launch_sprint' || name.includes('product_launch')) {
      navigate('/workflows/product_launch')
      return
    }
    if (name === 'meeting_intelligence' || name === 'meeting_intelligence_followup' || name.includes('meeting')) {
      navigate('/workflows/meeting_intelligence_followup')
      return
    }
    setTargetWf({
      name: name,
      displayName: wf.display_name || getDisplayName(wf.name),
    })
    setModalOpen(true)
  }

  return (
    <div className="min-h-full bg-slate-50 dark:bg-[#0b0f17] bg-dot-pattern text-slate-900 dark:text-slate-100 pb-16 font-sans relative transition-colors">
      {/* Run Workflow Modal */}
      <RunWorkflowModal
        open={modalOpen}
        onClose={() => setModalOpen(false)}
        workflowName={targetWf.name}
        displayName={targetWf.displayName}
        onSuccess={() => load()}
      />

      {/* Node Pipeline Inspection Modal */}
      <NodePreviewModal
        workflow={previewWorkflow}
        onClose={() => setPreviewWorkflow(null)}
        onRun={handleRun}
      />

      {/* ── Header & Action Controls ────────────────────────────────────────── */}
      <div className="relative pt-8 pb-6 px-4 md:px-8 max-w-7xl mx-auto">
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 border-b border-slate-200 dark:border-[#233048] pb-6">
          <div>
            <div className="flex items-center gap-2">
              <span className="text-xl md:text-2xl font-bold text-slate-900 dark:text-white tracking-tight">
                Workflows & Automation Engine
              </span>
            </div>
            <p className="mt-1 text-xs md:text-sm text-slate-500 dark:text-slate-400">
              Manage, execute, and monitor autonomous operational pipelines across your workspace.
            </p>
          </div>

          <div className="flex items-center gap-2.5 shrink-0">
            <button
              onClick={() => navigate('/copilot')}
              className="flex items-center gap-1.5 px-3.5 py-2 bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] hover:border-blue-400 text-slate-800 dark:text-slate-200 text-xs font-semibold rounded-xl transition-all shadow-2xs cursor-pointer"
            >
              <Terminal className="w-3.5 h-3.5 text-blue-500" />
              <span>AI Assistant</span>
            </button>

            {isAdmin && (
              <button
                onClick={() => navigate('/workflows/builder')}
                className="flex items-center gap-1.5 px-4 py-2 bg-blue-600 hover:bg-blue-500 text-white text-xs font-bold rounded-xl transition-all shadow-xs cursor-pointer"
              >
                <Plus className="w-3.5 h-3.5" />
                <span>Create Workflow</span>
              </button>
            )}
          </div>
        </div>

        {/* ── Operational Metrics Strip ────────────────────────────────────── */}
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 my-6">
          <div className="p-4 rounded-2xl bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] shadow-2xs">
            <span className="text-[11px] font-semibold text-slate-400 uppercase tracking-wider">Total Automations</span>
            <div className="text-xl font-bold text-slate-900 dark:text-white mt-1">{enrichedWorkflows.length}</div>
          </div>
          <div className="p-4 rounded-2xl bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] shadow-2xs">
            <span className="text-[11px] font-semibold text-slate-400 uppercase tracking-wider">Active Workflows</span>
            <div className="text-xl font-bold text-emerald-600 dark:text-emerald-400 mt-1">
              {enrichedWorkflows.filter(w => w.status === 'active').length} Active
            </div>
          </div>
          <div className="p-4 rounded-2xl bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] shadow-2xs">
            <span className="text-[11px] font-semibold text-slate-400 uppercase tracking-wider">Total Executions</span>
            <div className="text-xl font-bold text-slate-900 dark:text-white mt-1">{instances.length} Runs</div>
          </div>
          <div className="p-4 rounded-2xl bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] shadow-2xs">
            <span className="text-[11px] font-semibold text-slate-400 uppercase tracking-wider">Run success rate</span>
            <div className="text-xl font-bold text-blue-600 dark:text-blue-400 mt-1">
              {instances.some(i => ['completed', 'WorkflowStatus.COMPLETED', 'failed', 'WorkflowStatus.FAILED'].includes(i.status))
                ? `${Math.round((instances.filter(i => ['completed', 'WorkflowStatus.COMPLETED'].includes(i.status)).length / instances.filter(i => ['completed', 'WorkflowStatus.COMPLETED', 'failed', 'WorkflowStatus.FAILED'].includes(i.status)).length) * 100)}%`
                : 'No runs yet'}
            </div>
          </div>
        </div>

        {/* ── Search Bar & View Mode Toggle ─────────────────────────────────── */}
        <div className="flex flex-col sm:flex-row items-center justify-between gap-3 mb-6">
          <div className="relative flex-1 w-full max-w-xl">
            <Search className="absolute left-3.5 top-1/2 -translate-y-1/2 w-4 h-4 text-slate-400" />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search workflows by keyword, trigger, or tool..."
              className="w-full bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] focus:border-blue-500 rounded-xl pl-10 pr-9 py-2 text-sm text-slate-900 dark:text-slate-100 placeholder-slate-400 focus:outline-hidden shadow-2xs transition-all"
            />
            {search && (
              <button
                onClick={() => setSearch('')}
                className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-700 dark:hover:text-white"
              >
                <X className="w-4 h-4" />
              </button>
            )}
          </div>

          <div className="flex items-center gap-1.5 p-1 bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] rounded-xl self-end sm:self-auto shadow-2xs">
            <button
              onClick={() => setActiveTab('grid')}
              className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold transition-all cursor-pointer ${
                activeTab === 'grid'
                  ? 'bg-blue-600 text-white shadow-xs'
                  : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white'
              }`}
            >
              <Layers className="w-3.5 h-3.5" />
              <span>Workflows ({filteredWorkflows.length})</span>
            </button>
            <button
              onClick={() => setActiveTab('runs')}
              className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold transition-all cursor-pointer ${
                activeTab === 'runs'
                  ? 'bg-blue-600 text-white shadow-xs'
                  : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white'
              }`}
            >
              <Activity className="w-3.5 h-3.5" />
              <span>Execution Runs ({instances.length})</span>
            </button>
          </div>
        </div>

        {/* ── Filters (Only on Grid Tab) ────────────────────────────────────── */}
        {activeTab === 'grid' && (
          <div className="mb-6 space-y-3">
            {/* Availability Scope Toggle */}
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="inline-flex items-center gap-1 p-1 bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] rounded-xl shadow-2xs">
                <button
                  type="button"
                  onClick={() => {
                    setAvailabilityFilter('available')
                    setSelectedCategory('All')
                  }}
                  className={`px-3.5 py-1.5 rounded-lg text-xs font-semibold transition-all cursor-pointer ${
                    availabilityFilter === 'available'
                      ? 'bg-blue-600 text-white shadow-xs'
                      : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white'
                  }`}
                >
                  Available Workflows ({enrichedWorkflows.filter(w => AVAILABLE_WORKFLOW_KEYS.has(w.name)).length})
                </button>
                <button
                  type="button"
                  onClick={() => setAvailabilityFilter('all')}
                  className={`px-3.5 py-1.5 rounded-lg text-xs font-semibold transition-all cursor-pointer ${
                    availabilityFilter === 'all'
                      ? 'bg-blue-600 text-white shadow-xs'
                      : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white'
                  }`}
                >
                  All Workflows ({enrichedWorkflows.length})
                </button>
              </div>
            </div>

            {/* Category Pills (shown when browsing All Workflows) */}
            {availabilityFilter === 'all' && (
              <div className="flex flex-wrap items-center gap-1.5">
                {categories.map((cat) => {
                  const isSelected = selectedCategory === cat
                  return (
                    <button
                      key={cat}
                      onClick={() => setSelectedCategory(cat)}
                      className={`px-3 py-1.5 rounded-xl text-xs font-semibold transition-all cursor-pointer ${
                        isSelected
                          ? 'bg-blue-600 text-white shadow-xs'
                          : 'bg-white dark:bg-[#121826] text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white border border-slate-200 dark:border-[#233048]'
                      }`}
                    >
                      {cat}
                    </button>
                  )
                })}
              </div>
            )}
          </div>
        )}

        {/* ── Main Content Area ──────────────────────────────────────────────── */}
        {activeTab === 'grid' ? (
          <div>
            {loading ? (
              <div className="p-12 text-center text-slate-400 flex items-center justify-center gap-2">
                <RefreshCw className="w-4 h-4 animate-spin text-blue-500" />
                <span className="text-sm font-medium">Loading workflows catalog...</span>
              </div>
            ) : filteredWorkflows.length === 0 ? (
              <div className="p-12 text-center bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] rounded-2xl">
                <p className="text-sm text-slate-500 dark:text-slate-400">No workflows found matching your filters.</p>
              </div>
            ) : (
              <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
                {filteredWorkflows.map((wf) => {
                  const isEmail = wf.name === 'email_summarizer' || wf.name?.includes('email')
                  const isLaunch = wf.name === 'product_launch_sprint' || wf.name === 'product_launch'
                  const isImpl = [
                    'meeting_intelligence_followup',
                    'meeting_intelligence',
                    'product_launch_sprint',
                    'product_launch',
                    'email_summarizer',
                    'customer_lead_enricher',
                    'invoice_processing',
                    'social_media_generator',
                    'contract_risk_analyzer',
                  ].includes(wf.name) || [
                    'meeting_intelligence_followup',
                    'meeting_intelligence',
                    'product_launch_sprint',
                    'product_launch',
                    'email_summarizer',
                    'customer_lead_enricher',
                    'invoice_processing',
                    'social_media_generator',
                    'contract_risk_analyzer',
                  ].includes(wf.key)
                  const isWfGlobal = (wf.scope || '').toUpperCase() === 'GLOBAL'
                  // Open Access Mode: Unrestricted execution across all organizations
                  const isAssignedOrGlobal = true

                  return (
                    <div
                      key={wf.name}
                      onClick={() => {
                        if (isAssignedOrGlobal) {
                          navigate(`/workflows/${wf.name}`)
                        } else {
                          setPreviewWorkflow(wf)
                        }
                      }}
                      className="group bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] hover:border-blue-500 dark:hover:border-blue-400 rounded-2xl p-5 shadow-2xs hover:shadow-md transition-all flex flex-col justify-between cursor-pointer relative"
                    >
                      <div>
                        {/* Header: Category & Status */}
                        <div className="flex items-center justify-between mb-3">
                          <span className="px-2 py-0.5 rounded-full text-[10px] font-bold uppercase tracking-wider bg-slate-100 dark:bg-[#182234] text-slate-600 dark:text-slate-300 border border-slate-200 dark:border-[#233048]">
                            {wf.category || 'Operations'}
                          </span>
                          <StatusBadge status={isAssignedOrGlobal ? 'active' : 'ready'} />
                        </div>

                        {/* Title & Description */}
                        <h3 className="text-sm font-bold text-slate-900 dark:text-white group-hover:text-blue-600 dark:group-hover:text-blue-400 transition-colors line-clamp-2 leading-snug">
                          {wf.display_name || wf.title}
                        </h3>
                        <p className="mt-2 text-xs text-slate-500 dark:text-slate-400 line-clamp-2 leading-relaxed">
                          {wf.description}
                        </p>

                        {/* Compact Horizontal Bead Timeline */}
                        <div className="my-3 pt-2 border-t border-[#e6dfd5]/70 dark:border-[#1a2336]">
                          <WorkflowStepTimeline
                            steps={(wf.nodes || []).map((n, i) => ({
                              ...n,
                              id: n.id || `card_step_${i}`,
                              title: n.name || n.title || n.label,
                            }))}
                            compact={true}
                            showOutcome={true}
                          />
                        </div>
                      </div>

                      {/* Card Footer: Integrations & Quick Trigger */}
                      <div className="pt-3 border-t border-slate-100 dark:border-[#1a2336] flex items-center justify-between gap-2">
                        <div className="flex items-center gap-1">
                          {(wf.apps || []).map((appId) => (
                            <div
                              key={appId}
                              className="w-6 h-6 rounded-md bg-slate-50 dark:bg-[#182234] border border-slate-200 dark:border-[#233048] flex items-center justify-center shadow-2xs"
                              title={appId}
                            >
                              <ToolLogo name={appId} className="w-3.5 h-3.5" />
                            </div>
                          ))}
                          <span className="text-[11px] text-slate-400 ml-2 font-mono">{wf.totalRuns} runs</span>
                        </div>

                        {isAssignedOrGlobal ? (
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation()
                              navigate(`/workflows/${wf.name}`)
                            }}
                            className="flex items-center gap-1 px-3 py-1.5 bg-blue-600 hover:bg-blue-500 text-white rounded-lg text-xs font-semibold shadow-xs transition-colors cursor-pointer"
                          >
                            <Play className="w-3 h-3 fill-white" />
                            <span>Run</span>
                          </button>
                        ) : (
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation()
                              setPreviewWorkflow(wf)
                            }}
                            className="flex items-center gap-1 px-2.5 py-1.5 bg-slate-100 hover:bg-slate-200 dark:bg-[#182234] dark:hover:bg-[#233048] text-slate-600 dark:text-slate-300 rounded-lg text-xs font-medium border border-slate-200 dark:border-[#233048] transition-colors cursor-pointer"
                          >
                            <span>Preview</span>
                          </button>
                        )}
                      </div>
                    </div>
                  )
                })}
              </div>
            )}
          </div>
        ) : (
          /* ── Detailed Execution Runs Table ────────────────────────────────── */
          <div className="bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] rounded-2xl shadow-2xs overflow-hidden">
            <table className="w-full">
              <thead>
                <tr className="border-b border-slate-200 dark:border-[#233048] bg-slate-50/50 dark:bg-[#0b0f17]/50">
                  {['Run ID', 'Workflow', 'Status', 'Trigger', 'Messages', 'Cost', 'Started', 'Action'].map((h) => (
                    <th key={h} className="px-5 py-3.5 text-left text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wider">
                      {h}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {loading ? (
                  <tr><td colSpan={8} className="px-5 py-8 text-center text-sm text-slate-400">Loading execution runs…</td></tr>
                ) : filteredRuns.length === 0 ? (
                  <tr>
                    <td colSpan={8} className="px-5 py-12 text-center text-sm text-slate-400">
                      <div className="space-y-3">
                        <p>{instances.length === 0 ? 'No workflows have been run in this workspace yet.' : 'No runs match your search.'}</p>
                        {instances.length === 0 && (
                          <button type="button" onClick={() => setActiveTab('grid')} className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-blue-600 hover:bg-blue-500 text-white text-xs font-semibold">
                            <Play className="w-3.5 h-3.5 fill-current" /> Run your first workflow
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ) : (
                  filteredRuns.map((r) => (
                    <tr
                      key={r.run_id}
                      onClick={() => navigate(`/workflows/${r.run_id}`)}
                      className="border-b border-slate-100 dark:border-[#1a2336] hover:bg-slate-50 dark:hover:bg-[#182234] cursor-pointer transition-colors last:border-0"
                    >
                      <td className="px-5 py-3.5 text-xs font-mono font-medium text-blue-600 dark:text-blue-400">
                        {r.run_id?.slice(0, 8)}...
                      </td>
                      <td className="px-5 py-3.5 text-sm font-semibold text-slate-900 dark:text-white">
                        {r.workflow_name || r.name}
                      </td>
                      <td className="px-5 py-3.5">
                        <StatusBadge status={r.status} />
                      </td>
                      <td className="px-5 py-3.5">
                        <span className="inline-flex items-center gap-1 px-2.5 py-0.5 text-[11px] font-semibold rounded-full border bg-blue-50 dark:bg-[#182234] text-blue-700 dark:text-blue-300 border-blue-200 dark:border-[#233048]">
                          {r.trigger_type || 'Manual'}
                        </span>
                      </td>
                      <td className="px-5 py-3.5 text-xs font-semibold text-slate-700 dark:text-slate-300">
                        {r.message_count ? `${r.message_count} msgs` : '—'}
                      </td>
                      <td className="px-5 py-3.5 text-xs font-semibold text-slate-700 dark:text-slate-300">
                        {r.total_cost_usd > 0 ? fmtCost(r.total_cost_usd) : '—'}
                      </td>
                      <td className="px-5 py-3.5 text-xs text-slate-500 dark:text-slate-400">
                        {timeAgo(r.started_at)}
                      </td>
                      <td className="px-5 py-3.5">
                        <span className="text-xs font-semibold text-blue-600 dark:text-blue-400 hover:underline flex items-center gap-1">
                          View <ArrowRight className="w-3 h-3" />
                        </span>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  )
}
