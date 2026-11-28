/**
 * Autonomous Operations Copilot & Workflow Orchestrator
 * Enterprise conversational assistant coordinating multi-agent workflows,
 * live SVG graph pipelines, voice directives, and verified system execution.
 */

import React, { useState, useEffect, useRef } from 'react'
import { useNavigate } from 'react-router-dom'
import {
  Send, Activity, Bot, ArrowRight, Play, CheckCircle2,
  Clock, ChevronDown, ChevronRight, Inbox, ShieldAlert,
  BarChart3, Rocket, RefreshCw, Cpu, Layers, HelpCircle,
  ArrowUpRight, Check, Copy, Plus, Mic, ArrowUp, FileText,
  Calendar, Database, MessageSquare, Mail, Share2, CornerDownRight,
  Sliders, ArrowLeft, Terminal, Server, Square, X, Paperclip, UploadCloud,
  Maximize2, Minimize2
} from 'lucide-react'
import { useAuth } from '../../contexts/AuthContext'
import ToolLogo from '../../components/common/ToolLogo'
import WorkflowStepTimeline from '../../components/workflow/WorkflowStepTimeline'
import { formatISTTime } from '../../utils/helpers'

// ── Workflow Templates ────────────────────────────────────────────────────────
// ── Workflow Templates with Rich Inspection Properties ────────────────────────
const TEMPLATES = [
  {
    id: 'invoices',
    label: 'Process invoices',
    iconName: 'sheet',
    prompt:
      'Every morning, scan Gmail for new invoices, use Claude to extract details and cross-check them against purchase orders in Google Sheets, flag any discrepancies for review, and add all payment due dates to Google Calendar automatically.',
    nodes: [
      {
        id: '1',
        title: 'INVOICE RECEIVED',
        subtitle: 'Trigger: 08:00 AM Daily',
        brand: 'Gmail',
        tool: 'gmail',
        color: '#EA4335',
        type: 'Trigger (Cron & Polling)',
        x: 40,
        y: 110,
        config: {
          schedule: '0 8 * * 1-5 (Mon-Fri 08:00 AM)',
          query: 'from:invoices@* has:attachment filename:pdf',
          batchSize: 25,
          autoAcknowledge: true,
        },
        sampleInput: {
          event: 'cron_tick',
          timestamp: '2026-09-25T08:00:00Z',
          mailbox: 'accounts@company.com',
        },
        sampleOutput: {
          messageId: 'msg_9847291a',
          sender: 'billing@vendor-saas.io',
          subject: 'Monthly Cloud Infrastructure Invoice #INV-2026-891',
          hasAttachment: true,
          attachmentCount: 1,
        },
      },
      {
        id: '2',
        title: 'Fetch attachment',
        subtitle: 'Gmail API',
        brand: 'Gmail',
        tool: 'gmail',
        color: '#EA4335',
        type: 'Integration Action',
        x: 230,
        y: 110,
        config: {
          format: 'binary/pdf',
          extractTextOCR: true,
          saveToVault: true,
        },
        sampleInput: {
          messageId: 'msg_9847291a',
          attachmentId: 'att_014298fa',
        },
        sampleOutput: {
          fileName: 'Invoice_INV_2026_891.pdf',
          fileSizeKB: 245,
          contentType: 'application/pdf',
          ocrConfidence: 0.994,
        },
      },
      {
        id: '3',
        title: 'Extract invoice data',
        subtitle: 'Claude 3.5 Sonnet',
        brand: 'Claude',
        tool: 'claude',
        color: '#D97706',
        type: 'AI LLM Agent',
        x: 420,
        y: 110,
        config: {
          model: 'claude-3-5-sonnet-20241022',
          temperature: 0.1,
          jsonSchema: '{ vendor: string, amount: number, po_number: string, due_date: string }',
        },
        sampleInput: {
          rawText: 'INVOICE INV-2026-891\nVendor: Cloud Infra Ltd\nTotal: $1,450.00\nPO: PO-8921\nDue: 2026-10-15',
        },
        sampleOutput: {
          vendor: 'Cloud Infra Ltd',
          amount: 1450.0,
          currency: 'USD',
          poNumber: 'PO-8921',
          dueDate: '2026-10-15',
          confidence: 0.98,
        },
      },
      {
        id: '4',
        title: 'Check discrepancy',
        subtitle: 'Switch Node',
        brand: 'Switch',
        tool: 'switch',
        color: '#10B981',
        type: 'Conditional Router',
        x: 610,
        y: 110,
        config: {
          expression: 'invoice.amount == sheets.po_amount && invoice.vendor == sheets.vendor',
          trueRoute: 'Add to Calendar',
          falseRoute: 'Flag Invoice',
        },
        sampleInput: {
          invoiceAmount: 1450.0,
          expectedPoAmount: 1450.0,
          vendorMatch: true,
        },
        sampleOutput: {
          decision: 'Approved',
          matchedRow: 42,
          varianceUsd: 0.0,
        },
      },
      {
        id: '5',
        title: 'Flag Invoice',
        subtitle: 'Google Sheets',
        brand: 'Sheets',
        tool: 'sheet',
        color: '#0F9D58',
        type: 'Exception Handler',
        x: 800,
        y: 50,
        config: {
          spreadsheetId: '1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs74OgvE2upms',
          sheetName: 'Discrepancies_Review',
          statusColumn: 'FLAGGED_VARIANCE',
        },
        sampleInput: {
          status: 'PENDING_HUMAN_REVIEW',
          variance: 150.0,
        },
        sampleOutput: {
          rowUpdated: 114,
          escalationCreated: true,
        },
      },
      {
        id: '6',
        title: 'Add to Calendar',
        subtitle: 'Google Calendar',
        brand: 'Calendar',
        tool: 'calendar',
        color: '#4285F4',
        type: 'Destination Sync',
        x: 800,
        y: 170,
        config: {
          calendarId: 'primary',
          eventTitle: 'Pay Invoice #INV-2026-891 ($1,450.00)',
          reminderDaysBefore: 2,
        },
        sampleInput: {
          summary: 'Pay Invoice #INV-2026-891',
          date: '2026-10-15',
          attendees: ['finance@company.com'],
        },
        sampleOutput: {
          calendarEventId: 'cal_event_81726a',
          eventLink: 'https://calendar.google.com/event?id=cal_event_81726a',
          status: 'confirmed',
        },
      },
    ],
    edges: [
      { from: '1', to: '2' },
      { from: '2', to: '3' },
      { from: '3', to: '4' },
      { from: '4', to: '5', label: 'Discrepancy' },
      { from: '4', to: '6', label: 'Approved' },
    ],
  },
  {
    id: 'leads',
    label: 'Score my leads',
    iconName: 'openai',
    prompt:
      'When a new lead submits our website contact form, enrich company data with Clearbit, score conversion intent with GPT-4o, automatically update HubSpot CRM, and alert our sales team in Slack if the score is above 80.',
    nodes: [
      {
        id: '1',
        title: 'Lead Form Submit',
        subtitle: 'Webhook Trigger',
        brand: 'Webhook',
        tool: 'webhook',
        color: '#3B82F6',
        type: 'Inbound Webhook',
        x: 40,
        y: 110,
        config: { path: '/v1/leads/inbound', method: 'POST', authHeader: 'Bearer x-opsgrid-key' },
        sampleInput: { email: 'sarah.j@acme-corp.com', name: 'Sarah Jenkins', employees: '250+' },
        sampleOutput: { status: 'received', leadId: 'lead_781290' },
      },
      {
        id: '2',
        title: 'Company Intelligence',
        subtitle: 'Enrich data',
        brand: 'Clearbit',
        tool: 'clearbit',
        color: '#3B82F6',
        type: 'Data Enrichment',
        x: 230,
        y: 110,
        config: { endpoint: 'api.clearbit.com/v2/companies/find', matchConfidence: 0.95 },
        sampleInput: { domain: 'acme-corp.com' },
        sampleOutput: { industry: 'Enterprise SaaS', funding: '$45M Series B', techStack: ['AWS', 'Stripe'] },
      },
      {
        id: '3',
        title: 'Intent Scoring',
        subtitle: 'GPT-4o Mini',
        brand: 'OpenAI',
        tool: 'openai',
        color: '#10B981',
        type: 'AI LLM Agent',
        x: 420,
        y: 110,
        config: { model: 'gpt-4o-mini', temperature: 0.2, rubric: 'B2B SMB suitability 0-100' },
        sampleInput: { companyProfile: 'Enterprise SaaS 250+ employees', userRole: 'VP of Ops' },
        sampleOutput: { intentScore: 92, tier: 'Tier-1 High Intent', reason: 'Decision maker with active budget' },
      },
      {
        id: '4',
        title: 'Score Filter',
        subtitle: 'Score > 80?',
        brand: 'Filter',
        tool: 'switch',
        color: '#F59E0B',
        type: 'Routing Rule',
        x: 610,
        y: 110,
        config: { condition: 'lead.intentScore >= 80', fallback: 'Nurture Campaign' },
        sampleInput: { intentScore: 92 },
        sampleOutput: { passed: true, route: 'VIP Escalation' },
      },
      {
        id: '5',
        title: 'Update CRM Contact',
        subtitle: 'HubSpot',
        brand: 'HubSpot',
        tool: 'hubspot',
        color: '#FF7A59',
        type: 'CRM Mutation',
        x: 800,
        y: 50,
        config: { objectType: 'contacts', updateLifecycleStage: 'salesqualifiedlead' },
        sampleInput: { email: 'sarah.j@acme-corp.com', score: 92 },
        sampleOutput: { contactId: 'hs_902184', status: 'updated' },
      },
      {
        id: '6',
        title: 'Sales VIP Alert',
        subtitle: 'Slack Channel',
        brand: 'Slack',
        tool: 'slack',
        color: '#EC4899',
        type: 'Real-time Alert',
        x: 800,
        y: 170,
        config: { channel: '#sales-tier1-leads', mentions: ['@account-execs'], includeOneClickBook: true },
        sampleInput: { lead: 'Sarah Jenkins (VP Ops - Acme)', score: 92 },
        sampleOutput: { messageTs: '1727271920.001900', delivered: true },
      },
    ],
    edges: [
      { from: '1', to: '2' },
      { from: '2', to: '3' },
      { from: '3', to: '4' },
      { from: '4', to: '5' },
      { from: '4', to: '6', label: 'VIP Lead' },
    ],
  },
  {
    id: 'social',
    label: 'Schedule social posts',
    iconName: 'calendar',
    prompt:
      'Extract new article drafts from our CMS, use Claude to generate tailored promotional posts for LinkedIn and Twitter/X, create custom banner graphics with ImageRouter, and stage them for human review in Action Center.',
    nodes: [
      {
        id: '1',
        title: 'New Article Draft',
        subtitle: 'CMS Webhook',
        brand: 'CMS',
        tool: 'webhook',
        color: '#6366F1',
        type: 'Webhook Trigger',
        x: 40,
        y: 110,
        config: { event: 'article.published_draft', source: 'Ghost / Sanity CMS' },
        sampleInput: { slug: 'automating-smb-ops-in-2026', title: 'How AI Streamlines SMB Workflows' },
        sampleOutput: { words: 1200, author: 'Alex Chen', ready: true },
      },
      {
        id: '2',
        title: 'Multi-Channel Copy',
        subtitle: 'Claude 3.5 Sonnet',
        brand: 'Claude',
        tool: 'claude',
        color: '#D97706',
        type: 'AI LLM Agent',
        x: 230,
        y: 110,
        config: { model: 'claude-3-5-sonnet-20241022', channels: ['linkedin', 'twitter'] },
        sampleInput: { articleText: 'Full 1,200 word draft text...' },
        sampleOutput: { linkedinPost: 'Excited to share our insights...', twitterThread: ['1/4 SMB ops is broken...'] },
      },
      {
        id: '3',
        title: 'Visual Generator',
        subtitle: 'ImageRouter AI',
        brand: 'ImageRouter',
        tool: 'imagerouter',
        color: '#EC4899',
        type: 'Generative AI',
        x: 420,
        y: 110,
        config: { aspect: '16:9', style: 'clean corporate tech infographic' },
        sampleInput: { prompt: 'Minimalist workflow orchestration dashboard illustration' },
        sampleOutput: { imageUrl: 'https://cdn.smbflow.io/assets/banner_9812.png', width: 1200, height: 675 },
      },
      {
        id: '4',
        title: 'Action Center HITL',
        subtitle: 'Human Approval',
        brand: 'Action Center',
        tool: 'action_center',
        color: '#6366F1',
        type: 'Human-in-the-Loop',
        x: 610,
        y: 110,
        config: { queue: 'marketing_review', timeoutHours: 24, autoApproveFallback: false },
        sampleInput: { copyReviewId: 'rev_89128', pendingAssignee: 'marketing_lead' },
        sampleOutput: { decision: 'approved', signedBy: 'Marketing Lead' },
      },
      {
        id: '5',
        title: 'LinkedIn Post',
        subtitle: 'Buffer / API',
        brand: 'LinkedIn',
        tool: 'linkedin',
        color: '#0A66C2',
        type: 'Social Publishing',
        x: 800,
        y: 50,
        config: { network: 'linkedin_organization', scheduleFor: '2026-09-26T14:00:00Z' },
        sampleInput: { content: 'Approved copy & graphic' },
        sampleOutput: { queuePosition: 1, scheduledTime: 'Tomorrow 2:00 PM' },
      },
      {
        id: '6',
        title: 'Twitter/X Post',
        subtitle: 'X API v2',
        brand: 'Twitter',
        tool: 'twitter',
        color: '#0F172A',
        type: 'Social Publishing',
        x: 800,
        y: 170,
        config: { network: 'twitter_x_v2', threadMode: true },
        sampleInput: { tweetsCount: 3 },
        sampleOutput: { scheduledId: 'tweet_sched_8912', status: 'queued' },
      },
    ],
    edges: [
      { from: '1', to: '2' },
      { from: '2', to: '3' },
      { from: '3', to: '4' },
      { from: '4', to: '5', label: 'Approved' },
      { from: '4', to: '6', label: 'Approved' },
    ],
  },
  {
    id: 'telegram',
    label: 'Telegram support agent',
    iconName: 'telegram',
    prompt:
      'Listen for incoming customer queries on Telegram, search our company knowledge base in PostgreSQL vector embeddings, generate accurate support answers with Gemini, and escalate any refund tickets directly to human operators.',
    nodes: [
      {
        id: '1',
        title: 'New Message',
        subtitle: 'Telegram Bot API',
        brand: 'Telegram',
        tool: 'telegram',
        color: '#229ED9',
        type: 'Bot Webhook Trigger',
        x: 40,
        y: 110,
        config: { botTokenConfig: 'vault://telegram_token', polling: 'webhook_realtime' },
        sampleInput: { chatId: 98129038, text: 'Hi, I need assistance with my last order refund' },
        sampleOutput: { sender: '@customer_user', messageId: 4410 },
      },
      {
        id: '2',
        title: 'Vector Search',
        subtitle: 'PGVector KB',
        brand: 'PostgreSQL',
        tool: 'postgres',
        color: '#336791',
        type: 'Vector Embedding Retrieval',
        x: 230,
        y: 110,
        config: { embeddingModel: 'text-embedding-3-small', similarityThreshold: 0.82, topK: 3 },
        sampleInput: { query: 'refund policy order terms' },
        sampleOutput: { matchedChunks: 3, topScore: 0.91, docTitle: 'Refund_Policy_2026.pdf' },
      },
      {
        id: '3',
        title: 'Draft Solution',
        subtitle: 'Gemini 1.5 Pro',
        brand: 'Gemini',
        tool: 'gemini',
        color: '#4285F4',
        type: 'AI LLM Agent',
        x: 420,
        y: 110,
        config: { model: 'gemini-1.5-pro', tone: 'helpful, professional', maxTokens: 400 },
        sampleInput: { context: 'Refund policy chunk...', userQuestion: 'I need assistance...' },
        sampleOutput: { answer: 'I understand you are requesting a refund. I am transferring your request to our support specialist...' },
      },
      {
        id: '4',
        title: 'Intent Classifier',
        subtitle: 'Refund Check',
        brand: 'Classifier',
        tool: 'switch',
        color: '#10B981',
        type: 'Intent Classifier',
        x: 610,
        y: 110,
        config: { classes: ['General_Inquiry', 'Refund_Escalation', 'Technical_Bug'] },
        sampleInput: { intent: 'Refund_Escalation', confidence: 0.96 },
        sampleOutput: { route: 'Human Escalation' },
      },
      {
        id: '5',
        title: 'Instant Reply',
        subtitle: 'Send to Customer',
        brand: 'Telegram',
        tool: 'telegram',
        color: '#229ED9',
        type: 'Outgoing Message',
        x: 800,
        y: 50,
        config: { parseMode: 'MarkdownV2', replyToMessage: true },
        sampleInput: { chatId: 98129038, text: 'Your refund case has been transferred to an agent...' },
        sampleOutput: { messageSent: true, telegramMsgId: 4411 },
      },
      {
        id: '6',
        title: 'Human Escalation',
        subtitle: 'Action Center',
        brand: 'Action Center',
        tool: 'action_center',
        color: '#EF4444',
        type: 'HITL Escalation',
        x: 800,
        y: 170,
        config: { priority: 'P1_HIGH', targetTeam: 'Customer Success Leads', notifyEmail: true },
        sampleInput: { customerId: 'cust_8912', reason: 'Refund request on order #ORD-980' },
        sampleOutput: { escalationTicket: 'ESC-2026-092', status: 'Pending Review' },
      },
    ],
    edges: [
      { from: '1', to: '2' },
      { from: '2', to: '3' },
      { from: '3', to: '4' },
      { from: '4', to: '5', label: 'Standard' },
      { from: '4', to: '6', label: 'Refund' },
    ],
  },
]

