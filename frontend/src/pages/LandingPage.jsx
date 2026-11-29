// frontend/src/pages/LandingPage.jsx
// ─────────────────────────────────────────────────────────────────────────────
// Isolate — Enterprise Autonomous AI Coworkers & Multi-Agent Operations
// High-conversion executive editorial aesthetic with interactive visual node timelines,
// navigable mega-menu dropdowns, rich real-world workflow tabs, and comprehensive footer.
// ─────────────────────────────────────────────────────────────────────────────
import React, { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useTheme } from '../contexts/ThemeContext'
import {
  ArrowRight,
  Play,
  Check,
  Shield,
  Activity,
  Mail,
  Receipt,
  CreditCard,
  Layers,
  ChevronDown,
  Lock,
  Database,
  RefreshCw,
  Cpu,
  BrainCircuit,
  MessageSquare,
  FileText,
  Sun,
  Moon,
  AlertTriangle,
  UserCheck,
  Workflow,
  Sliders,
  CheckCircle2,
  KeyRound,
  History,
  Terminal,
  ExternalLink,
  ChevronRight,
  Send,
  Star,
  Clock,
  Briefcase,
  Users,
  Compass,
  ArrowUpRight,
  FileSpreadsheet,
  Calendar,
  AlertCircle,
  ThumbsUp,
  Inbox,
  Share2,
  Megaphone,
  Search,
  BookOpen
} from 'lucide-react'

import ToolLogo from '../components/common/ToolLogo'

// ── Mega-Menu Operational Roles Data ─────────────────────────────────────────
const MEGA_MENU_ROLES = [
  { id: 'invoices', label: 'Financial Auditor', icon: Receipt, desc: 'OCR bills, match POs & stage approvals' },
  { id: 'email_triage', label: 'Executive Inbox Lead', icon: Mail, desc: 'VIP prioritization, thread briefs & Slack alerts' },
  { id: 'product_launch', label: 'Campaign Coordinator', icon: Megaphone, desc: 'Multi-channel marketing & visual asset prep' },
  { id: 'operations', label: 'Operations Manager', icon: Layers, desc: 'Cross-tool data sync & health checks' },
  { id: 'medical_tourism', label: 'Patient Triage Intake', icon: Users, desc: 'Case evaluation, physician notes & billing' },
  { id: 'client_reporting', label: 'Client Reporting', icon: FileText, desc: 'Weekly analytics briefs & automated summaries' },
  { id: 'lead_enrichment', label: 'Lead & CRM Enrichment', icon: Activity, desc: 'Extract prospect signals & update HubSpot' },
  { id: 'vendor_sync', label: 'Vendor Sync & Contracts', icon: Shield, desc: 'Contract clause inspection & calendar reminders' },
  { id: 'bookkeeping', label: 'Bookkeeping Assistant', icon: CreditCard, desc: 'Bank statement matching & reconciliation' }
]

// ── Comprehensive Real Tested Workflows with Bead-Node Visual Pipelines ───────
const OPERATIONAL_WORKFLOWS = [
  {
    id: 'invoices',
    roleName: 'Financial Operations Specialist',
    badge: 'Finance & Accounts Payable',
    callout: 'Audit & reconcile vendor invoices',
    tagline: 'Watches Gmail attachments for vendor PDF bills, extracts line items with Claude 3.5 Sonnet, checks PO records in Sheets, and gates discrepancies in Action Center.',
    activeTools: ['gmail', 'claude', 'sheet', 'webhook', 'calendar'],
    timeline: [
      { step: 'Step 1', label: 'Inbound Bill', tool: 'gmail', desc: 'Scans Gmail for vendor invoice PDFs' },
      { step: 'Step 2', label: 'Claude Extraction', tool: 'claude', desc: 'Parses line items & tax IDs' },
      { step: 'Step 3', label: 'PO Reconciliation', tool: 'sheet', desc: 'Checks totals in Procurement Log' },
      { step: 'Step 4', label: 'Approval Gate', tool: 'webhook', desc: 'Staged for 1-click human sign-off' },
      { step: 'Step 5', label: 'Schedule Payment', tool: 'calendar', desc: 'Sets 48h reminder in Calendar' }
    ],
    summaryBadge: 'Zero invoice leaks: $1,450 bill checked against PO-8921. Discrepancy staged in Action Center.',
    // Rich Interactive Mockup Preview (Clean & Non-Technical)
    mockupType: 'invoice',
    mockupData: {
      title: 'Invoice Discrepancy Gate #INV-891',
      vendor: 'Cloud Infra Systems Ltd',
      billedAmount: '$1,450.00',
      poAmount: '$1,200.00',
      variance: '+$250.00 (Unapproved overage)',
      status: 'Awaiting Your Approval',
      confidence: '99.4% confidence extraction',
      actionPrompt: 'Would you like to approve the $250 variance or request vendor revision?'
    }
  },
  {
    id: 'email_triage',
    roleName: 'Executive Communications Lead',
    badge: 'Executive Inbox & Client Triage',
    callout: 'Prioritize & triage executive inbox',
    tagline: 'Continuously filters your executive mailboxes, surfaces VIP client requests, summarizes 10+ reply email chains into 2 bullet points, and notifies your team in Slack.',
    activeTools: ['gmail', 'claude', 'webhook', 'slack'],
    timeline: [
      { step: 'Step 1', label: 'Fetch Unread', tool: 'gmail', desc: 'Pulls 24 unread partner threads' },
      { step: 'Step 2', label: 'Intent Scoring', tool: 'claude', desc: 'Claude identifies high-urgency VIPs' },
      { step: 'Step 3', label: 'Brief Synthesis', tool: 'claude', desc: 'Generates 2-sentence executive summary' },
      { step: 'Step 4', label: 'Action Gate', tool: 'webhook', desc: 'Draft response waiting for review' },
      { step: 'Step 5', label: 'Slack Alert', tool: 'slack', desc: 'Pings #exec-briefs with priority link' }
    ],
    summaryBadge: '38 unread threads triaged. 1 urgent contract renewal staged with drafted response.',
    mockupType: 'email',
    mockupData: {
      title: 'Executive Briefing: Acme Corp Renewal',
      sender: 'Sarah Jenkins (VP Partnerships @ Acme)',
      urgency: 'Priority P1 • Requires Sign-off by EOD',
      summary: 'Acme wants to renew early for 3 years if we lock in current seat pricing. Standard contract terms apply.',
      status: 'Draft Reply Ready in Action Center',
      confidence: 'High-urgency classification',
      actionPrompt: 'Send proposed 3-year addendum draft to Sarah Jenkins?'
    }
  },
  {
    id: 'product_launch',
    roleName: 'Campaign & Growth Coordinator',
    badge: 'Product & Marketing Ops',
    callout: 'Coordinate product launch campaign',
    tagline: 'Ingests product release notes, writes tailored copy variants for LinkedIn and Twitter, coordinates banner generation via ImageRouter, and populates the social queue sheet.',
    activeTools: ['webhook', 'claude', 'openai', 'sheet'],
    timeline: [
      { step: 'Step 1', label: 'Intake Brief', tool: 'webhook', desc: 'Receives engineering release notes' },
      { step: 'Step 2', label: 'Multi-Channel Copy', tool: 'claude', desc: 'Drafts tailored LinkedIn & X posts' },
      { step: 'Step 3', label: 'Banner Generation', tool: 'openai', desc: 'Visual creative rendered via AI' },
      { step: 'Step 4', label: 'Queue Sync', tool: 'sheet', desc: 'Slots scheduled times in Google Sheets' }
    ],
    summaryBadge: 'Campaign staged: 3 post variants written, 16:9 banner creative generated & queued.',
    mockupType: 'campaign',
    mockupData: {
      title: 'Isolate 3.0 Release Campaign',
      channel: 'LinkedIn Executive & Technical X Thread',
      headline: 'Autonomous AI Coworkers with Human Oversight',
      assetStatus: '16:9 Hero Creative Staged',
      status: 'Ready for Review',
      confidence: 'Copy matched to enterprise tone',
      actionPrompt: 'Schedule 3 posts across Tuesday & Thursday morning slots?'
    }
  }
]