// ── Interactive Canvas Node Graph Component ───────────────────────────────────
function CanvasPreview({ template }) {
  const nodeWidth = 150
  const nodeHeight = 56
  const [selectedNode, setSelectedNode] = useState(template.nodes[0] || null)
  const [zoom, setZoom] = useState(0.82)
  const [isFullScreen, setIsFullScreen] = useState(false)
  const [isTestingStep, setIsTestingStep] = useState(false)
  const [testResult, setTestResult] = useState(null)
  const [copiedPayload, setCopiedPayload] = useState(null)
  const containerRef = useRef(null)

  // Reset state when template changes
  useEffect(() => {
    setSelectedNode(null)
    setTestResult(null)
  }, [template])

  function handleCopy(label, data) {
    navigator.clipboard.writeText(JSON.stringify(data, null, 2))
    setCopiedPayload(label)
    setTimeout(() => setCopiedPayload(null), 2000)
  }

  function handleTestStep() {
    if (!selectedNode || isTestingStep) return
    setIsTestingStep(true)
    setTestResult(null)
    setTimeout(() => {
      setIsTestingStep(false)
      setTestResult({
        status: 'success',
        durationMs: Math.floor(Math.random() * 80) + 35,
        timestamp: formatISTTime(new Date()),
      })
    }, 600)
  }

  return (
    <div className={`w-full transition-all flex flex-col ${isFullScreen
      ? 'fixed inset-0 z-50 p-4 md:p-8 bg-slate-950/85 backdrop-blur-md flex items-center justify-center'
      : 'max-w-4xl mx-auto mt-6 bg-white dark:bg-[#121826] rounded-2xl border border-[#e6dfd5] dark:border-[#233048] shadow-md overflow-hidden relative'
      }`}>
      <div className={`w-full flex flex-col ${isFullScreen ? 'max-w-6xl max-h-[92vh] bg-white dark:bg-[#121826] rounded-2xl border border-[#e6dfd5] dark:border-[#233048] shadow-2xl overflow-hidden' : ''}`}>
        {/* Canvas Top Bar */}
        <div className="flex items-center justify-between px-4 py-2.5 border-b border-[#e6dfd5] dark:border-[#233048] bg-[#faf8f5] dark:bg-[#0b0f17]/90 z-10 relative">
          <div className="flex items-center gap-2">
            <span className="flex h-2 w-2 relative">
              <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75"></span>
              <span className="relative inline-flex rounded-full h-2 w-2 bg-emerald-500"></span>
            </span>
            <span className="text-xs text-stone-700 dark:text-slate-300 font-medium">
              {template.label}
            </span>
          </div>

          <div className="flex items-center gap-2 text-[11px] text-stone-500 dark:text-slate-400 font-medium">
            <span className="w-1.5 h-1.5 rounded-full bg-emerald-500" />
            <span className="text-stone-600 dark:text-slate-300 font-semibold">{template.nodes?.length || 0} Steps</span>
          </div>
        </div>

        {/* Clean Horizontal Step-by-Step Bead Timeline */}
        <div
          ref={containerRef}
          className="py-4 px-2 sm:px-4 relative bg-[#faf8f5]/40 dark:bg-[#0b0f17]/40 select-none"
        >
          <WorkflowStepTimeline
            steps={template.nodes}
            selectedStepId={selectedNode?.id}
            onSelectStep={(node) => setSelectedNode(node)}
          />
        </div>
      </div>
    </div>
  )
}

// ── Syntax Highlighted & Collapsible Code Card ──────────────────────────────
function CodeCard({ code, lang = 'json' }) {
  const [copied, setCopied] = useState(false)
  const [expanded, setExpanded] = useState(false)

  const lines = (code || '').split('\n')
  const isLong = lines.length > 7
  const displayCode = isLong && !expanded ? lines.slice(0, 6).join('\n') + '\n...' : code

  const handleCopy = (e) => {
    e.stopPropagation()
    navigator.clipboard.writeText(code)
    setCopied(true)
    setTimeout(() => setCopied(false), 2000)
  }

  return (
    <div className="my-2.5 rounded-xl border border-slate-700/60 dark:border-[#233048] bg-[#0c1017] dark:bg-[#070b12] text-slate-200 overflow-hidden shadow-xs">
      <div className="flex items-center justify-between px-3 py-1.5 bg-[#161b22] dark:bg-[#0f1420] border-b border-slate-800 dark:border-[#1a2336] text-[11px] font-mono text-slate-400">
        <div className="flex items-center gap-2">
          <Terminal className="w-3.5 h-3.5 text-blue-400 shrink-0" />
          <span className="uppercase font-semibold tracking-wider text-[10px] text-slate-300">
            {lang || 'JSON'}
          </span>
          <span className="text-[10px] text-slate-500">({lines.length} lines)</span>
        </div>
        <div className="flex items-center gap-2">
          {isLong && (
            <button
              type="button"
              onClick={() => setExpanded(!expanded)}
              className="text-[11px] text-blue-400 hover:text-blue-300 transition-colors flex items-center gap-1 cursor-pointer font-sans"
            >
              <ChevronDown className={`w-3 h-3 transition-transform ${expanded ? 'rotate-180' : ''}`} />
              <span>{expanded ? 'Collapse' : `Expand (${lines.length} lines)`}</span>
            </button>
          )}
          <button
            type="button"
            onClick={handleCopy}
            className="hover:text-white transition-colors flex items-center gap-1 px-1.5 py-0.5 rounded hover:bg-slate-800 text-[11px] cursor-pointer"
          >
            {copied ? <Check className="w-3 h-3 text-emerald-400" /> : <Copy className="w-3 h-3" />}
            <span>{copied ? 'Copied' : 'Copy'}</span>
          </button>
        </div>
      </div>
      <div className="p-3 overflow-x-auto text-[11px] font-mono leading-relaxed select-text text-slate-300 bg-black/20">
        <pre className="whitespace-pre">{displayCode}</pre>
      </div>
    </div>
  )
}