// ── Native Integrations ───────────────────────────────────────────────────────
const INTEGRATIONS_CATALOG = [
  { name: 'Gmail', id: 'gmail', desc: 'Inbox monitoring, parsing & draft dispatch' },
  { name: 'Slack', id: 'slack', desc: 'Real-time alerts, HITL approval buttons' },
  { name: 'Google Sheets', id: 'sheet', desc: 'Procurement logs & inventory databases' },
  { name: 'Google Calendar', id: 'calendar', desc: 'Schedule payment & review reminders' },
  { name: 'Claude 3.5 Sonnet', id: 'claude', desc: 'Deep document extraction & reasoning' },
  { name: 'OpenAI GPT-4o', id: 'openai', desc: 'High-speed synthesis & visual pipelines' },
  { name: 'PostgreSQL', id: 'postgres', desc: 'Quarantined transactional database access' },
  { name: 'Custom Webhooks', id: 'webhook', desc: 'REST endpoints for external platforms' }
]

// ── Enterprise Reliability Pillars ────────────────────────────────────────────
const RELIABILITY_PILLARS = [
  {
    title: '1-Click Action Center Gates',
    subtitle: 'Human-in-the-Loop',
    tag: 'Zero Unapproved Actions',
    desc: 'Autonomous doesn\'t mean out of control. Any money movement, customer-facing emails, or sensitive contracts pause for your team\'s 1-click confirmation.'
  },
  {
    title: 'Smart Multi-Model Routing',
    subtitle: 'Claude 3.5 + GPT-4o',
    tag: 'Cost & Accuracy Optimized',
    desc: 'Each step runs on the ideal AI model: deep document reasoning on Claude Sonnet, ultra-fast routing on lightweight models for instant responses.'
  },
  {
    title: 'Quarantined Multi-Tenancy',
    subtitle: 'AES-256 MultiFernet',
    tag: 'Zero Public Model Training',
    desc: 'Your customer data, spreadsheets, and private credentials are encrypted at rest with dedicated tenant boundaries. Your secrets are never exposed.'
  },
  {
    title: 'Deterministic State Machine',
    subtitle: 'Resilient DAG Engine',
    tag: 'Self-Healing Checkpoints',
    desc: 'Every execution step is safely recorded in persistent storage. If a third-party API glitches, the workflow pauses and resumes without duplicate operations.'
  }
]