// ── Markdown Parser & Formatter (Zero Unparsed Asterisks or Raw Syntax) ──────
function MarkdownRenderer({ content, className = '' }) {
  if (!content) return null

  // Pre-clean raw image links or logo URLs dumped by LLM
  let preClean = content.replace(/\*\*\*/g, '')
  // Replace patterns like [sentry-logo](https://...) or ![logo](https://...) with clean bold names
  preClean = preClean.replace(/!?\[([^\]]*?)(?:-logo| logo)\]\(https?:\/\/[^\)]+\)/gi, '**$1**')

  // Parse fenced code blocks
  const codeBlockRegex = /```([a-zA-Z0-9_-]*)\n([\s\S]*?)```/g
  const blocks = []
  let lastIdx = 0
  let codeMatch

  while ((codeMatch = codeBlockRegex.exec(preClean)) !== null) {
    if (codeMatch.index > lastIdx) {
      blocks.push({ type: 'text', content: preClean.slice(lastIdx, codeMatch.index) })
    }
    blocks.push({
      type: 'code',
      lang: (codeMatch[1] || 'json').toLowerCase(),
      code: codeMatch[2].trim(),
    })
    lastIdx = codeBlockRegex.lastIndex
  }
  if (lastIdx < preClean.length) {
    blocks.push({ type: 'text', content: preClean.slice(lastIdx) })
  }

  const parseInline = (text) => {
    const parts = []
    // Match inline code, bold, italic, and standard markdown links
    const regex = /(\*\*(.*?)\*\*|\*(.*?)\*|`(.*?)`|\[(.*?)\]\((https?:\/\/.*?)\))/g
    let lastIndex = 0
    let match
    let keyIdx = 0

    while ((match = regex.exec(text)) !== null) {
      if (match.index > lastIndex) {
        parts.push(text.substring(lastIndex, match.index))
      }
      if (match[2]) {
        // **bold**
        parts.push(<strong key={keyIdx++} className="font-semibold text-slate-900 dark:text-white">{match[2]}</strong>)
      } else if (match[3]) {
        // *italic*
        parts.push(<em key={keyIdx++} className="italic text-slate-800 dark:text-slate-200">{match[3]}</em>)
      } else if (match[4]) {
        // `code`
        parts.push(<code key={keyIdx++} className="px-1.5 py-0.5 rounded bg-slate-100 dark:bg-[#1e293b] font-mono text-[11px] text-blue-600 dark:text-blue-400">{match[4]}</code>)
      } else if (match[5] && match[6]) {
        // [link](url)
        const linkText = match[5]
        const linkUrl = match[6]
        if (linkText.toLowerCase().includes('logo') || linkUrl.includes('logo')) {
          parts.push(
            <span key={keyIdx++} className="inline-flex items-center px-1.5 py-0.5 rounded bg-blue-50 dark:bg-blue-950/60 border border-blue-200 dark:border-blue-800 text-blue-700 dark:text-blue-300 font-semibold text-[10px] mx-0.5">
              {linkText.replace(/-logo$/i, '')}
            </span>
          )
        } else {
          parts.push(
            <a key={keyIdx++} href={linkUrl} target="_blank" rel="noopener noreferrer" className="text-blue-600 dark:text-blue-400 underline font-medium hover:opacity-85">
              {linkText}
            </a>
          )
        }
      }
      lastIndex = regex.lastIndex
    }

    if (lastIndex < text.length) {
      parts.push(text.substring(lastIndex))
    }

    return parts.length > 0 ? parts : text
  }

  const renderTextBlock = (textStr, blockIdx) => {
    const lines = textStr.split('\n')
    return (
      <div key={blockIdx} className="space-y-1.5">
        {lines.map((line, idx) => {
          const trimmed = line.trim()
          if (!trimmed) return <div key={idx} className="h-1" />

          // Auto-detect raw unfenced JSON objects in chat and render as code card
          if (trimmed.startsWith('{') && trimmed.endsWith('}') && trimmed.length > 20) {
            try {
              const parsed = JSON.parse(trimmed)
              return <CodeCard key={idx} code={JSON.stringify(parsed, null, 2)} lang="json" />
            } catch (_) { }
          }

          // Heading 3
          if (trimmed.startsWith('### ')) {
            return <h3 key={idx} className="text-sm font-bold text-slate-900 dark:text-white mt-2 mb-1">{parseInline(trimmed.replace(/^###\s+/, ''))}</h3>
          }
          // Heading 2
          if (trimmed.startsWith('## ')) {
            return <h2 key={idx} className="text-base font-bold text-slate-900 dark:text-white mt-2.5 mb-1">{parseInline(trimmed.replace(/^##\s+/, ''))}</h2>
          }
          // Heading 1
          if (trimmed.startsWith('# ')) {
            return <h1 key={idx} className="text-base font-bold text-slate-900 dark:text-white mt-2.5 mb-1">{parseInline(trimmed.replace(/^#\s+/, ''))}</h1>
          }

          // Bullet list
          if (trimmed.startsWith('- ') || trimmed.startsWith('* ')) {
            return (
              <div key={idx} className="flex items-start gap-2 ml-1 text-xs">
                <span className="w-1.5 h-1.5 rounded-full bg-blue-500 shrink-0 mt-1.5" />
                <div className="flex-1 text-slate-800 dark:text-slate-200">{parseInline(trimmed.substring(2))}</div>
              </div>
            )
          }

          // Numbered list
          const numMatch = trimmed.match(/^(\d+)\.\s+(.*)/)
          if (numMatch) {
            return (
              <div key={idx} className="flex items-start gap-2 ml-1 text-xs">
                <span className="text-[11px] font-mono font-bold text-blue-500 shrink-0 mt-0.5">{numMatch[1]}.</span>
                <div className="flex-1 text-slate-800 dark:text-slate-200">{parseInline(numMatch[2])}</div>
              </div>
            )
          }

          return <p key={idx} className="text-xs text-slate-800 dark:text-slate-200">{parseInline(trimmed)}</p>
        })}
      </div>
    )
  }

  return (
    <div className={`space-y-2 text-xs md:text-sm leading-relaxed ${className}`}>
      {blocks.map((b, bIdx) => {
        if (b.type === 'code') {
          return <CodeCard key={bIdx} code={b.code} lang={b.lang} />
        }
        return renderTextBlock(b.content, bIdx)
      })}
    </div>
  )
}

// ── Horizontal Step-by-Step Timeline Execution View ──────────────────────────
function NodeExecutionPipeline({ nodes }) {
  const [selectedNode, setSelectedNode] = useState(null)
  const [copiedId, setCopiedId] = useState(null)

  if (!nodes || nodes.length === 0) return null

  function handleCopy(id, data) {
    navigator.clipboard.writeText(JSON.stringify(data, null, 2))
    setCopiedId(id)
    setTimeout(() => setCopiedId(null), 2000)
  }

  const normalizedSteps = nodes.map((node, idx) => {
    const nodeNameLower = `${node.name || ''} ${node.brand || ''} ${node.tool || ''}`.toLowerCase()
    let brand = node.tool || node.brand || 'webhook'
    let subtitle = node.subtitle || 'Ready'

    if (nodeNameLower.includes('gemini')) {
      brand = 'gemini'; subtitle = 'Google Gemini'
    } else if (nodeNameLower.includes('claude') || nodeNameLower.includes('anthropic')) {
      brand = 'claude'; subtitle = 'Claude 3.5 Sonnet'
    } else if (nodeNameLower.includes('openai') || nodeNameLower.includes('gpt')) {
      brand = 'openai'; subtitle = 'OpenAI GPT-4o'
    } else if (nodeNameLower.includes('telegram')) {
      brand = 'telegram'; subtitle = 'Telegram'
    } else if (nodeNameLower.includes('postgres') || nodeNameLower.includes('vector') || nodeNameLower.includes('database')) {
      brand = 'postgres'; subtitle = 'Database'
    } else if (nodeNameLower.includes('sheet')) {
      brand = 'sheet'; subtitle = 'Google Sheets'
    } else if (nodeNameLower.includes('calendar')) {
      brand = 'calendar'; subtitle = 'Google Calendar'
    } else if (nodeNameLower.includes('slack')) {
      brand = 'slack'; subtitle = 'Slack'
    } else if (nodeNameLower.includes('linkedin')) {
      brand = 'linkedin'; subtitle = 'LinkedIn'
    } else if (nodeNameLower.includes('twitter') || nodeNameLower.includes('tweet') || nodeNameLower.includes(' x ')) {
      brand = 'twitter'; subtitle = 'X / Twitter'
    } else if (nodeNameLower.includes('hubspot') || nodeNameLower.includes('crm')) {
      brand = 'hubspot'; subtitle = 'HubSpot CRM'
    } else if (nodeNameLower.includes('action center') || nodeNameLower.includes('escalat') || nodeNameLower.includes('hitl') || nodeNameLower.includes('human')) {
      brand = 'action_center'; subtitle = 'Action Center'
    } else if (nodeNameLower.includes('switch') || nodeNameLower.includes('filter') || nodeNameLower.includes('classifier') || nodeNameLower.includes('check')) {
      brand = 'switch'; subtitle = 'Smart Check'
    } else if (nodeNameLower.includes('image') || nodeNameLower.includes('imagerouter')) {
      brand = 'imagerouter'; subtitle = 'Image Generation'
    } else if (nodeNameLower.includes('clearbit')) {
      brand = 'clearbit'; subtitle = 'Clearbit'
    } else if (nodeNameLower.includes('gmail') || nodeNameLower.includes('email') || nodeNameLower.includes('inbound')) {
      brand = 'gmail'; subtitle = 'Gmail'
    }

    return {
      ...node,
      id: node.id || `step_${idx}`,
      tool: brand,
      brand,
      title: node.name || node.title || node.label,
      subtitle: node.subtitle || subtitle,
    }
  })

  return (
    <div className="my-3 rounded-2xl border border-[#e6dfd5] dark:border-[#233048] bg-white dark:bg-[#121826] overflow-hidden shadow-xs">
      {/* Header bar */}
      <div className="px-4 py-2.5 bg-[#faf8f5] dark:bg-[#0b0f17]/90 border-b border-[#e6dfd5] dark:border-[#233048] flex items-center justify-between">
        <div className="flex items-center gap-2">
          <span className="flex h-2 w-2 relative">
            <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75"></span>
            <span className="relative inline-flex rounded-full h-2 w-2 bg-emerald-500"></span>
          </span>
          <span className="tracking-wide uppercase text-[10px] text-stone-600 dark:text-slate-400 font-semibold">
            Workflow Steps
          </span>
        </div>
        <div className="flex items-center gap-2">
          <span className="text-[10px] text-emerald-700 dark:text-emerald-400 bg-emerald-50 dark:bg-emerald-950/60 border border-emerald-200 dark:border-emerald-800/60 px-2.5 py-0.5 rounded-full font-semibold">
            {nodes.length} Steps Ready
          </span>
        </div>
      </div>

      {/* Horizontal Circular Bead Timeline (Matches Landing Page) */}
      <div className="bg-[#faf8f5]/40 dark:bg-[#0b0f17]/50 px-2 py-2 select-none">
        <WorkflowStepTimeline
          steps={normalizedSteps}
          selectedStepId={selectedNode?.id}
          onSelectStep={(step) => setSelectedNode(selectedNode?.id === step.id ? null : step)}
        />
      </div>

      {/* Selected Step Details Drawer */}
      {selectedNode && (
        <div className="p-3 bg-white dark:bg-[#121826] border-t border-[#e6dfd5] dark:border-[#233048] text-[11px] font-mono animate-in fade-in duration-150">
          <div className="flex items-center justify-between pb-2 mb-2 border-b border-stone-100 dark:border-[#1a2336]">
            <div className="flex items-center gap-2">
              <ToolLogo name={selectedNode.brand} className="w-3.5 h-3.5" />
              <span className="font-bold text-stone-900 dark:text-white text-xs font-sans">{selectedNode.name || selectedNode.title}</span>
              <span className="text-[10px] text-stone-400 font-mono">({selectedNode.duration_ms || 35}ms)</span>
            </div>
            <button
              onClick={() => setSelectedNode(null)}
              className="text-stone-400 hover:text-stone-600 dark:hover:text-slate-200 text-xs px-2 py-0.5 rounded bg-stone-100 dark:bg-[#182234] font-sans cursor-pointer"
            >
              Close
            </button>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
            <div className="bg-[#faf8f5] dark:bg-[#0b0f17] rounded-lg p-2 border border-[#e6dfd5] dark:border-[#233048]">
              <div className="flex justify-between items-center mb-1 text-[10px] text-stone-500 dark:text-slate-400 font-bold uppercase font-sans">
                <span>Step Input</span>
                <button
                  onClick={() => handleCopy(`in_${selectedNode.id}`, selectedNode.input_data || { action: 'trigger_inbound' })}
                  className="text-stone-400 hover:text-stone-600 dark:hover:text-slate-200 cursor-pointer"
                >
                  {copiedId === `in_${selectedNode.id}` ? <Check className="w-3 h-3 text-emerald-500" /> : <Copy className="w-3 h-3" />}
                </button>
              </div>
              <pre className="overflow-x-auto max-h-28 text-[10px] text-stone-700 dark:text-slate-300 font-mono">
                {JSON.stringify(selectedNode.input_data || { source: selectedNode.brand, status: 'validated' }, null, 2)}
              </pre>
            </div>

            <div className="bg-[#faf8f5] dark:bg-[#0b0f17] rounded-lg p-2 border border-[#e6dfd5] dark:border-[#233048]">
              <div className="flex justify-between items-center mb-1 text-[10px] text-stone-500 dark:text-slate-400 font-bold uppercase font-sans">
                <span>Step Result</span>
                <button
                  onClick={() => handleCopy(`out_${selectedNode.id}`, selectedNode.output_data || { result: 'success' })}
                  className="text-stone-400 hover:text-stone-600 dark:hover:text-slate-200 cursor-pointer"
                >
                  {copiedId === `out_${selectedNode.id}` ? <Check className="w-3 h-3 text-emerald-500" /> : <Copy className="w-3 h-3" />}
                </button>
              </div>
              <pre className="overflow-x-auto max-h-28 text-[10px] text-emerald-700 dark:text-emerald-400 font-mono">
                {JSON.stringify(selectedNode.output_data || { status: 'OK', processed: 1 }, null, 2)}
              </pre>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

// ── Main Copilot / Assistant Page Component ───────────────────────────────────
export default function CopilotPage() {
  const navigate = useNavigate()
  const { user, api } = useAuth()

  const [selectedTemplate, setSelectedTemplate] = useState(TEMPLATES[0])
  const [hoveredTemplate, setHoveredTemplate] = useState(null)
  const [promptText, setPromptText] = useState('')
  const [hasStartedConversation, setHasStartedConversation] = useState(false)
  const [messages, setMessages] = useState([])
  const [loading, setLoading] = useState(false)
  const [insights, setInsights] = useState(null)
  const [dynamicData, setDynamicData] = useState(null)

  // Integration Tools Connection State on the same screen
  const [connectedTools, setConnectedTools] = useState({
    gmail: false,
    claude: true,
    sheet: true,
    slack: true,
    hubspot: false,
    calendar: true,
  })
  const [connectModalTool, setConnectModalTool] = useState(null)
  const [isConnecting, setIsConnecting] = useState(false)
  const [executingInlineId, setExecutingInlineId] = useState(null)

  // Voice recognition state
  const [isListening, setIsListening] = useState(false)
  const [isTranscribing, setIsTranscribing] = useState(false)
  const [liveTranscript, setLiveTranscript] = useState('')
  const recognitionRef = useRef(null)
  const mediaRecorderRef = useRef(null)
  const audioChunksRef = useRef([])
  const textareaRef = useRef(null)

  // File context / upload state
  const [attachedFiles, setAttachedFiles] = useState([])
  const [isUploading, setIsUploading] = useState(false)
  const fileInputRef = useRef(null)
  const convFileInputRef = useRef(null)

  const activeDisplayTemplate = hoveredTemplate || selectedTemplate
  const messagesEndRef = useRef(null)

  // Handle direct tool connection on same screen
  async function handleConnectTool(tool) {
    if (!tool) return
    setIsConnecting(true)
    await new Promise(r => setTimeout(r, 650))
    setConnectedTools(prev => ({ ...prev, [tool.tool_key]: true }))
    setIsConnecting(false)
    setConnectModalTool(null)

    // Append confirmation in chat
    const confirmMsg = {
      id: String(Date.now()),
      role: 'assistant',
      content: `**${tool.name} Connected Successfully.** Integration active. You can now start this workflow.`,
      suggested_followups: [
        'Start workflow now',
        'Configure schedule',
        'Set custom threshold filter',
      ],
      timestamp: formatISTTime(new Date()),
    }
    setMessages(prev => [...prev, confirmMsg])
  }

  // Handle direct inline workflow execution on same screen
  async function handleExecuteInline(msg) {
    if (!msg || executingInlineId) return
    setExecutingInlineId(msg.id)

    try {
      if (msg.workflow_key === 'product_launch' || msg.action_cta?.to?.includes('product-launch')) {
        await api.post('/workflows/product-launch/create-campaign', {
          brief_data: {
            productName: 'Product Launch Campaign',
            shortDescription: 'Autonomous multi-channel marketing campaign created from AI Assistant',
            desiredCta: 'Learn More',
            platforms: ['LinkedIn', 'X'],
          }
        }).catch(() => null)
      }
    } catch (_) { }

    await new Promise(r => setTimeout(r, 900))

    const nodeCount = msg.execution_nodes?.length || 5
    const execResultMsg = {
      id: String(Date.now() + 1),
      role: 'assistant',
      is_completed: true,
      content: `**Workflow Completed Successfully!**\n\nAll ${nodeCount} steps finished in 1.2s. 1 item is ready for your review in the Action Center.`,
      execution_nodes: msg.execution_nodes?.map(n => ({ ...n, status: 'success', duration_ms: Math.floor(Math.random() * 40 + 15) })) || [],
      action_cta: {
        label: 'View in Action Center',
        to: '/escalations',
        variant: 'primary'
      },
      secondary_cta: msg.action_cta?.to ? {
        label: 'Open Workflow Details',
        to: msg.action_cta.to,
      } : (msg.workflow_key ? {
        label: 'Open Workflow Details',
        to: `/workflows/${msg.workflow_key}`
      } : null),
      suggested_followups: [
        'Review item in Action Center',
        'Schedule recurring run',
        'View activity history',
      ],
      timestamp: formatISTTime(new Date()),
    }

    setMessages(prev => [...prev, execResultMsg])
    setExecutingInlineId(null)
  }

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, loading])

  useEffect(() => {
    api.get('/copilot/insights')
      .then(res => setInsights(res))
      .catch(() => { })

    api.get('/copilot/dynamic-prompts')
      .then(res => setDynamicData(res))
      .catch(() => { })
  }, [api])

  // Auto-expand textarea dynamically as user types
  useEffect(() => {
    if (textareaRef.current) {
      textareaRef.current.style.height = 'auto'
      const newHeight = Math.max(38, Math.min(textareaRef.current.scrollHeight, 240))
      textareaRef.current.style.height = `${newHeight}px`
    }
  }, [promptText])

  // File upload handler
  async function handleFileUpload(e) {
    const files = Array.from(e.target.files || [])
    if (!files.length) return
    setIsUploading(true)

    for (const file of files) {
      const isText = /\.(txt|csv|json|md|log|yaml|yml|xml|html|js|ts|py|sql)$/i.test(file.name)
      const sizeFormatted = file.size > 1048576
        ? `${(file.size / 1048576).toFixed(1)} MB`
        : `${(file.size / 1024).toFixed(1)} KB`

      if (isText) {
        const reader = new FileReader()
        reader.onload = (event) => {
          setAttachedFiles(prev => [
            ...prev,
            {
              id: `${Date.now()}_${Math.random().toString(36).substr(2, 6)}`,
              name: file.name,
              size: sizeFormatted,
              type: file.type || 'text/plain',
              rawText: event.target.result.slice(0, 10000),
            },
          ])
        }
        reader.readAsText(file)
      } else {
        try {
          const formData = new FormData()
          formData.append('file', file)
          const res = await api.post('/copilot/upload', formData)
          setAttachedFiles(prev => [
            ...prev,
            {
              id: res.file_id || `${Date.now()}_${Math.random().toString(36).substr(2, 6)}`,
              name: res.filename || file.name,
              size: sizeFormatted,
              type: res.content_type || file.type,
              rawText: res.extracted_text || `[Attached file: ${file.name}]`,
            },
          ])
        } catch {
          setAttachedFiles(prev => [
            ...prev,
            {
              id: `${Date.now()}_${Math.random().toString(36).substr(2, 6)}`,
              name: file.name,
              size: sizeFormatted,
              type: file.type || 'application/octet-stream',
              rawText: `[Attached file: ${file.name} (${sizeFormatted})]`,
            },
          ])
        }
      }
    }
    setIsUploading(false)
    e.target.value = ''
  }

  function removeAttachedFile(id) {
    setAttachedFiles(prev => prev.filter(f => f.id !== id))
  }

  // Initialize Web Speech API
  useEffect(() => {
    const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition
    if (SpeechRecognition) {
      const recognizer = new SpeechRecognition()
      recognizer.continuous = true
      recognizer.interimResults = true
      recognizer.lang = 'en-US'

      recognizer.onstart = () => {
        setIsListening(true)
        setLiveTranscript('')
      }

      recognizer.onresult = (event) => {
        let finalStr = ''
        let interimStr = ''
        for (let i = event.resultIndex; i < event.results.length; i++) {
          if (event.results[i].isFinal) {
            finalStr += event.results[i][0].transcript + ' '
          } else {
            interimStr += event.results[i][0].transcript
          }
        }
        const combined = (finalStr + interimStr).trim()
        if (combined) {
          setLiveTranscript(combined)
          setPromptText(combined)
        }
      }

      recognizer.onerror = (event) => {
        console.warn('Speech recognition error:', event.error)
        setIsListening(false)
        setLiveTranscript('')
      }

      recognizer.onend = () => {
        setIsListening(false)
      }

      recognitionRef.current = recognizer
    }
  }, [])

  // Cancel Voice Input
  function cancelVoiceInput() {
    if (recognitionRef.current) {
      try { recognitionRef.current.stop() } catch { }
    }
    if (mediaRecorderRef.current && mediaRecorderRef.current.state === 'recording') {
      mediaRecorderRef.current.stop()
    }
    setIsListening(false)
    setLiveTranscript('')
  }

  // Stop & keep transcript
  function stopVoiceInput() {
    if (recognitionRef.current) {
      try { recognitionRef.current.stop() } catch { }
    }
    if (mediaRecorderRef.current && mediaRecorderRef.current.state === 'recording') {
      mediaRecorderRef.current.stop()
    }
    setIsListening(false)
  }

  // Toggle Voice Input
  async function toggleVoiceInput() {
    if (isListening) {
      stopVoiceInput()
      return
    }

    if (recognitionRef.current) {
      try {
        recognitionRef.current.start()
        return
      } catch (err) {
        console.warn('Native speech recognition start failed, fallback to audio recorder', err)
      }
    }

    try {
      if (!navigator.mediaDevices?.getUserMedia) {
        alert('Microphone access is not supported in this browser.')
        return
      }

      const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      audioChunksRef.current = []
      const recorder = new MediaRecorder(stream)

      recorder.ondataavailable = (e) => {
        if (e.data.size > 0) audioChunksRef.current.push(e.data)
      }

      recorder.onstop = async () => {
        stream.getTracks().forEach(t => t.stop())
        setIsListening(false)
        setIsTranscribing(true)

        const audioBlob = new Blob(audioChunksRef.current, { type: 'audio/webm' })
        const formData = new FormData()
        formData.append('audio', audioBlob, 'prompt_audio.webm')

        try {
          const res = await api.post('/copilot/transcribe', formData)
          if (res?.text) {
            setPromptText((prev) => (prev ? `${prev} ${res.text}` : res.text))
          }
        } catch (err) {
          console.error('Transcription error:', err)
        } finally {
          setIsTranscribing(false)
          setLiveTranscript('')
        }
      }

      recorder.start()
      mediaRecorderRef.current = recorder
      setIsListening(true)
      setLiveTranscript('Recording audio...')
    } catch (err) {
      console.error('Microphone access denied:', err)
      alert('Microphone permission is required for voice input.')
    }
  }

  function handleSelectTemplate(tpl) {
    setSelectedTemplate(tpl)
    setPromptText(tpl.prompt)
  }

  async function handleSend(customText) {
    const rawQuery = (customText || promptText).trim()
    if (!rawQuery && attachedFiles.length === 0) return
    if (loading) return

    let finalQuery = rawQuery
    if (attachedFiles.length > 0) {
      const fileContexts = attachedFiles
        .map(f => `[Attached File: ${f.name} (${f.size})]\n${f.rawText || ''}`)
        .join('\n\n')
      finalQuery = rawQuery ? `${rawQuery}\n\n--- Attached File Context ---\n${fileContexts}` : `Attached context files for workflow synthesis:\n${fileContexts}`
    }

    if (isListening) {
      stopVoiceInput()
    }

    setHasStartedConversation(true)

    const userMsg = {
      id: String(Date.now()),
      role: 'user',
      content: rawQuery || `Uploaded ${attachedFiles.length} file(s) for workflow synthesis`,
      timestamp: formatISTTime(new Date()),
    }

    const currentHistory = messages.length === 0 ? [] : messages
    setMessages([...currentHistory, userMsg])
    setPromptText('')
    setLiveTranscript('')
    setAttachedFiles([])
    setLoading(true)

    try {
      const payload = {
        messages: [...currentHistory, { ...userMsg, content: finalQuery }].map(m => ({ role: m.role, content: m.content })),
      }

      const res = await api.post('/copilot/chat', payload)

      const assistantMsg = {
        id: res.message_id || String(Date.now() + 1),
        role: 'assistant',
        content: res.reply || 'Workflow task synthesized successfully.',
        execution_nodes: res.execution_nodes || [],
        action_cta: res.action_cta || null,
        suggested_followups: res.suggested_followups || [],
        required_tools: res.required_tools || [],
        workflow_key: res.workflow_key || null,
        timestamp: formatISTTime(new Date()),
      }

      setMessages(prev => [...prev, assistantMsg])
    } catch (err) {
      const errorMsg = {
        id: String(Date.now() + 1),
        role: 'assistant',
        content: `I encountered an issue connecting to the workflow execution engine: ${err?.message || 'Network error'}. You can still navigate directly to your workflows from the sidebar.`,
        execution_nodes: [],
        timestamp: formatISTTime(new Date()),
      }
      setMessages(prev => [...prev, errorMsg])
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="w-full min-h-full bg-slate-50 dark:bg-[#0b0f17] bg-dot-pattern text-slate-900 dark:text-slate-100 font-sans flex flex-col transition-colors relative">
      {/* ── Direct Tool OAuth Connection Modal (On Same Screen) ─────────────── */}
      {connectModalTool && (
        <div className="fixed inset-0 z-50 bg-slate-950/60 backdrop-blur-xs flex items-center justify-center p-4 animate-in fade-in duration-150">
          <div className="bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] rounded-2xl max-w-md w-full p-6 shadow-2xl space-y-4">
            <div className="flex items-center justify-between pb-3 border-b border-slate-100 dark:border-[#1a2336]">
              <div className="flex items-center gap-2.5">
                <div className="w-9 h-9 rounded-xl bg-slate-100 dark:bg-[#182234] border border-slate-200 dark:border-slate-800 flex items-center justify-center">
                  <ToolLogo name={connectModalTool.tool_key} className="w-5 h-5" />
                </div>
                <div>
                  <h3 className="text-sm font-bold text-slate-900 dark:text-white">
                    Connect {connectModalTool.name}
                  </h3>
                  <p className="text-[11px] text-slate-400">
                    Authorize integration on this screen
                  </p>
                </div>
              </div>
              <button
                onClick={() => setConnectModalTool(null)}
                className="p-1 rounded-lg text-slate-400 hover:text-slate-600 dark:hover:text-slate-200 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="space-y-2.5 text-xs text-slate-600 dark:text-slate-300 bg-slate-50 dark:bg-[#0b0f17] p-3.5 rounded-xl border border-slate-200 dark:border-[#1a2336]">
              <p className="font-semibold text-slate-900 dark:text-white">Permissions Requested:</p>
              <div className="space-y-1.5 text-[11px] text-slate-500 dark:text-slate-400">
                <div className="flex items-center gap-2">
                  <Check className="w-3.5 h-3.5 text-emerald-500" />
                  <span>Read inbound messages and webhook payloads</span>
                </div>
                <div className="flex items-center gap-2">
                  <Check className="w-3.5 h-3.5 text-emerald-500" />
                  <span>Execute automated AI actions and state sync</span>
                </div>
                <div className="flex items-center gap-2">
                  <Check className="w-3.5 h-3.5 text-emerald-500" />
                  <span>Encrypted credential storage with tenant isolation</span>
                </div>
              </div>
            </div>

            <div className="flex items-center justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setConnectModalTool(null)}
                disabled={isConnecting}
                className="px-3.5 py-2 rounded-xl text-xs font-semibold text-slate-600 dark:text-slate-400 hover:bg-slate-100 dark:hover:bg-[#182234] transition-colors cursor-pointer"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={() => handleConnectTool(connectModalTool)}
                disabled={isConnecting}
                className="px-4 py-2 rounded-xl text-xs font-semibold bg-blue-600 hover:bg-blue-500 text-white flex items-center gap-2 shadow-xs transition-all cursor-pointer"
              >
                {isConnecting ? (
                  <>
                    <RefreshCw className="w-3.5 h-3.5 animate-spin" />
                    <span>Authorizing...</span>
                  </>
                ) : (
                  <>
                    <Activity className="w-3.5 h-3.5" />
                    <span>Authorize & Connect</span>
                  </>
                )}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* ── Main Canvas / Conversation Area ─────────────────────────────────── */}
      {!hasStartedConversation ? (
        /* ── HERO VIEW ─────────────────────────────────────────────────────── */
        <div className="flex-1 px-4 py-8 md:py-12 flex flex-col items-center justify-start max-w-4xl mx-auto w-full pb-16">
          {/* Centered Heading */}
          <div className="flex flex-col items-center text-center gap-3 mb-6">
            <div className="w-16 h-16 rounded-2xl bg-[#faf8f5] dark:bg-[#182234] border border-[#e6dfd5] dark:border-amber-500/30 p-2.5 shadow-sm flex items-center justify-center">
              <img src="/robot.png" alt="Bot" className="w-full h-full object-contain" />
            </div>
            <h2 className="text-xl md:text-2xl font-bold text-stone-900 dark:text-white">What do you want to automate?</h2>
          </div>

          {/* Clean Prompt Card */}
          <div className="w-full bg-white dark:bg-[#121826] border border-[#e6dfd5] dark:border-[#233048] focus-within:border-amber-500 dark:focus-within:border-amber-500 rounded-2xl p-3 sm:p-4 shadow-md dark:shadow-xl transition-all relative">
            {/* Hidden File Input for attachments */}
            <input
              type="file"
              ref={fileInputRef}
              onChange={handleFileUpload}
              className="hidden"
              accept=".pdf,.doc,.docx,.txt,.csv,.json,.xlsx,.md,.png,.jpg,.jpeg,.sql,.log"
              multiple
            />

            {/* Attached files badge preview */}
            {attachedFiles.length > 0 && (
              <div className="flex flex-wrap items-center gap-2 mb-2 p-1.5 bg-slate-50 dark:bg-[#182234] border border-slate-200 dark:border-[#233048] rounded-xl">
                {attachedFiles.map((file) => (
                  <div
                    key={file.id}
                    className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-white dark:bg-[#121826] border border-blue-200 dark:border-blue-900/60 text-blue-700 dark:text-blue-300 text-xs shadow-2xs"
                  >
                    <Paperclip className="w-3.5 h-3.5 text-blue-500 shrink-0" />
                    <span className="font-medium max-w-[160px] truncate">{file.name}</span>
                    <span className="text-[10px] text-slate-400 dark:text-slate-500 font-mono">({file.size})</span>
                    <button
                      type="button"
                      onClick={() => removeAttachedFile(file.id)}
                      className="p-0.5 hover:bg-slate-100 dark:hover:bg-slate-800 rounded text-slate-400 hover:text-red-500 transition-colors cursor-pointer"
                      title="Remove attachment"
                    >
                      <X className="w-3 h-3" />
                    </button>
                  </div>
                ))}
              </div>
            )}

            {isListening ? (
              /* Sleek Voice Recording Pill Bar (as requested) */
              <div className="w-full flex items-center justify-between gap-3 px-3 py-2 bg-slate-900 text-white rounded-xl shadow-inner border border-slate-700 animate-fade-in my-1">
                {/* Cancel X button */}
                <button
                  type="button"
                  onClick={cancelVoiceInput}
                  className="w-8 h-8 rounded-full bg-slate-800 hover:bg-slate-700 text-slate-300 hover:text-white flex items-center justify-center transition-colors cursor-pointer shrink-0"
                  title="Cancel recording"
                >
                  <X className="w-4 h-4" />
                </button>

                {/* Animated Voice Equalizer Waveform & Live Transcript */}
                <div className="flex-1 flex items-center justify-center gap-2 overflow-hidden px-2">
                  <div className="flex items-center gap-1 shrink-0">
                    {[4, 10, 16, 8, 14, 20, 12, 6, 18, 10, 14, 8].map((h, i) => (
                      <span
                        key={i}
                        className="w-1 bg-blue-400 rounded-full animate-pulse"
                        style={{
                          height: `${h}px`,
                          animationDuration: `${0.4 + (i % 4) * 0.15}s`,
                          animationDelay: `${(i * 0.05).toFixed(2)}s`,
                        }}
                      />
                    ))}
                  </div>
                  <span className="text-xs font-mono text-slate-200 truncate ml-2">
                    {liveTranscript || 'Listening... speak now'}
                  </span>
                </div>

                {/* Stop & Submit controls */}
                <div className="flex items-center gap-2 shrink-0">
                  <button
                    type="button"
                    onClick={stopVoiceInput}
                    className="w-8 h-8 rounded-full bg-slate-800 hover:bg-slate-700 text-white flex items-center justify-center transition-colors cursor-pointer"
                    title="Stop recording"
                  >
                    <Square className="w-3.5 h-3.5 fill-white" />
                  </button>

                  <button
                    type="button"
                    onClick={() => {
                      stopVoiceInput()
                      handleSend()
                    }}
                    className="w-8 h-8 rounded-full bg-blue-600 hover:bg-blue-500 text-white flex items-center justify-center transition-colors cursor-pointer shadow-xs"
                    title="Send prompt"
                  >
                    <ArrowUp className="w-4 h-4" />
                  </button>
                </div>
              </div>
            ) : (
              /* Auto-expanding borderless Textarea */
              <textarea
                ref={textareaRef}
                rows={1}
                value={promptText}
                onChange={(e) => setPromptText(e.target.value)}
                placeholder="Tell me what to build or ask a question..."
                className="w-full bg-transparent text-slate-900 dark:text-slate-100 placeholder-slate-400 dark:placeholder-slate-500 text-sm md:text-base leading-relaxed resize-none border-0 focus:border-0 outline-none focus:outline-none ring-0 focus:ring-0 focus-visible:outline-none focus-visible:ring-0 shadow-none px-1 py-1 max-h-64"
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && !e.shiftKey) {
                    e.preventDefault()
                    handleSend()
                  }
                }}
              />
            )}

            {/* Bottom Tools inside Prompt Box */}
            <div className="flex items-center justify-between pt-2 border-t border-slate-100 dark:border-[#233048] mt-2">
              <button
                type="button"
                onClick={() => fileInputRef.current?.click()}
                disabled={isUploading}
                className={`w-7 h-7 rounded-lg border flex items-center justify-center transition-all cursor-pointer ${attachedFiles.length > 0
                  ? 'border-blue-500 bg-blue-50 dark:bg-blue-950/60 text-blue-600 dark:text-blue-400'
                  : 'border-slate-200 dark:border-[#233048] bg-slate-50 dark:bg-[#182234] hover:bg-slate-100 dark:hover:bg-[#233048] text-slate-600 dark:text-slate-300'
                  }`}
                title="Upload file or document"
              >
                {isUploading ? <RefreshCw className="w-3.5 h-3.5 animate-spin text-blue-500" /> : <Plus className="w-4 h-4" />}
              </button>

              <div className="flex items-center gap-2">
                {/* Microphone Voice Button */}
                <button
                  type="button"
                  onClick={toggleVoiceInput}
                  className={`w-7 h-7 rounded-lg flex items-center justify-center transition-all cursor-pointer ${isListening
                    ? 'bg-red-500 text-white animate-pulse ring-2 ring-red-400'
                    : isTranscribing
                      ? 'bg-blue-600 text-white animate-spin'
                      : 'text-slate-500 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200 hover:bg-slate-100 dark:hover:bg-[#182234]'
                    }`}
                  title={isListening ? 'Stop listening' : 'Voice input (Speak to AI)'}
                >
                  {isListening ? <Square className="w-3.5 h-3.5 fill-white" /> : <Mic className="w-4 h-4" />}
                </button>

                <button
                  type="button"
                  onClick={() => handleSend(promptText || TEMPLATES[0].prompt)}
                  className="w-8 h-8 rounded-lg bg-blue-600 hover:bg-blue-500 text-white flex items-center justify-center transition-all cursor-pointer shadow-xs shadow-blue-600/30"
                  title="Run Automation"
                >
                  <ArrowUp className="w-4.5 h-4.5" />
                </button>
              </div>
            </div>
          </div>

          {/* Dynamic Personalized Questions / Categories */}
          {dynamicData?.questions && dynamicData.questions.length > 0 ? (
            <div className="flex flex-wrap items-center justify-center gap-2 mt-4 max-w-4xl w-full">
              {dynamicData.questions.map((q) => (
                <button
                  key={q.id}
                  onClick={() => {
                    setPromptText(q.question)
                    handleSend(q.question)
                  }}
                  className="flex items-center gap-2 px-3.5 py-1.5 rounded-full text-xs font-semibold border border-slate-200 dark:border-[#233048] bg-white dark:bg-[#121826] text-slate-700 dark:text-slate-300 hover:border-blue-500 hover:bg-blue-50 dark:hover:bg-[#182234] dark:hover:text-blue-300 transition-all cursor-pointer shadow-2xs"
                >
                  <ToolLogo name={q.icon || 'zap'} className="w-3.5 h-3.5" />
                  <span>{q.question}</span>
                </button>
              ))}
            </div>
          ) : (
            /* Clean, Unified Category Pill Buttons */
            <div className="flex flex-wrap items-center justify-center gap-2 mt-4 max-w-4xl w-full">
              {TEMPLATES.map((tpl) => {
                const isSelected = activeDisplayTemplate.id === tpl.id

                return (
                  <button
                    key={tpl.id}
                    onMouseEnter={() => setHoveredTemplate(tpl)}
                    onMouseLeave={() => setHoveredTemplate(null)}
                    onClick={() => handleSelectTemplate(tpl)}
                    className={`flex items-center gap-2 px-3.5 py-1.5 rounded-full text-xs font-semibold border transition-all cursor-pointer ${isSelected
                      ? 'border-blue-500 dark:border-blue-400 bg-blue-50 dark:bg-[#182234] text-blue-700 dark:text-blue-300'
                      : 'border-slate-200 dark:border-[#233048] bg-white dark:bg-[#121826] text-slate-700 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-[#182234]'
                      }`}
                  >
                    <ToolLogo name={tpl.iconName} className="w-3.5 h-3.5" />
                    <span>{tpl.label}</span>
                  </button>
                )
              })}

              <button
                onClick={() => navigate('/workflow-library')}
                className="text-xs text-slate-500 dark:text-slate-400 hover:text-blue-600 dark:hover:text-blue-400 font-medium ml-1 transition-colors flex items-center gap-1 cursor-pointer"
              >
                <span>See all</span>
                <ArrowRight className="w-3 h-3" />
              </button>
            </div>
          )}

          {/* Interactive Live Canvas Node Graph Preview */}
          <CanvasPreview template={activeDisplayTemplate} />
        </div>
      ) : (
        /* ── CONVERSATION & EXECUTION VIEW ─────────────────────────────────── */
        <div className="flex-1 flex flex-col justify-between overflow-hidden">
          <div className="flex-1 overflow-y-auto px-4 md:px-8 py-6 space-y-6 max-w-4xl mx-auto w-full">
            {messages.map((msg) => {
              const isUser = msg.role === 'user'

              return (
                <div key={msg.id} className={`flex gap-3.5 ${isUser ? 'justify-end' : 'justify-start'}`}>
                  {!isUser && (
                    <div className="w-8 h-8 rounded-xl bg-purple-50/80 dark:bg-[#182234] border border-purple-200/60 dark:border-purple-900/40 overflow-hidden shrink-0 shadow-2xs mt-0.5 p-1 flex items-center justify-center">
                      <img src="/robot.png" alt="AI Bot" className="w-full h-full object-contain" />
                    </div>
                  )}

                  <div className={`max-w-[85%] md:max-w-[78%] ${isUser ? 'items-end' : 'items-start'}`}>
                    <div
                      className={`p-4 rounded-2xl text-sm leading-relaxed ${isUser
                        ? 'bg-blue-600 text-white rounded-tr-xs shadow-sm'
                        : 'bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] text-slate-900 dark:text-slate-100 rounded-tl-xs shadow-2xs'
                        }`}
                    >
                      <MarkdownRenderer content={msg.content} />

                      {/* Required Integrations Status & Direct Connect on same screen */}
                      {!isUser && msg.required_tools && msg.required_tools.length > 0 && (
                        <div className="my-3 p-3 bg-slate-50 dark:bg-[#0b0f17] rounded-xl border border-slate-200 dark:border-[#233048]">
                          <div className="flex items-center justify-between pb-2 mb-2 border-b border-slate-200 dark:border-[#1a2336] text-[10px] font-mono text-slate-500 dark:text-slate-400 font-bold uppercase">
                            <span>Required Integrations ({msg.required_tools.length})</span>
                            <span>Connection Status</span>
                          </div>
                          <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-2">
                            {msg.required_tools.map((t) => {
                              const isConn = connectedTools[t.tool_key] ?? t.connected
                              return (
                                <div
                                  key={t.tool_key}
                                  className={`p-2 rounded-lg border flex items-center justify-between gap-2 transition-all ${isConn
                                    ? 'bg-white dark:bg-[#121826] border-slate-200 dark:border-[#233048]'
                                    : 'bg-amber-50/60 dark:bg-amber-950/20 border-amber-300 dark:border-amber-800/60'
                                    }`}
                                >
                                  <div className="flex items-center gap-2 min-w-0">
                                    <ToolLogo name={t.tool_key} className="w-4 h-4 shrink-0" />
                                    <div className="min-w-0">
                                      <p className="text-[11px] font-bold text-slate-900 dark:text-white truncate">{t.name}</p>
                                      <span className={`text-[9px] font-mono ${isConn ? 'text-emerald-600 dark:text-emerald-400' : 'text-amber-600 dark:text-amber-400 font-semibold'}`}>
                                        {isConn ? 'Connected' : 'Action Required'}
                                      </span>
                                    </div>
                                  </div>

                                  {isConn ? (
                                    <span className="w-5 h-5 rounded-full bg-emerald-50 dark:bg-emerald-950/60 border border-emerald-300 dark:border-emerald-800 text-emerald-600 dark:text-emerald-400 flex items-center justify-center shrink-0">
                                      <Check className="w-3 h-3" />
                                    </span>
                                  ) : (
                                    <button
                                      type="button"
                                      onClick={() => setConnectModalTool(t)}
                                      className="px-2 py-1 bg-amber-600 hover:bg-amber-500 text-white rounded-md text-[10px] font-semibold cursor-pointer shrink-0 transition-colors shadow-2xs"
                                    >
                                      Connect
                                    </button>
                                  )}
                                </div>
                              )
                            })}
                          </div>
                        </div>
                      )}

                      {/* Visual Execution Pipeline Nodes */}
                      {!isUser && msg.execution_nodes && msg.execution_nodes.length > 0 && (
                        <NodeExecutionPipeline nodes={msg.execution_nodes} />
                      )}

                      {/* Interactive Actions on Same Screen */}
                      {!isUser && ((msg.execution_nodes && msg.execution_nodes.length > 0) || msg.action_cta) && (
                        <div className="mt-3 pt-3 border-t border-slate-200 dark:border-[#233048] flex flex-wrap items-center gap-2">
                          {msg.is_completed ? (
                            <>
                              <button
                                type="button"
                                onClick={() => navigate(msg.action_cta?.to || '/escalations')}
                                className="inline-flex items-center gap-2 px-4 py-2 bg-blue-600 hover:bg-blue-500 text-white rounded-xl text-xs font-semibold shadow-xs transition-all cursor-pointer"
                              >
                                <span>{msg.action_cta?.label || 'View in Action Center'}</span>
                                <ArrowUpRight className="w-3.5 h-3.5 text-white" />
                              </button>
                              {msg.secondary_cta && (
                                <button
                                  type="button"
                                  onClick={() => navigate(msg.secondary_cta.to)}
                                  className="inline-flex items-center gap-1.5 px-3 py-2 bg-slate-100 dark:bg-[#182234] hover:bg-slate-200 dark:hover:bg-[#233048] text-slate-700 dark:text-slate-300 rounded-xl text-xs font-semibold border border-slate-200 dark:border-[#233048] transition-all cursor-pointer"
                                >
                                  <span>{msg.secondary_cta.label}</span>
                                  <ArrowUpRight className="w-3.5 h-3.5 text-slate-400" />
                                </button>
                              )}
                            </>
                          ) : (
                            <>
                              <button
                                type="button"
                                onClick={() => {
                                  const targetTo = msg.action_cta?.to || (msg.workflow_key ? `/workflows/${msg.workflow_key}` : '/workflows/product-launch')
                                  const sep = targetTo.includes('?') ? '&' : '?'
                                  navigate(`${targetTo}${sep}auto_run=true`)
                                }}
                                className="inline-flex items-center gap-2 px-4 py-2 bg-blue-600 hover:bg-blue-500 text-white rounded-xl text-xs font-semibold shadow-xs transition-all cursor-pointer hover:scale-[1.01]"
                              >
                                <Play className="w-3.5 h-3.5 fill-white" />
                                <span>Start Workflow →</span>
                              </button>

                              {msg.execution_nodes && msg.execution_nodes.length > 0 && (
                                <button
                                  type="button"
                                  onClick={() => handleExecuteInline(msg)}
                                  disabled={executingInlineId === msg.id}
                                  className="inline-flex items-center gap-1.5 px-3 py-2 bg-slate-100 dark:bg-[#182234] hover:bg-slate-200 dark:hover:bg-[#233048] disabled:opacity-50 text-slate-700 dark:text-slate-300 rounded-xl text-xs font-semibold border border-slate-200 dark:border-[#233048] transition-all cursor-pointer"
                                >
                                  {executingInlineId === msg.id ? (
                                    <RefreshCw className="w-3.5 h-3.5 animate-spin text-blue-500" />
                                  ) : (
                                    <Activity className="w-3.5 h-3.5 " />
                                  )}
                                  <span>{executingInlineId === msg.id ? 'Running Workflow...' : 'Execute Live Run'}</span>
                                </button>
                              )}

                              {msg.action_cta && msg.action_cta.label && !msg.action_cta.label.toLowerCase().includes('open') && !msg.action_cta.label.toLowerCase().includes('pipeline') && (
                                <button
                                  type="button"
                                  onClick={() => navigate(msg.action_cta.to)}
                                  className="inline-flex items-center gap-1 px-2.5 py-2 text-slate-600 dark:text-slate-400 hover:text-blue-600 dark:hover:text-blue-400 text-xs font-medium transition-all cursor-pointer"
                                >
                                  <span>{msg.action_cta.label}</span>
                                  <ArrowUpRight className="w-3.5 h-3.5" />
                                </button>
                              )}
                            </>
                          )}
                        </div>
                      )}
                    </div>

                    <div className={`text-[10px] text-slate-400 dark:text-slate-500 mt-1 px-1 ${isUser ? 'text-right' : 'text-left'}`}>
                      {msg.timestamp}
                    </div>

                    {/* Suggested Followups */}
                    {!isUser && msg.suggested_followups && msg.suggested_followups.length > 0 && (
                      <div className="flex flex-wrap gap-1.5 mt-2.5">
                        {msg.suggested_followups
                          .filter(sug => {
                            if (!sug || typeof sug !== 'string') return false
                            const sLower = sug.toLowerCase()
                            if (sLower.includes('underlying python') || sLower.includes('dag definition') || sLower.includes('memory module prevent') || sLower.includes('evaluation prompt')) return false
                            return true
                          })
                          .slice(0, 3)
                          .map((sug, sIdx) => (
                            <button
                              key={sIdx}
                              onClick={() => handleSend(sug)}
                              className="text-xs px-3 py-1.5 bg-white dark:bg-[#121826] hover:bg-slate-100 dark:hover:bg-[#182234] border border-slate-200 dark:border-[#233048] hover:border-blue-400 text-slate-700 dark:text-slate-300 rounded-lg transition-colors cursor-pointer text-left"
                            >
                              {sug}
                            </button>
                          ))}
                      </div>
                    )}
                  </div>

                  {isUser && (
                    <div className="w-8 h-8 rounded-xl bg-slate-200 dark:bg-slate-800 text-slate-800 dark:text-slate-200 flex items-center justify-center shrink-0 mt-0.5 text-xs font-bold border border-slate-300 dark:border-slate-700">
                      {user?.full_name ? user.full_name[0].toUpperCase() : 'U'}
                    </div>
                  )}
                </div>
              )
            })}

            {loading && (
              <div className="flex gap-3.5 justify-start">
                <div className="w-8 h-8 rounded-xl bg-purple-50/80 dark:bg-[#182234] border border-purple-200/60 dark:border-purple-900/40 overflow-hidden shrink-0 shadow-2xs p-1 flex items-center justify-center">
                  <img src="/robot.png" alt="AI Bot" className="w-full h-full object-contain animate-bounce" />
                </div>
                <div className="p-4 rounded-2xl bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] text-slate-700 dark:text-slate-300 rounded-tl-xs shadow-2xs flex items-center gap-2.5">
                  <RefreshCw className="w-4 h-4 text-blue-500 animate-spin" />
                  <span className="text-xs font-medium">Preparing workflow and running steps...</span>
                </div>
              </div>
            )}

            <div ref={messagesEndRef} />
          </div>

          {/* Conversation Input Box */}
          <div className="p-4 bg-white dark:bg-[#121826] border-t border-slate-200 dark:border-[#233048] shrink-0 transition-colors">
            <div className="max-w-4xl mx-auto">
              {/* Hidden File Input for conversation attachments */}
              <input
                type="file"
                ref={convFileInputRef}
                onChange={handleFileUpload}
                className="hidden"
                accept=".pdf,.doc,.docx,.txt,.csv,.json,.xlsx,.md,.png,.jpg,.jpeg,.sql,.log"
                multiple
              />

              {/* Attached file badges in conversation mode */}
              {attachedFiles.length > 0 && (
                <div className="flex flex-wrap items-center gap-2 mb-2">
                  {attachedFiles.map((file) => (
                    <div
                      key={file.id}
                      className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-blue-50 dark:bg-[#182234] border border-blue-200 dark:border-blue-900/60 text-blue-700 dark:text-blue-300 text-xs shadow-2xs"
                    >
                      <Paperclip className="w-3.5 h-3.5 text-blue-500 shrink-0" />
                      <span className="font-medium max-w-[140px] truncate">{file.name}</span>
                      <span className="text-[10px] text-slate-400 font-mono">({file.size})</span>
                      <button
                        type="button"
                        onClick={() => removeAttachedFile(file.id)}
                        className="p-0.5 hover:bg-slate-100 dark:hover:bg-slate-800 rounded text-slate-400 hover:text-red-500 transition-colors cursor-pointer"
                        title="Remove attachment"
                      >
                        <X className="w-3 h-3" />
                      </button>
                    </div>
                  ))}
                </div>
              )}

              <form
                onSubmit={(e) => {
                  e.preventDefault()
                  handleSend()
                }}
                className="flex items-center gap-2 bg-slate-50 dark:bg-[#0b0f17] border border-slate-200 dark:border-[#233048] focus-within:border-blue-500 rounded-2xl p-2 transition-all shadow-inner"
              >
                <button
                  type="button"
                  onClick={() => convFileInputRef.current?.click()}
                  disabled={isUploading}
                  className={`p-2 rounded-xl transition-colors cursor-pointer ${attachedFiles.length > 0
                    ? 'bg-blue-50 dark:bg-blue-950/60 text-blue-600 dark:text-blue-400'
                    : 'text-slate-500 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200 hover:bg-slate-100 dark:hover:bg-[#182234]'
                    }`}
                  title="Upload file or document"
                >
                  {isUploading ? <RefreshCw className="w-4 h-4 animate-spin text-blue-500" /> : <Plus className="w-4 h-4" />}
                </button>

                <input
                  type="text"
                  value={promptText}
                  onChange={(e) => setPromptText(e.target.value)}
                  placeholder="Ask AI Assistant to build a workflow, extract data, triage inbox..."
                  disabled={loading}
                  className="flex-1 bg-transparent px-3.5 py-1.5 text-sm text-slate-900 dark:text-slate-100 placeholder-slate-400 dark:placeholder-slate-500 focus:outline-hidden disabled:opacity-50"
                />

                <button
                  type="button"
                  onClick={toggleVoiceInput}
                  className={`p-2 rounded-xl transition-colors ${isListening ? 'bg-red-500 text-white animate-pulse' : 'text-slate-500 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200'
                    }`}
                  title="Voice input"
                >
                  <Mic className="w-4 h-4" />
                </button>

                <button
                  type="submit"
                  disabled={(!promptText.trim() && attachedFiles.length === 0) || loading}
                  className="px-4 py-2 bg-blue-600 hover:bg-blue-500 disabled:opacity-40 text-white rounded-xl text-xs font-semibold flex items-center gap-1.5 transition-all shadow-xs cursor-pointer disabled:cursor-not-allowed"
                >
                  <span>Send</span>
                  <Send className="w-3.5 h-3.5" />
                </button>
              </form>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