export default function LandingPage() {
  const navigate = useNavigate()
  const { toggle: toggleTheme, isDark } = useTheme()

  // State
  const [isMenuOpen, setIsMenuOpen] = useState(false)
  const [heroPrompt, setHeroPrompt] = useState('')
  const [activeWorkflowId, setActiveWorkflowId] = useState('invoices')
  const [approvalActionTaken, setApprovalActionTaken] = useState(false)
  const [billingCycle, setBillingCycle] = useState('monthly')
  const [openFaqIndex, setOpenFaqIndex] = useState(0)
  const [ctaEmail, setCtaEmail] = useState('')

  const activeWorkflow =
    OPERATIONAL_WORKFLOWS.find((w) => w.id === activeWorkflowId) ||
    OPERATIONAL_WORKFLOWS[0]

  const handlePromptSubmit = (e) => {
    e.preventDefault()
    if (heroPrompt.trim()) {
      navigate('/auth/signup', { state: { initialPrompt: heroPrompt.trim() } })
    } else {
      navigate('/auth/signup')
    }
  }

  const handleCtaSubmit = (e) => {
    e.preventDefault()
    if (ctaEmail.trim()) {
      navigate('/auth/signup', { state: { email: ctaEmail.trim() } })
    } else {
      navigate('/auth/signup')
    }
  }

  const faqs = [
    {
      q: 'Will AI ever take actions or spend budget without my permission?',
      a: 'Never. Isolate has built-in Safety Gates. Any high-stakes action—such as sending customer emails, approving vendor invoices, or updating CRM deals—pauses automatically in your Action Center for your one-click approval before anything is executed.'
    },
    {
      q: 'How secure is my company data and API credentials?',
      a: 'Your data is strictly protected with bank-grade security. All OAuth tokens and integration credentials are encrypted at rest using AES-256 MultiFernet envelope encryption with tenant-level isolation. Each organization\'s database and documents are strictly quarantined, data is processed statelessly in-memory without persistent disk caching of raw emails, and your data is never used to train public AI models.'
    },
    {
      q: 'How does Isolate access our Google Workspace or Gmail without risking privacy?',
      a: 'Isolate uses fine-grained Google OAuth 2.0 with least-privilege scopes. We only fetch what is needed for the requested workflow (e.g. emails from the last 20 hours). Outgoing responses are created strictly as Gmail Drafts for your human review in the triage dashboard. No email is ever sent autonomously without your explicit 1-click confirmation.'
    },
    {
      q: 'Does Isolate use RAG (Retrieval-Augmented Generation)?',
      a: 'Yes. Isolate incorporates an enterprise RAG engine backed by vector embeddings and semantic memory. It indexes past human corrections, workflow outcomes, and company guidelines to continuously improve response quality and ground every agent output in your company\'s actual operational context.'
    },
    {
      q: 'Can I connect my existing tools like Gmail, Slack, and Google Sheets?',
      a: 'Yes. Isolate integrates directly with the tools you already use every day: Gmail, Google Meet, Google Calendar, Sheets, Slack, HubSpot, and Stripe with 1-click verification. Your team does not need to learn complicated new software.'
    },
    {
      q: 'What happens if an API or network connection fails during a run?',
      a: 'Every step is saved with persistent database state. If an external service experiences an outage or temporary glitch, Isolate automatically pauses, creates an audit diagnostic, and alerts your team so you can resume from that exact step without losing data or paying twice.'
    },
    {
      q: 'Do I need coding experience or developer resources to use Isolate?',
      a: 'No coding is required. Isolate is built for business operators, agency owners, and SMB teams. You can run automated workflows, schedule recurring tasks, and review all deliverables using clean visual controls and conversational natural language.'
    }
  ]

  return (
    <div
      className={`min-h-screen transition-colors duration-200 ${
        isDark
          ? 'bg-[#0b0f17] text-slate-100 selection:bg-amber-600 selection:text-white'
          : 'bg-[#faf8f5] text-slate-900 selection:bg-amber-200 selection:text-slate-900'
      }`}
    >
      {/* ── Top Header Navigation with Mega-Menu Dropdown ────────────────────── */}
      <header
        className={`sticky top-0 z-50 w-full backdrop-blur-md border-b transition-colors ${
          isDark
            ? 'bg-[#0b0f17]/95 border-[#233048] text-white'
            : 'bg-[#faf8f5]/95 border-[#ede7df] text-slate-900'
        }`}
      >
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 h-16 flex items-center justify-between">
          {/* Logo */}
          <Link to="/" className="flex items-center gap-2 group">
            <img
              src="/isolatelogo.svg"
              alt="Isolate"
              className="h-9 md:h-10 w-auto max-w-[165px] object-contain dark:brightness-110 transition-transform group-hover:scale-102"
            />
          </Link>

          {/* Nav Links with Mega-Menu Dropdown */}
          <nav className="hidden md:flex items-center gap-6 text-sm font-medium">
            {/* Roles Mega Menu Trigger */}
            <div
              className="relative"
              onMouseEnter={() => setIsMenuOpen(true)}
              onMouseLeave={() => setIsMenuOpen(false)}
            >
              <button
                className={`flex items-center gap-1.5 py-2 transition-colors cursor-pointer ${
                  isDark
                    ? 'text-slate-300 hover:text-white'
                    : 'text-stone-700 hover:text-stone-950'
                }`}
              >
                <span>Hire Isolate for</span>
                <ChevronDown
                  className={`w-3.5 h-3.5 transition-transform duration-200 ${
                    isMenuOpen ? 'rotate-180 text-amber-500' : ''
                  }`}
                />
              </button>

              {/* Mega Menu Dropdown Card */}
              {isMenuOpen && (
                <div
                  className={`absolute top-full left-1/2 -translate-x-1/2 mt-1 w-[560px] p-5 rounded-3xl border shadow-2xl z-50 grid grid-cols-2 gap-3 transition-all ${
                    isDark
                      ? 'bg-[#121826] border-[#233048] text-white shadow-black/80'
                      : 'bg-white border-[#ebdccb] text-slate-900 shadow-stone-300/60'
                  }`}
                >
                  <div className="col-span-2 pb-2 mb-1 border-b border-stone-100 dark:border-[#1e293b] flex items-center justify-between text-xs">
                    <span className="font-bold uppercase tracking-wider text-amber-700 dark:text-amber-400 font-mono">
                      Specialized AI Coworkers
                    </span>
                    <span className="text-stone-400 text-[11px]">Ready to deploy</span>
                  </div>

                  {MEGA_MENU_ROLES.map((role) => {
                    const Icon = role.icon
                    return (
                      <button
                        key={role.id}
                        onClick={() => {
                          setActiveWorkflowId(role.id)
                          setIsMenuOpen(false)
                          const el = document.getElementById('pipeline-showcase')
                          if (el) el.scrollIntoView({ behavior: 'smooth' })
                        }}
                        className={`p-2.5 rounded-2xl text-left flex items-start gap-3 transition-colors cursor-pointer ${
                          isDark
                            ? 'hover:bg-[#182234]'
                            : 'hover:bg-amber-50/60'
                        }`}
                      >
                        <div
                          className={`w-8 h-8 rounded-xl flex items-center justify-center shrink-0 ${
                            isDark
                              ? 'bg-[#1a2336] text-amber-400'
                              : 'bg-amber-100/70 text-amber-800'
                          }`}
                        >
                          <Icon className="w-4 h-4" />
                        </div>
                        <div className="min-w-0">
                          <p className="font-bold text-xs leading-tight">{role.label}</p>
                          <p className="text-[11px] text-stone-500 dark:text-slate-400 truncate mt-0.5">
                            {role.desc}
                          </p>
                        </div>
                      </button>
                    )
                  })}

                  <div className="col-span-2 pt-2 border-t border-stone-100 dark:border-[#1e293b] text-center">
                    <a
                      href="#pipeline-showcase"
                      onClick={() => setIsMenuOpen(false)}
                      className="text-xs font-bold text-amber-700 dark:text-amber-400 hover:underline inline-flex items-center gap-1"
                    >
                      <span>Explore all operational workflows in action</span>
                      <ArrowRight className="w-3.5 h-3.5" />
                    </a>
                  </div>
                </div>
              )}
            </div>

            <a
              href="#pipeline-showcase"
              className={`transition-colors ${
                isDark ? 'text-slate-300 hover:text-white' : 'text-stone-700 hover:text-stone-950'
              }`}
            >
              Workflows
            </a>
            <a
              href="#safety"
              className={`transition-colors ${
                isDark ? 'text-slate-300 hover:text-white' : 'text-stone-700 hover:text-stone-950'
              }`}
            >
              Enterprise Safety
            </a>
            <a
              href="#integrations"
              className={`transition-colors ${
                isDark ? 'text-slate-300 hover:text-white' : 'text-stone-700 hover:text-stone-950'
              }`}
            >
              Integrations
            </a>
            <a
              href="#pricing"
              className={`transition-colors ${
                isDark ? 'text-slate-300 hover:text-white' : 'text-stone-700 hover:text-stone-950'
              }`}
            >
              Pricing
            </a>
            <a
              href="#faq"
              className={`transition-colors ${
                isDark ? 'text-slate-300 hover:text-white' : 'text-stone-700 hover:text-stone-950'
              }`}
            >
              FAQ
            </a>
          </nav>

          {/* Right Actions: Theme Toggle + Auth */}
          <div className="flex items-center gap-3">
            <button
              onClick={toggleTheme}
              className={`p-2 rounded-xl border transition-all cursor-pointer ${
                isDark
                  ? 'bg-[#121826] border-[#233048] text-amber-300 hover:bg-[#182234]'
                  : 'bg-white border-[#e6dfd5] text-stone-700 hover:bg-stone-100 shadow-xs'
              }`}
              title={isDark ? 'Switch to Warm Light Mode' : 'Switch to Dark Mode'}
            >
              {isDark ? <Sun className="w-4 h-4" /> : <Moon className="w-4 h-4" />}
            </button>

            <Link
              to="/auth/login"
              className={`hidden sm:inline-flex px-3.5 py-2 text-xs font-semibold rounded-xl transition-colors ${
                isDark
                  ? 'text-slate-300 hover:text-white hover:bg-[#121826]'
                  : 'text-stone-700 hover:text-stone-950 hover:bg-stone-200/50'
              }`}
            >
              Sign In
            </Link>

            <Link
              to="/auth/signup"
              className="px-4 py-2 text-xs font-bold rounded-xl bg-stone-900 text-white hover:bg-stone-800 dark:bg-amber-500 dark:hover:bg-amber-400 dark:text-slate-950 transition-all shadow-xs"
            >
              Try For Free
            </Link>
          </div>
        </div>
      </header>

      <main className="w-full">
        {/* ── 1. Hero Section (Warm Editorial Style with Conversational Input) ── */}
        <section className="relative pt-16 pb-16 md:pt-24 md:pb-24 overflow-hidden">
          {/* Subtle warm amber radiance glow */}
          <div
            className={`absolute top-0 left-1/2 -translate-x-1/2 w-full max-w-5xl h-[420px] pointer-events-none rounded-full blur-3xl opacity-45 animate-pulse ${
              isDark
                ? 'bg-gradient-to-b from-amber-500/15 via-blue-500/5 to-transparent'
                : 'bg-gradient-to-b from-amber-300/45 via-orange-100/35 to-transparent'
            }`}
          />

          <div className="max-w-4xl mx-auto px-4 sm:px-6 lg:px-8 text-center relative z-10 animate-fade-up">
            {/* Pill Header */}
            <div
              className={`inline-flex items-center gap-2 px-4 py-1.5 rounded-full text-xs font-medium mb-6 border shadow-xs ${
                isDark
                  ? 'bg-[#121826] border-[#233048] text-amber-400'
                  : 'bg-white border-[#ebdccb] text-amber-900'
              }`}
            >
              <span>Autonomous Multi-Agent AI Teammates</span>
            </div>

            {/* Editorial Serif Headline */}
            <h1 className="text-4xl sm:text-6xl md:text-7xl font-serif tracking-tight font-normal leading-[1.08] text-slate-900 dark:text-white">
              Hire Isolate, <br />
              <span className="italic font-normal text-amber-700 dark:text-amber-400">
                get operations done.
              </span>
            </h1>

            {/* Subtitle */}
            <p
              className={`mt-6 text-base sm:text-lg max-w-2xl mx-auto font-normal leading-relaxed ${
                isDark ? 'text-slate-400' : 'text-stone-600'
              }`}
            >
              Autonomous coworkers that watch your Gmail, cross-reference Sheets, and
              stage high-stakes decisions for one-click approval before anything is sent.
            </p>

            {/* Conversational Task Input Box */}
            <div className="mt-10 max-w-2xl mx-auto">
              <form
                onSubmit={handlePromptSubmit}
                className={`p-2 rounded-2xl border shadow-lg transition-all flex items-center gap-2 ${
                  isDark
                    ? 'bg-[#121826] border-[#233048] focus-within:border-amber-400/80 shadow-black/40'
                    : 'bg-white border-[#e5ded3] focus-within:border-amber-500/80 shadow-stone-200/70'
                }`}
              >
                <div className="pl-3 text-stone-400">
                  <Compass className="w-5 h-5 text-amber-600 dark:text-amber-400" />
                </div>
                <input
                  type="text"
                  value={heroPrompt}
                  onChange={(e) => setHeroPrompt(e.target.value)}
                  placeholder="e.g. Audit unread vendor bills and reconcile PO numbers in Sheets..."
                  className={`w-full py-2.5 px-2 text-sm bg-transparent outline-none ${
                    isDark
                      ? 'text-white placeholder:text-slate-500'
                      : 'text-stone-900 placeholder:text-stone-400'
                  }`}
                />
                <button
                  type="submit"
                  className="px-5 py-3 rounded-xl bg-stone-900 text-white hover:bg-stone-800 dark:bg-amber-500 dark:hover:bg-amber-400 dark:text-slate-950 font-bold text-xs whitespace-nowrap flex items-center gap-1.5 transition-all shadow-xs cursor-pointer"
                >
                  <span>Assign Work</span>
                  <ArrowRight className="w-3.5 h-3.5" />
                </button>
              </form>

              {/* Quick Prompt Pills */}
              <div className="mt-4 flex flex-wrap items-center justify-center gap-2.5 text-xs">
                <span className={`font-medium ${isDark ? 'text-slate-400' : 'text-stone-500'}`}>
                  Instant prompts:
                </span>
                {[
                  { label: 'Scan vendor invoices', hint: 'Audit unread vendor bills and reconcile PO numbers in Sheets' },
                  { label: 'Summarize executive inbox', hint: 'Summarize my latest unread Gmail threads and draft priority replies' },
                  { label: 'Draft campaign copy', hint: 'Create multi-channel launch posts and stage a Calendar schedule' },
                ].map((item, i) => (
                  <button
                    key={i}
                    type="button"
                    onClick={() => setHeroPrompt(item.hint)}
                    className={`group inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-full text-[11px] font-medium border transition-all duration-200 ease-out cursor-pointer hover:-translate-y-0.5 hover:shadow-sm active:scale-95 ${
                      isDark
                        ? 'bg-[#151c2c] border-[#26334d] text-slate-200 hover:border-amber-400/70 hover:bg-[#1a2438] hover:text-amber-300'
                        : 'bg-white/90 border-[#e4dacb] text-stone-700 hover:border-amber-500/70 hover:bg-amber-50/70 hover:text-amber-900'
                    }`}
                  >
                    <span className="w-1.5 h-1.5 rounded-full bg-amber-500/70 group-hover:bg-amber-500 group-hover:scale-125 transition-transform duration-200" />
                    <span>{item.label}</span>
                    <ArrowRight className="w-3 h-3 opacity-0 -ml-1 -translate-x-1 group-hover:opacity-100 group-hover:ml-0 group-hover:translate-x-0 transition-all duration-200 text-amber-600 dark:text-amber-400" />
                  </button>
                ))}
              </div>
            </div>

            {/* Social Trust Strip */}
            <div
              className={`mt-10 pt-6 border-t max-w-xl mx-auto flex flex-wrap items-center justify-around gap-4 text-xs ${
                isDark ? 'border-[#1e293b] text-slate-400' : 'border-[#ebdccb] text-stone-600'
              }`}
            >
              <div className="flex items-center gap-1.5 font-medium">
                <Shield className="w-4 h-4 text-amber-600 dark:text-amber-400" />
                <span>Approve Before Anything Sends</span>
              </div>
              <div className="flex items-center gap-1.5 font-medium">
                <Lock className="w-4 h-4 text-amber-600 dark:text-amber-400" />
                <span>Bank-Grade Encrypted Vault</span>
              </div>
              <div className="flex items-center gap-1.5 font-medium">
                <CheckCircle2 className="w-4 h-4 text-emerald-600 dark:text-emerald-400" />
                <span>Your Data Stays Private</span>
              </div>
            </div>
          </div>
        </section>

        {/* ── 2. Interactive Bead-Timeline Visual Pipelines (Lindy-Style) ────── */}
        <section
          className="py-16 px-4 sm:px-6 lg:px-8 max-w-6xl mx-auto"
          id="pipeline-showcase"
        >
          <div className="text-center max-w-2xl mx-auto mb-10">
            <span className="text-xs font-bold uppercase tracking-wider text-amber-700 dark:text-amber-400 font-mono">
              Visual Execution Pipelines
            </span>
            <h2 className="text-3xl sm:text-4xl font-serif font-normal tracking-tight mt-2 text-slate-900 dark:text-white">
              Watch how your AI coworker delivers work.
            </h2>
            <p
              className={`mt-2 text-xs sm:text-sm ${
                isDark ? 'text-slate-400' : 'text-stone-600'
              }`}
            >
              Select a workflow to see the full bead-node journey, connected tools, and
              the clean human approval card.
            </p>
          </div>

          {/* Workflow Switcher Tabs */}
          <div className="flex flex-wrap items-center justify-center gap-2 mb-10">
            {OPERATIONAL_WORKFLOWS.map((wf) => {
              const isSelected = activeWorkflowId === wf.id
              return (
                <button
                  key={wf.id}
                  onClick={() => {
                    setActiveWorkflowId(wf.id)
                    setApprovalActionTaken(false)
                  }}
                  className={`px-5 py-2.5 rounded-2xl text-xs font-medium flex items-center gap-2 border transition-all cursor-pointer ${
                    isSelected
                      ? isDark
                        ? 'bg-amber-500 text-slate-950 border-amber-500 font-bold shadow-xs'
                        : 'bg-stone-900 text-white border-stone-900 font-bold shadow-xs'
                      : isDark
                      ? 'bg-[#121826] border-[#233048] text-slate-300 hover:bg-[#182234]'
                      : 'bg-white border-[#ebdccb] text-stone-700 hover:bg-[#f5efe6] shadow-2xs'
                  }`}
                >
                  <ToolLogo name={wf.activeTools[0]} className="w-3.5 h-3.5" />
                  <span>{wf.roleName}</span>
                </button>
              )
            })}
          </div>

          {/* Clean Visual Pipeline Showcase Card */}
          <div
            className={`rounded-3xl border shadow-xl overflow-hidden transition-all ${
              isDark
                ? 'bg-[#121826] border-[#233048]'
                : 'bg-gradient-to-b from-white to-[#faf8f5] border-[#ebdccb]'
            }`}
          >
            {/* Callout Header Bubble */}
            <div
              className={`p-6 sm:p-8 border-b text-center ${
                isDark ? 'bg-[#0f141f] border-[#233048]' : 'bg-[#fcfaf7] border-[#ebdccb]'
              }`}
            >
              <div className="inline-flex items-center gap-2 px-4 py-1.5 rounded-full bg-amber-50 dark:bg-amber-950/60 border border-amber-200 dark:border-amber-800 text-xs font-mono font-bold text-amber-800 dark:text-amber-300 mb-3 shadow-2xs">
                <span>{activeWorkflow.callout}</span>
              </div>
              <h3 className="text-xl sm:text-2xl font-serif font-bold text-slate-900 dark:text-white">
                {activeWorkflow.roleName}
              </h3>
              <p
                className={`text-xs sm:text-sm max-w-2xl mx-auto mt-2 leading-relaxed ${
                  isDark ? 'text-slate-400' : 'text-stone-600'
                }`}
              >
                {activeWorkflow.tagline}
              </p>
            </div>

            {/* Horizontal Connected Node Timeline (Visual Beads with connecting lines) */}
            <div className="p-6 sm:p-8 overflow-x-auto">
              <div className="min-w-[650px] flex items-center justify-between relative py-4">
                {/* Connecting Track Line */}
                <div
                  className={`absolute top-1/2 left-8 right-8 h-1 -translate-y-1/2 pointer-events-none rounded-full ${
                    isDark ? 'bg-[#233048]' : 'bg-stone-200'
                  }`}
                />

                {/* Animated Flow Highlight */}
                <div
                  className="absolute top-1/2 left-8 right-8 h-1 -translate-y-1/2 pointer-events-none rounded-full bg-gradient-to-r from-amber-400 via-amber-500 to-emerald-500 opacity-60"
                  style={{
                    backgroundSize: '200% 100%',
                    animation: 'pulse 3s infinite ease-in-out'
                  }}
                />

                {/* Step Beads */}
                {activeWorkflow.timeline.map((node, idx) => (
                  <div
                    key={idx}
                    className="relative z-10 flex flex-col items-center text-center group cursor-default max-w-[120px]"
                  >
                    <span
                      className={`text-[10px] font-mono font-semibold mb-2 px-2 py-0.5 rounded-md ${
                        isDark
                          ? 'bg-[#182234] text-slate-400'
                          : 'bg-stone-100 text-stone-500'
                      }`}
                    >
                      {node.step}
                    </span>

                    {/* Bead Icon Circle */}
                    <div
                      className={`w-12 h-12 rounded-full border-2 flex items-center justify-center shadow-md transition-transform group-hover:scale-108 ${
                        isDark
                          ? 'bg-[#0f141f] border-amber-400/80'
                          : 'bg-white border-amber-500'
                      }`}
                    >
                      <ToolLogo name={node.tool} className="w-5 h-5" />
                    </div>

                    <p className="text-xs font-bold mt-2.5 text-slate-900 dark:text-white leading-tight">
                      {node.label}
                    </p>
                    <p className="text-[10px] text-stone-500 dark:text-slate-400 mt-1 leading-snug">
                      {node.desc}
                    </p>
                  </div>
                ))}

                {/* Final "Done" Bead */}
                <div className="relative z-10 flex flex-col items-center text-center max-w-[100px]">
                  <span
                    className={`text-[10px] font-mono font-semibold mb-2 px-2 py-0.5 rounded-md ${
                      isDark ? 'bg-[#182234] text-slate-400' : 'bg-stone-100 text-stone-500'
                    }`}
                  >
                    Outcome
                  </span>
                  <div className="w-12 h-12 rounded-full border-2 border-emerald-500 bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 flex items-center justify-center font-bold text-xs shadow-md">
                    <Check className="w-5 h-5" />
                  </div>
                  <p className="text-xs font-bold mt-2.5 text-emerald-600 dark:text-emerald-400">
                    Done
                  </p>
                  <p className="text-[10px] text-stone-400 mt-1">Verified</p>
                </div>
              </div>

              {/* Bottom Result Pill */}
              <div className="mt-6 text-center">
                <span
                  className={`inline-flex items-center gap-2 px-4 py-2 rounded-2xl text-xs font-medium border shadow-2xs ${
                    isDark
                      ? 'bg-[#0b0f17] border-[#233048] text-amber-300'
                      : 'bg-amber-50/80 border-amber-200 text-amber-900'
                  }`}
                >
                  <Activity className="w-4 h-4 shrink-0" />
                  <span>{activeWorkflow.summaryBadge}</span>
                </span>
              </div>
            </div>

            {/* ── Clean & Beautiful Interactive UI Preview Screen ───────────── */}
            <div className="px-6 pb-8 sm:px-8">
              <div
                className={`rounded-2xl border p-5 sm:p-6 transition-all shadow-sm ${
                  isDark
                    ? 'bg-[#0b0f17] border-[#233048]'
                    : 'bg-white border-[#ebdccb]'
                }`}
              >
                <div className="flex flex-wrap items-center justify-between gap-3 pb-4 border-b border-stone-100 dark:border-[#1a2336]">
                  <div className="flex items-center gap-2.5">
                    <div className="w-3 h-3 rounded-full bg-amber-500 animate-pulse" />
                    <span className="font-serif font-bold text-sm sm:text-base text-slate-900 dark:text-white">
                      {activeWorkflow.mockupData.title}
                    </span>
                  </div>
                  <span className="text-[11px] font-mono px-2.5 py-0.5 rounded-full font-semibold bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-300">
                    Action Center Review Gate
                  </span>
                </div>

                {/* Body Content based on mockupType */}
                <div className="py-4">
                  {activeWorkflow.mockupType === 'invoice' && (
                    <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 text-xs">
                      <div
                        className={`p-3.5 rounded-xl border ${
                          isDark
                            ? 'bg-[#121826] border-[#233048]'
                            : 'bg-stone-50 border-stone-200'
                        }`}
                      >
                        <span className="text-stone-400 block text-[10px] uppercase font-mono">
                          Vendor Name
                        </span>
                        <span className="font-bold text-slate-900 dark:text-white text-sm">
                          {activeWorkflow.mockupData.vendor}
                        </span>
                      </div>
                      <div
                        className={`p-3.5 rounded-xl border ${
                          isDark
                            ? 'bg-[#121826] border-[#233048]'
                            : 'bg-stone-50 border-stone-200'
                        }`}
                      >
                        <span className="text-stone-400 block text-[10px] uppercase font-mono">
                          Billed Total vs Approved PO
                        </span>
                        <span className="font-bold text-slate-900 dark:text-white text-sm">
                          {activeWorkflow.mockupData.billedAmount}{' '}
                          <span className="text-stone-400 text-xs font-normal">
                            (PO: {activeWorkflow.mockupData.poAmount})
                          </span>
                        </span>
                      </div>
                      <div
                        className={`p-3.5 rounded-xl border ${
                          isDark
                            ? 'bg-[#182234] border-amber-900/60'
                            : 'bg-amber-50/60 border-amber-200'
                        }`}
                      >
                        <span className="text-amber-700 dark:text-amber-400 block text-[10px] uppercase font-mono font-bold">
                          Discrepancy Detected
                        </span>
                        <span className="font-bold text-rose-600 dark:text-rose-400 text-xs">
                          {activeWorkflow.mockupData.variance}
                        </span>
                      </div>
                    </div>
                  )}

                  {activeWorkflow.mockupType === 'email' && (
                    <div
                      className={`p-4 rounded-xl border text-xs ${
                        isDark
                          ? 'bg-[#121826] border-[#233048]'
                          : 'bg-stone-50 border-stone-200'
                      }`}
                    >
                      <div className="flex items-center justify-between text-stone-400 text-[11px] mb-2">
                        <span>From: {activeWorkflow.mockupData.sender}</span>
                        <span className="font-semibold text-amber-600 dark:text-amber-400">
                          {activeWorkflow.mockupData.urgency}
                        </span>
                      </div>
                      <p className="text-slate-800 dark:text-slate-200 text-xs sm:text-sm font-medium leading-relaxed">"{activeWorkflow.mockupData.summary}"
                      </p>
                    </div>
                  )}

                  {activeWorkflow.mockupType === 'campaign' && (
                    <div
                      className={`p-4 rounded-xl border text-xs ${
                        isDark
                          ? 'bg-[#121826] border-[#233048]'
                          : 'bg-stone-50 border-stone-200'
                      }`}
                    >
                      <div className="flex items-center justify-between text-stone-400 text-[11px] mb-2">
                        <span>Channels: {activeWorkflow.mockupData.channel}</span>
                        <span className="font-semibold text-emerald-600 dark:text-emerald-400">
                          {activeWorkflow.mockupData.assetStatus}
                        </span>
                      </div>
                      <p className="text-slate-800 dark:text-slate-200 text-xs sm:text-sm font-medium leading-relaxed">"{activeWorkflow.mockupData.headline}"
                      </p>
                    </div>
                  )}
                </div>

                {/* Human Approval Action Bar */}
                <div className="pt-3 border-t border-stone-100 dark:border-[#1a2336] flex flex-col sm:flex-row items-center justify-between gap-3">
                  <span className="text-xs text-stone-500 dark:text-slate-400 text-center sm:text-left">
                    {approvalActionTaken ? (
                      <span className="text-emerald-600 dark:text-emerald-400 font-bold flex items-center gap-1.5">
                        <Check className="w-4 h-4" /> Action approved and executed safely
                        with audit log.
                      </span>
                    ) : (
                      activeWorkflow.mockupData.actionPrompt
                    )}
                  </span>

                  <div className="flex items-center gap-2 w-full sm:w-auto">
                    {approvalActionTaken ? (
                      <button
                        onClick={() => setApprovalActionTaken(false)}
                        className="py-2 px-4 rounded-xl text-xs font-semibold border border-stone-200 dark:border-[#233048] hover:bg-stone-100 dark:hover:bg-[#182234]"
                      >
                        Reset Demo
                      </button>
                    ) : (
                      <>
                        <button
                          onClick={() => setApprovalActionTaken(true)}
                          className="flex-1 sm:flex-none py-2.5 px-5 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-white font-bold text-xs transition-all shadow-xs cursor-pointer flex items-center justify-center gap-1.5"
                        >
                          <Check className="w-3.5 h-3.5" />
                          <span>Approve & Execute</span>
                        </button>
                        <button
                          onClick={() => setApprovalActionTaken(true)}
                          className={`py-2.5 px-4 rounded-xl border text-xs font-semibold cursor-pointer ${
                            isDark
                              ? 'border-[#233048] text-slate-300 hover:bg-[#182234]'
                              : 'border-stone-200 text-stone-700 hover:bg-stone-100'
                          }`}
                        >
                          Request Revision
                        </button>
                      </>
                    )}
                  </div>
                </div>
              </div>
            </div>
          </div>
        </section>

        {/* ── 3. Before vs. After (Visual Side-by-Side Comparison) ─────────────── */}
        <section className="py-16 px-4 sm:px-6 lg:px-8 max-w-6xl mx-auto">
          <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
            {/* The Old Way: Chaotic Manual Work */}
            <div
              className={`p-6 sm:p-8 rounded-3xl border transition-all ${
                isDark
                  ? 'bg-[#0f141f] border-red-950/50 text-slate-300'
                  : 'bg-stone-100/70 border-stone-200 text-stone-700'
              }`}
            >
              <div className="flex items-center justify-between mb-4">
                <span className="text-xs font-bold uppercase tracking-wider text-rose-500 font-mono">
                  Without Isolate
                </span>
                <span className="text-xs text-stone-400">Wearing every hat</span>
              </div>
              <h3 className="text-xl sm:text-2xl font-serif font-normal text-slate-900 dark:text-white mb-4">
                You're still doing three jobs at once.
              </h3>
              <p className="text-xs sm:text-sm leading-relaxed mb-6 text-stone-500 dark:text-slate-400">
                Opening 12 browser tabs, manually copying vendor totals into Google
                Sheets, double-checking email threads at 11 PM, and hoping no invoice
                discrepancies slipped through.
              </p>
              <div
                className={`p-4 rounded-2xl border space-y-2 text-xs font-mono ${
                  isDark
                    ? 'bg-[#161d2d] border-[#233048] text-rose-300'
                    : 'bg-white border-stone-200 text-stone-700'
                }`}
              >
                <div className="flex items-center gap-2">
                  <AlertTriangle className="w-4 h-4 text-rose-500 shrink-0" />
                  <span>Manual invoice copying: 45 min/day</span>
                </div>
                <div className="flex items-center gap-2">
                  <AlertTriangle className="w-4 h-4 text-rose-500 shrink-0" />
                  <span>Missed vendor payment deadlines</span>
                </div>
                <div className="flex items-center gap-2">
                  <AlertTriangle className="w-4 h-4 text-rose-500 shrink-0" />
                  <span>Context switching between 6 software tabs</span>
                </div>
              </div>
            </div>

            {/* The Isolate Way: Autonomous with Approvals */}
            <div
              className={`p-6 sm:p-8 rounded-3xl border-2 transition-all shadow-md relative overflow-hidden ${
                isDark
                  ? 'bg-[#121826] border-amber-500/60 text-slate-200'
                  : 'bg-gradient-to-br from-amber-50 to-orange-50/40 border-amber-300 text-stone-900'
              }`}
            >
              <div className="flex items-center justify-between mb-4">
                <span className="text-xs font-bold uppercase tracking-wider text-amber-700 dark:text-amber-400 font-mono">
                  With Isolate
                </span>
                <span className="text-xs font-semibold px-2.5 py-0.5 rounded-full bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300">
                  Autonomous Ops
                </span>
              </div>
              <h3 className="text-xl sm:text-2xl font-serif font-normal text-slate-900 dark:text-white mb-4">
                Let your AI coworker handle the heavy lifting.
              </h3>
              <p className="text-xs sm:text-sm leading-relaxed mb-6 text-stone-600 dark:text-slate-300">
                Workflows run in the background. Invoices are parsed, spreadsheets are
                reconciled, and structured briefs appear in your Action Center. You just
                click <strong>Approve</strong>.
              </p>
              <div
                className={`p-4 rounded-2xl border space-y-2 text-xs font-mono ${
                  isDark
                    ? 'bg-[#0b0f17] border-amber-500/30 text-amber-200'
                    : 'bg-white/90 border-amber-200 text-amber-900 shadow-2xs'
                }`}
              >
                <div className="flex items-center gap-2">
                  <CheckCircle2 className="w-4 h-4 text-emerald-500 shrink-0" />
                  <span>Automatic OCR & PO verification in seconds</span>
                </div>
                <div className="flex items-center gap-2">
                  <CheckCircle2 className="w-4 h-4 text-emerald-500 shrink-0" />
                  <span>One-click Action Center approval gate</span>
                </div>
                <div className="flex items-center gap-2">
                  <CheckCircle2 className="w-4 h-4 text-emerald-500 shrink-0" />
                  <span>Full audit logs & encrypted credentials</span>
                </div>
              </div>
            </div>
          </div>
        </section>

        {/* ── 4. Enterprise Architecture & Reliability Grid ─────────────────── */}
        <section
          className={`py-20 border-t border-b transition-colors ${
            isDark ? 'bg-[#080b11] border-[#233048]' : 'bg-[#f5efe6] border-[#ebdccb]'
          }`}
          id="safety"
        >
          <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
            <div className="text-center max-w-2xl mx-auto mb-14">
              <span className="text-xs font-bold uppercase tracking-wider text-amber-700 dark:text-amber-400 font-mono">
                Controlled Operations
              </span>
              <h2 className="text-3xl sm:text-4xl font-serif font-normal tracking-tight mt-2 text-slate-900 dark:text-white">
                Built for enterprises. Guarded by humans.
              </h2>
              <p
                className={`mt-3 text-xs sm:text-sm ${
                  isDark ? 'text-slate-400' : 'text-stone-600'
                }`}
              >
                Zero autonomous drift. Every workflow operates within explicit
                deterministic boundaries with permanent audit trails.
              </p>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-6">
              {RELIABILITY_PILLARS.map((cap, idx) => (
                <div
                  key={idx}
                  className={`p-6 rounded-3xl border transition-all ${
                    isDark
                      ? 'bg-[#121826] border-[#233048] hover:border-slate-600'
                      : 'bg-white border-[#e5ded3] hover:border-amber-400/80 shadow-xs'
                  }`}
                >
                  <span className="text-[10px] font-mono font-bold uppercase tracking-wider text-amber-700 dark:text-amber-400 block mb-1">
                    {cap.subtitle}
                  </span>
                  <h3 className="text-base font-bold text-slate-900 dark:text-white mb-2">
                    {cap.title}
                  </h3>
                  <p
                    className={`text-xs leading-relaxed ${
                      isDark ? 'text-slate-400' : 'text-stone-600'
                    }`}
                  >
                    {cap.desc}
                  </p>
                  <div className="mt-4 pt-3 border-t border-stone-100 dark:border-[#1e293b]">
                    <span className="text-[10px] font-semibold text-emerald-600 dark:text-emerald-400 flex items-center gap-1">
                      <Check className="w-3 h-3" /> {cap.tag}
                    </span>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </section>

        {/* ── 5. Integration Ecosystem (Real Tested Connectors) ─────────────── */}
        <section
          className="py-20 max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 text-center"
          id="integrations"
        >
          <div className="max-w-2xl mx-auto mb-12">
            <span className="text-xs font-bold uppercase tracking-wider text-amber-700 dark:text-amber-400 font-mono">
              Workspace Connectivity
            </span>
            <h2 className="text-3xl sm:text-4xl font-serif font-normal tracking-tight mt-2 text-slate-900 dark:text-white">
              Connects directly to your everyday tools.
            </h2>
            <p
              className={`mt-2 text-xs sm:text-sm ${
                isDark ? 'text-slate-400' : 'text-stone-600'
              }`}
            >
              Native OAuth2 and webhook connectors configured in seconds.
            </p>
          </div>

          <div className="grid grid-cols-2 sm:grid-cols-4 gap-4 max-w-4xl mx-auto">
            {INTEGRATIONS_CATALOG.map((tool) => (
              <div
                key={tool.id}
                className={`p-4 rounded-2xl border text-left transition-all ${
                  isDark
                    ? 'bg-[#121826] border-[#233048] hover:border-slate-600'
                    : 'bg-white border-[#ebdccb] hover:border-stone-400 shadow-2xs'
                }`}
              >
                <div className="flex items-center gap-2.5 mb-2">
                  <div
                    className={`w-7 h-7 rounded-lg border flex items-center justify-center shrink-0 ${
                      isDark
                        ? 'bg-[#182234] border-[#233048]'
                        : 'bg-stone-50 border-stone-200'
                    }`}
                  >
                    <ToolLogo name={tool.id} className="w-4 h-4" />
                  </div>
                  <span className="font-bold text-xs text-slate-900 dark:text-white">
                    {tool.name}
                  </span>
                </div>
                <p
                  className={`text-[11px] leading-tight ${
                    isDark ? 'text-slate-400' : 'text-stone-500'
                  }`}
                >
                  {tool.desc}
                </p>
              </div>
            ))}
          </div>
        </section>

        {/* ── 6. Transparent Enterprise Pricing ─────────────────────────────── */}
        <section
          className={`py-20 border-t transition-colors ${
            isDark ? 'bg-[#0b0f17] border-[#233048]' : 'bg-[#faf8f5] border-[#ebdccb]'
          }`}
          id="pricing"
        >
          <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
            <div className="text-center max-w-2xl mx-auto mb-12">
              <span className="text-xs font-bold uppercase tracking-wider text-amber-700 dark:text-amber-400 font-mono">
                Predictable Subscription
              </span>
              <h2 className="text-3xl sm:text-4xl font-serif font-normal tracking-tight mt-2 text-slate-900 dark:text-white">
                Simple rates. Transparent capacity.
              </h2>
              <p
                className={`mt-2 text-xs sm:text-sm ${
                  isDark ? 'text-slate-400' : 'text-stone-600'
                }`}
              >
                Start free with no credit card required. Upgrade as your operations grow.
              </p>

              {/* Monthly / Annual Toggle */}
              <div
                className={`mt-6 inline-flex items-center gap-2 p-1 rounded-xl border ${
                  isDark ? 'bg-[#121826] border-[#233048]' : 'bg-white border-[#ebdccb]'
                }`}
              >
                <button
                  onClick={() => setBillingCycle('monthly')}
                  className={`px-4 py-1.5 rounded-lg text-xs font-semibold transition-all cursor-pointer ${
                    billingCycle === 'monthly'
                      ? isDark
                        ? 'bg-[#182234] text-white shadow-xs'
                        : 'bg-stone-900 text-white shadow-xs'
                      : isDark
                      ? 'text-slate-400'
                      : 'text-stone-600'
                  }`}
                >
                  Monthly
                </button>
                <button
                  onClick={() => setBillingCycle('annual')}
                  className={`px-4 py-1.5 rounded-lg text-xs font-semibold transition-all cursor-pointer ${
                    billingCycle === 'annual'
                      ? isDark
                        ? 'bg-[#182234] text-white shadow-xs'
                        : 'bg-stone-900 text-white shadow-xs'
                      : isDark
                      ? 'text-slate-400'
                      : 'text-stone-600'
                  }`}
                >
                  Annual (20% off)
                </button>
              </div>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-3 gap-6 max-w-5xl mx-auto">
              {/* Free Tier */}
              <div
                className={`p-6 sm:p-8 rounded-3xl border flex flex-col justify-between transition-all ${
                  isDark
                    ? 'bg-[#121826] border-[#233048]'
                    : 'bg-white border-[#ebdccb] shadow-2xs'
                }`}
              >
                <div>
                  <span className="text-xs font-bold uppercase tracking-wider text-stone-400 font-mono">
                    Free Tier
                  </span>
                  <div className="mt-4 flex items-baseline gap-1">
                    <span className="text-4xl font-serif font-bold text-slate-900 dark:text-white">
                      $0
                    </span>
                    <span className="text-xs text-stone-400">/ month</span>
                  </div>
                  <p className="text-xs text-stone-500 mt-2">
                    Test autonomous workflows on your personal inbox and tools.
                  </p>

                  <ul className="mt-6 space-y-3 text-xs text-stone-600 dark:text-slate-300">
                    <li className="flex items-center gap-2">
                      <Check className="w-3.5 h-3.5 text-emerald-500" /> 1 Team Seat
                    </li>
                    <li className="flex items-center gap-2">
                      <Check className="w-3.5 h-3.5 text-emerald-500" /> 2 Active Coworker Workflows
                    </li>
                    <li className="flex items-center gap-2">
                      <Check className="w-3.5 h-3.5 text-emerald-500" /> Gmail & Webhook Connectors
                    </li>
                    <li className="flex items-center gap-2">
                      <Check className="w-3.5 h-3.5 text-emerald-500" /> Action Center Approvals
                    </li>
                  </ul>
                </div>

                <div className="mt-8 pt-4 border-t border-stone-100 dark:border-[#182234]">
                  <Link
                    to="/auth/signup"
                    className={`w-full inline-flex items-center justify-center py-2.5 rounded-xl border text-xs font-bold transition-colors ${
                      isDark
                        ? 'border-[#233048] text-white hover:bg-[#182234]'
                        : 'border-stone-300 text-stone-900 hover:bg-stone-100'
                    }`}
                  >
                    Start Free
                  </Link>
                </div>
              </div>

              {/* Starter Plan (Featured) */}
              <div
                className={`p-6 sm:p-8 rounded-3xl border-2 flex flex-col justify-between relative shadow-md transition-all ${
                  isDark
                    ? 'bg-[#121826] border-amber-500'
                    : 'bg-gradient-to-b from-amber-50/50 to-white border-amber-500/80'
                }`}
              >
                <div className="absolute -top-3 left-1/2 -translate-x-1/2 text-[10px] font-bold px-3 py-0.5 rounded-full uppercase tracking-wider text-slate-950 bg-amber-400 font-mono">
                  Most Popular
                </div>
                <div>
                  <span className="text-xs font-bold uppercase tracking-wider text-amber-700 dark:text-amber-400 font-mono">
                    Professional
                  </span>
                  <div className="mt-4 flex items-baseline gap-1">
                    <span className="text-4xl font-serif font-bold text-slate-900 dark:text-white">
                      {billingCycle === 'monthly' ? '$49' : '$39'}
                    </span>
                    <span className="text-xs text-stone-400">/ month</span>
                  </div>
                  <p className="text-xs text-stone-500 mt-2">
                    For operators needing continuous daily operations across all tools.
                  </p>

                  <ul className="mt-6 space-y-3 text-xs text-stone-600 dark:text-slate-300">
                    <li className="flex items-center gap-2">
                      <Check className="w-3.5 h-3.5 text-emerald-500" /> 5 Team Seats
                    </li>
                    <li className="flex items-center gap-2">
                      <Check className="w-3.5 h-3.5 text-emerald-500" /> Unlimited Active Workflows
                    </li>
                    <li className="flex items-center gap-2">
                      <Check className="w-3.5 h-3.5 text-emerald-500" /> Claude 3.5 & GPT-4o Routing
                    </li>
                    <li className="flex items-center gap-2">
                      <Check className="w-3.5 h-3.5 text-emerald-500" /> Automated Cron Scheduling
                    </li>
                    <li className="flex items-center gap-2">
                      <Check className="w-3.5 h-3.5 text-emerald-500" /> Encrypted Key Vault Access
                    </li>
                  </ul>
                </div>

                <div className="mt-8 pt-4 border-t border-stone-100 dark:border-[#182234]">
                  <Link
                    to="/auth/signup"
                    className="w-full inline-flex items-center justify-center py-2.5 rounded-xl text-xs font-bold text-slate-950 bg-amber-400 hover:bg-amber-300 dark:bg-amber-500 dark:hover:bg-amber-400 shadow-xs transition-colors"
                  >
                    Start 14-Day Free Trial
                  </Link>
                </div>
              </div>

              {/* Enterprise */}
              <div
                className={`p-6 sm:p-8 rounded-3xl border flex flex-col justify-between transition-all ${
                  isDark
                    ? 'bg-[#121826] border-[#233048]'
                    : 'bg-white border-[#ebdccb] shadow-2xs'
                }`}
              >
                <div>
                  <span className="text-xs font-bold uppercase tracking-wider text-stone-400 font-mono">
                    Custom Enterprise
                  </span>
                  <div className="mt-4 flex items-baseline gap-1">
                    <span className="text-4xl font-serif font-bold text-slate-900 dark:text-white">
                      Custom
                    </span>
                  </div>
                  <p className="text-xs text-stone-500 mt-2">
                    For enterprise teams needing dedicated VPC isolation and custom ERPs.
                  </p>

                  <ul className="mt-6 space-y-3 text-xs text-stone-600 dark:text-slate-300">
                    <li className="flex items-center gap-2">
                      <Check className="w-3.5 h-3.5 text-emerald-500" /> Unlimited Seats & Workflows
                    </li>
                    <li className="flex items-center gap-2">
                      <Check className="w-3.5 h-3.5 text-emerald-500" /> Dedicated Cloud / VPC Deployment
                    </li>
                    <li className="flex items-center gap-2">
                      <Check className="w-3.5 h-3.5 text-emerald-500" /> Custom NetSuite / SAP Connectors
                    </li>
                    <li className="flex items-center gap-2">
                      <Check className="w-3.5 h-3.5 text-emerald-500" /> 99.99% SLA & Dedicated Support
                    </li>
                  </ul>
                </div>

                <div className="mt-8 pt-4 border-t border-stone-100 dark:border-[#182234]">
                  <a
                    href="#faq"
                    className={`w-full inline-flex items-center justify-center py-2.5 rounded-xl border text-xs font-bold transition-colors ${
                      isDark
                        ? 'border-[#233048] text-white hover:bg-[#182234]'
                        : 'border-stone-300 text-stone-900 hover:bg-stone-100'
                    }`}
                  >
                    Contact Sales
                  </a>
                </div>
              </div>
            </div>
          </div>
        </section>

        {/* ── 7. FAQ ────────────────────────────────────────────────────────── */}
        <section
          className={`py-20 border-t transition-colors ${
            isDark ? 'bg-[#080b11] border-[#233048]' : 'bg-[#f7f3ee] border-[#ebdccb]'
          }`}
          id="faq"
        >
          <div className="max-w-3xl mx-auto px-4 sm:px-6 lg:px-8">
            <div className="text-center mb-10">
              <span className="text-xs font-bold uppercase tracking-wider text-amber-700 dark:text-amber-400 font-mono">
                Common Questions
              </span>
              <h2 className="text-3xl font-serif font-normal tracking-tight mt-2 text-slate-900 dark:text-white">
                Frequently Asked Questions
              </h2>
            </div>

            <div className="space-y-3">
              {faqs.map((faq, idx) => {
                const isOpen = openFaqIndex === idx
                return (
                  <div
                    key={idx}
                    className={`rounded-2xl border overflow-hidden transition-colors shadow-2xs ${
                      isDark
                        ? 'bg-[#121826] border-[#233048]'
                        : 'bg-white border-[#ebdccb]'
                    }`}
                  >
                    <button
                      onClick={() => setOpenFaqIndex(isOpen ? null : idx)}
                      className="w-full p-5 text-left flex items-center justify-between font-serif font-medium text-base cursor-pointer text-slate-900 dark:text-white"
                    >
                      <span>{faq.q}</span>
                      <ChevronDown
                        className={`w-4 h-4 transition-transform duration-200 ${
                          isOpen ? 'rotate-180 text-amber-500' : 'text-stone-400'
                        }`}
                      />
                    </button>
                    {isOpen && (
                      <div className="px-5 pb-5 text-xs sm:text-sm leading-relaxed border-t border-stone-100 dark:border-[#182234] pt-3 text-stone-600 dark:text-slate-400">
                        {faq.a}
                      </div>
                    )}
                  </div>
                )
              })}
            </div>
          </div>
        </section>

        {/* ── 8. Lindy-style Closing CTA ────────────────────────────────────── */}
        <section className="py-20 max-w-4xl mx-auto px-4 sm:px-6 lg:px-8 text-center">
          <div
            className={`rounded-3xl p-8 sm:p-14 border shadow-xl relative overflow-hidden ${
              isDark
                ? 'bg-gradient-to-b from-[#141b2b] to-[#0c101a] border-[#233048] text-white'
                : 'bg-gradient-to-b from-amber-100/60 via-orange-50/40 to-white border-[#ebdccb] text-stone-900'
            }`}
          >
            <h2 className="text-3xl sm:text-4xl md:text-5xl font-serif font-normal tracking-tight">
              Give your AI coworker a job. <br />
              <span className="italic text-amber-700 dark:text-amber-400">
                It'll take it from here.
              </span>
            </h2>
            <p className="text-xs sm:text-sm text-stone-500 dark:text-slate-400 mt-4 max-w-md mx-auto leading-relaxed">
              Create your workspace in seconds. Connect your providers and run your
              first autonomous agentic workflow with 1-click approvals.
            </p>

            <form
              onSubmit={handleCtaSubmit}
              className="mt-8 flex flex-col sm:flex-row items-center justify-center gap-2 max-w-sm mx-auto"
            >
              <input
                type="email"
                value={ctaEmail}
                onChange={(e) => setCtaEmail(e.target.value)}
                placeholder="Enter work email"
                required
                className={`w-full px-4 py-3 rounded-xl border text-xs outline-none transition-all ${
                  isDark
                    ? 'bg-[#1a2336] border-[#2a3854] text-white placeholder:text-slate-500 focus:border-amber-400'
                    : 'bg-white border-[#ebdccb] text-stone-900 placeholder:text-stone-400 focus:border-amber-500 shadow-2xs'
                }`}
              />
              <button
                type="submit"
                className="w-full sm:w-auto px-6 py-3 rounded-xl bg-stone-900 text-white hover:bg-stone-800 dark:bg-amber-500 dark:hover:bg-amber-400 dark:text-slate-950 font-bold text-xs whitespace-nowrap transition-all cursor-pointer shadow-xs"
              >
                Get Started
              </button>
            </form>
          </div>
        </section>
      </main>

      {/* ── 9. Comprehensive Multi-Column Enterprise Footer ───────────────── */}
      <footer
        className={`border-t py-16 transition-colors ${
          isDark
            ? 'bg-[#080b11] border-[#233048] text-slate-400'
            : 'bg-[#faf8f5] border-[#ebdccb] text-stone-600'
        }`}
      >
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="grid grid-cols-2 md:grid-cols-5 gap-8 pb-12 border-b border-stone-200/80 dark:border-[#1e293b] text-xs">
            {/* Col 1: Brand & Bio */}
            <div className="col-span-2">
              <img
                src="/isolatelogo.svg"
                alt="Isolate"
                className="h-7 w-auto max-w-[120px] object-contain dark:brightness-110 mb-4"
              />
              <p className="text-xs text-stone-500 dark:text-slate-400 max-w-sm leading-relaxed mb-4">
                Isolate is an autonomous multi-agent operating system for modern business
                teams. Automate mission-critical workflows with guaranteed human-in-the-loop
                signoffs.
              </p>
              <div className="flex items-center gap-3 text-stone-400 text-xs font-mono">
                <span>SOC2 Type II Aligned</span>
                <span>•</span>
                <span>AES-256 MultiFernet</span>
              </div>
            </div>

            {/* Col 2: AI Coworkers */}
            <div>
              <h4 className="font-bold text-slate-900 dark:text-white uppercase tracking-wider text-[11px] mb-3 font-mono">
                Coworker Roles
              </h4>
              <ul className="space-y-2 text-stone-500 dark:text-slate-400">
                <li>
                  <a href="#pipeline-showcase" className="hover:text-amber-600 transition-colors">
                    Financial Auditor
                  </a>
                </li>
                <li>
                  <a href="#pipeline-showcase" className="hover:text-amber-600 transition-colors">
                    Executive Inbox Lead
                  </a>
                </li>
                <li>
                  <a href="#pipeline-showcase" className="hover:text-amber-600 transition-colors">
                    Campaign Coordinator
                  </a>
                </li>
                <li>
                  <a href="#pipeline-showcase" className="hover:text-amber-600 transition-colors">
                    Patient Triage Intake
                  </a>
                </li>
                <li>
                  <a href="#pipeline-showcase" className="hover:text-amber-600 transition-colors">
                    Operations Manager
                  </a>
                </li>
              </ul>
            </div>

            {/* Col 3: Product Platform */}
            <div>
              <h4 className="font-bold text-slate-900 dark:text-white uppercase tracking-wider text-[11px] mb-3 font-mono">
                Platform
              </h4>
              <ul className="space-y-2 text-stone-500 dark:text-slate-400">
                <li>
                  <a href="#safety" className="hover:text-amber-600 transition-colors">
                    Action Center Gates
                  </a>
                </li>
                <li>
                  <a href="#integrations" className="hover:text-amber-600 transition-colors">
                    Tool Connectors
                  </a>
                </li>
                <li>
                  <a href="#safety" className="hover:text-amber-600 transition-colors">
                    Model Routing
                  </a>
                </li>
                <li>
                  <a href="#safety" className="hover:text-amber-600 transition-colors">
                    Multi-Tenant Vault
                  </a>
                </li>
                <li>
                  <a href="#pricing" className="hover:text-amber-600 transition-colors">
                    Plans & Capacity
                  </a>
                </li>
              </ul>
            </div>

            {/* Col 4: Resources & Security */}
            <div>
              <h4 className="font-bold text-slate-900 dark:text-white uppercase tracking-wider text-[11px] mb-3 font-mono">
                Company & Security
              </h4>
              <ul className="space-y-2 text-stone-500 dark:text-slate-400">
                <li>
                  <a href="#faq" className="hover:text-amber-600 transition-colors">
                    Security Architecture
                  </a>
                </li>
                <li>
                  <a href="#faq" className="hover:text-amber-600 transition-colors">
                    Privacy Policy
                  </a>
                </li>
                <li>
                  <a href="#faq" className="hover:text-amber-600 transition-colors">
                    Terms of Service
                  </a>
                </li>
                <li>
                  <a href="#faq" className="hover:text-amber-600 transition-colors">
                    Support Desk
                  </a>
                </li>
              </ul>
            </div>
          </div>

          <div className="pt-8 flex flex-col sm:flex-row items-center justify-between gap-4 text-xs text-stone-400">
            <p>© 2026 Isolate Technologies Inc. All rights reserved.</p>
            <div className="flex items-center gap-4">
              <Link to="/auth/login" className="hover:underline">
                Sign In
              </Link>
              <Link to="/auth/signup" className="hover:underline font-semibold text-amber-700 dark:text-amber-400">
                Create Free Workspace
              </Link>
            </div>
          </div>
        </div>
      </footer>
    </div>
  )
}
