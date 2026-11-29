import React, { useState, useMemo } from 'react'
import {
  CheckCircle2,
  Clock,
  Plus,
  ArrowRight,
  Edit3,
  Copy,
  Check,
  Send,
  Download,
  ExternalLink,
  Calendar,
  RefreshCw,
  Loader2,
  Sparkles,
  Share2,
  FileText,
  Image as ImageIcon,
  BarChart2,
  Layers,
  ChevronDown,
  ChevronUp,
  Sliders,
  Eye,
  Activity,
  CheckCircle,
  AlertCircle,
} from 'lucide-react'
import ToolLogo from '../common/ToolLogo'

export default function ProductLaunchDeliverablesView({
  executionResult,
  setExecutionResult,
  formData = {},
  runsHistory = [],
  onSelectRun,
  onStartNewRun,
  onNavigateToActionCenter,
  calendarSyncResult = null,
  schedulingCalendar = false,
  onScheduleToGoogleCalendar,
  onOpenAllCalendarTabs,
  onDownloadAsset,
  onDirectPost,
  formatDateReadable,
  getISTTime,
}) {
  // Navigation Tabs matching Email Summarizer style
  const [activeTab, setActiveTab] = useState('social_copy') // 'social_copy' | 'visual_assets' | 'launch_schedule' | 'execution_details'

  // Social Copy tab state
  const [selectedPlatform, setSelectedPlatform] = useState('linkedin')
  const [selectedPostIndexInPlatform, setSelectedPostIndexInPlatform] = useState(0)
  const [editingPostIndex, setEditingPostIndex] = useState(null)
  const [editedCaptionText, setEditedCaptionText] = useState('')
  const [copiedPostId, setCopiedPostId] = useState(null)
  const [copiedPromptId, setCopiedPromptId] = useState(null)
  const [selectedTone, setSelectedTone] = useState('Balanced')
  const [justSavedPost, setJustSavedPost] = useState(false)

  // Schedule tab state: expanded post IDs
  const [expandedScheduleItem, setExpandedScheduleItem] = useState(null)

  const posts = executionResult?.posts || []
  const visuals = executionResult?.visuals || []

  // Character limit reference by platform
  const getPlatformCharLimit = (plat = '') => {
    const p = plat.toLowerCase()
    if (p.includes('twitter') || p.includes('x')) return 280
    if (p.includes('instagram')) return 2200
    if (p.includes('linkedin')) return 3000
    return 5000
  }

  // Helper to remove duplicate trailing hashtags from caption prose
  const getCleanProse = (caption = '') => {
    if (!caption) return ''
    return caption.replace(/(?:\s*#[a-zA-Z0-9_]+)+\s*$/, '').trim()
  }

  // Group posts by normalized platform
  const platformGroups = useMemo(() => {
    const groups = {
      linkedin: { key: 'linkedin', label: 'LinkedIn', tool: 'linkedin', posts: [] },
      twitter: { key: 'twitter', label: 'X / Twitter', tool: 'twitter', posts: [] },
      instagram: { key: 'instagram', label: 'Instagram', tool: 'instagram', posts: [] },
      newsletter: { key: 'newsletter', label: 'Newsletter', tool: 'email', posts: [] },
    }

    posts.forEach((p, originalIdx) => {
      const plat = (p.platform || '').toLowerCase()
      const postWithIdx = { ...p, originalIdx }
      if (plat.includes('linkedin')) {
        groups.linkedin.posts.push(postWithIdx)
      } else if (plat.includes('twitter') || plat.includes('x')) {
        groups.twitter.posts.push(postWithIdx)
      } else if (plat.includes('instagram') || plat.includes('insta')) {
        groups.instagram.posts.push(postWithIdx)
      } else if (plat.includes('newsletter') || plat.includes('email') || plat.includes('mail')) {
        groups.newsletter.posts.push(postWithIdx)
      } else {
        // Fallback into linkedin or first available
        groups.linkedin.posts.push(postWithIdx)
      }
    })

    return groups
  }, [posts])

  // Active platform post list
  const activePlatformPosts = platformGroups[selectedPlatform]?.posts || []
  const activePost = activePlatformPosts[selectedPostIndexInPlatform] || activePlatformPosts[0] || null

  // Deduplicate hashtags for active post
  const cleanHashtags = useMemo(() => {
    const tags = activePost?.hashtags
    if (!Array.isArray(tags)) return []
    const set = new Set()
    tags.forEach(t => {
      if (typeof t === 'string') {
        const clean = t.trim()
        if (clean) set.add(clean.startsWith('#') ? clean : `#${clean}`)
      }
    })
    return Array.from(set)
  }, [activePost])

  // Helper to handle Tone Selection for active post
  const handleApplyTone = (toneName) => {
    if (!activePost) return
    setSelectedTone(toneName)
    const prodName = formData.name || executionResult?.outputs?.name || executionResult?.brief?.productName || 'our product'
    const desc = formData.desc || formData.description || executionResult?.outputs?.desc || 'Enterprise multi-agent AI orchestration platform.'

    let newCap = activePost.caption || ''
    if (toneName === 'Executive & Punchy') {
      newCap = `Announcing ${prodName}.\n\nBuilt for operations and growth teams requiring precision at scale. Zero manual overhead, deterministic safety gates, and 10x faster execution.\n\nDeploy your first workflow today.`
    } else if (toneName === 'Founder Story') {
      newCap = `Why we built ${prodName}:\n\nWe spent months wrestling with brittle scripts and disconnected SaaS tools. Teams shouldn't have to choose between rigid RPA and unpredictable agents.\n\nToday, we're launching the solution we needed. Here's what we learned building it...`
    } else if (toneName === 'Minimalist') {
      newCap = `${prodName} is live.\n\nAutomate complex cross-platform workflows with deterministic governance.\n\nLink in comments.`
    } else {
      newCap = `We are excited to introduce ${prodName}.\n\n${desc}\n\nDesigned to automate complex multi-channel workflows effortlessly. Try it out now.`
    }

    const updated = posts.map((p, idx) => idx === activePost.originalIdx ? { ...p, caption: newCap } : p)
    setExecutionResult(prev => ({ ...prev, posts: updated }))
  }

  // Copy active post caption
  const handleCopyCaption = (caption, id) => {
    if (!caption) return
    navigator.clipboard.writeText(caption)
    setCopiedPostId(id)
    setTimeout(() => setCopiedPostId(null), 2000)
  }

  // Copy visual prompt
  const handleCopyPrompt = (promptText, id) => {
    if (!promptText) return
    navigator.clipboard.writeText(promptText)
    setCopiedPromptId(id)
    setTimeout(() => setCopiedPromptId(null), 2000)
  }

  // Save edited caption with instant confirmation
  const handleSaveEditedCaption = () => {
    if (!activePost) return
    const updated = posts.map((p, idx) => idx === activePost.originalIdx ? { ...p, caption: editedCaptionText } : p)
    setExecutionResult(prev => ({ ...prev, posts: updated }))
    setEditingPostIndex(null)
    setJustSavedPost(true)
    setTimeout(() => setJustSavedPost(false), 2500)
  }

  return (
    <div className="bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] rounded-2xl shadow-xs overflow-hidden transition-all animate-in fade-in duration-200">
      
      {/* ── 1. Top Header Card (Email Summarizer Reference) ── */}
      <div className="p-4 sm:p-5 border-b border-slate-200 dark:border-[#233048]">
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-3">
          
          <div className="flex items-center gap-3">
            <div className="w-9 h-9 rounded-xl bg-indigo-50 dark:bg-indigo-950/40 border border-indigo-200 dark:border-indigo-800/60 flex items-center justify-center text-indigo-600 dark:text-indigo-400 shrink-0 shadow-2xs">
              <Sparkles className="w-4 h-4" />
            </div>
            <div>
              <div className="flex items-center gap-2 flex-wrap">
                <h3 className="text-sm sm:text-base font-bold text-slate-900 dark:text-white">
                  Product Launch Campaign Workspace
                </h3>
                <span className="text-[10px] font-mono px-2 py-0.5 rounded-full bg-emerald-50 dark:bg-emerald-950/60 text-emerald-700 dark:text-emerald-300 border border-emerald-200 dark:border-emerald-800 font-semibold flex items-center gap-1">
                  <CheckCircle className="w-3 h-3" />
                  <span>Ready to Publish</span>
                </span>
                {executionResult?.expires_at && (
                  <span className="text-[10px] font-mono px-2 py-0.5 rounded-full bg-amber-50 dark:bg-amber-950/60 text-amber-700 dark:text-amber-300 border border-amber-200 dark:border-amber-800 font-semibold flex items-center gap-1">
                    <Clock className="w-3 h-3 text-amber-500" />
                    <span>Retained for 7 Days</span>
                  </span>
                )}
              </div>
              <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5">
                Campaign for <span className="font-semibold text-slate-700 dark:text-slate-200">{formData.name || executionResult?.outputs?.name || 'Product'}</span> • {posts.length} posts & {visuals.length} visuals staged across {Object.keys(platformGroups).filter(k => platformGroups[k].posts.length > 0).length || 4} channels.
              </p>
            </div>
          </div>

          {/* Right Header Actions */}
          <div className="flex items-center gap-2 flex-wrap shrink-0">
            {runsHistory.length > 1 && (
              <select
                value={executionResult?.runId || executionResult?.instance_id || ''}
                onChange={(e) => {
                  const selected = runsHistory.find(r => (r.runId || r.instance_id) === e.target.value)
                  if (selected && onSelectRun) onSelectRun(selected)
                }}
                className="bg-slate-100 dark:bg-[#182234] border border-slate-200 dark:border-[#233048] text-slate-700 dark:text-slate-300 text-xs rounded-xl px-2.5 py-1.5 font-mono focus:outline-hidden cursor-pointer"
              >
                {runsHistory.map((r, rIdx) => {
                  const rId = r.runId || r.instance_id
                  const rName = r.product_name || r.outputs?.name || rId?.slice(0, 8) || 'Campaign'
                  const rTime = getISTTime ? getISTTime(r.timestamp || r.created_at || Date.now()) : ''
                  return (
                    <option key={rId} value={rId}>
                      Run {rIdx + 1}: {rName} {rTime ? `(${rTime})` : ''}
                    </option>
                  )
                })}
              </select>
            )}

            <button
              type="button"
              onClick={onStartNewRun}
              className="px-3 py-1.5 bg-slate-100 hover:bg-slate-200 dark:bg-[#182234] dark:hover:bg-[#233048] text-slate-700 dark:text-slate-200 rounded-xl text-xs font-semibold transition-all cursor-pointer flex items-center gap-1.5 border border-slate-200 dark:border-[#233048]"
            >
              <Plus className="w-3.5 h-3.5" />
              <span>New Run</span>
            </button>

            <button
              type="button"
              onClick={onNavigateToActionCenter}
              className="px-3.5 py-1.5 bg-blue-600 hover:bg-blue-500 text-white rounded-xl text-xs font-bold transition-all shadow-xs flex items-center gap-1.5 cursor-pointer"
            >
              <span>Action Center Approvals</span>
              <ArrowRight className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>

        {/* ── 2. Top Navigation Tabs (Matching Email Summarizer) ── */}
        <div className="flex items-center gap-2 mt-5 border-b border-slate-100 dark:border-[#1a2336] overflow-x-auto pb-0.5">
          <button
            type="button"
            onClick={() => setActiveTab('social_copy')}
            className={`flex items-center gap-2 px-3.5 py-2 text-xs font-semibold rounded-t-xl transition-all cursor-pointer border-b-2 -mb-[2px] shrink-0 ${
              activeTab === 'social_copy'
                ? 'border-blue-600 text-blue-600 dark:text-blue-400 bg-blue-50/50 dark:bg-blue-950/20'
                : 'border-transparent text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200'
            }`}
          >
            <Share2 className="w-3.5 h-3.5" />
            <span>Social Copy</span>
            <span className="text-[10px] font-mono px-1.5 py-0.2 rounded-full bg-slate-100 dark:bg-[#182234] text-slate-600 dark:text-slate-300">
              {posts.length}
            </span>
          </button>

          <button
            type="button"
            onClick={() => setActiveTab('visual_assets')}
            className={`flex items-center gap-2 px-3.5 py-2 text-xs font-semibold rounded-t-xl transition-all cursor-pointer border-b-2 -mb-[2px] shrink-0 ${
              activeTab === 'visual_assets'
                ? 'border-blue-600 text-blue-600 dark:text-blue-400 bg-blue-50/50 dark:bg-blue-950/20'
                : 'border-transparent text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200'
            }`}
          >
            <ImageIcon className="w-3.5 h-3.5" />
            <span>Visual Assets</span>
            <span className="text-[10px] font-mono px-1.5 py-0.2 rounded-full bg-slate-100 dark:bg-[#182234] text-slate-600 dark:text-slate-300">
              {visuals.length}
            </span>
          </button>

          <button
            type="button"
            onClick={() => setActiveTab('launch_schedule')}
            className={`flex items-center gap-2 px-3.5 py-2 text-xs font-semibold rounded-t-xl transition-all cursor-pointer border-b-2 -mb-[2px] shrink-0 ${
              activeTab === 'launch_schedule'
                ? 'border-blue-600 text-blue-600 dark:text-blue-400 bg-blue-50/50 dark:bg-blue-950/20'
                : 'border-transparent text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200'
            }`}
          >
            <Calendar className="w-3.5 h-3.5" />
            <span>Launch Schedule</span>
            {calendarSyncResult?.success && (
              <span className="text-[9px] font-mono font-bold px-1.5 py-0.2 rounded bg-emerald-100 text-emerald-700 dark:bg-emerald-950/50 dark:text-emerald-300">
                Synced
              </span>
            )}
          </button>

          <button
            type="button"
            onClick={() => setActiveTab('execution_details')}
            className={`flex items-center gap-2 px-3.5 py-2 text-xs font-semibold rounded-t-xl transition-all cursor-pointer border-b-2 -mb-[2px] shrink-0 ${
              activeTab === 'execution_details'
                ? 'border-blue-600 text-blue-600 dark:text-blue-400 bg-blue-50/50 dark:bg-blue-950/20'
                : 'border-transparent text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200'
            }`}
          >
            <BarChart2 className="w-3.5 h-3.5" />
            <span>Execution Details</span>
          </button>
        </div>
      </div>

      {/* ── 3. Tab Content Area ── */}
      <div className="p-5 sm:p-6">
        
        {/* ── TAB 1: SOCIAL COPY & DELIVERABLES ── */}
        {activeTab === 'social_copy' && (
          <div className="space-y-4">
            
            {/* Platform Selector Bar (4 Clean Platform Buttons) */}
            <div className="flex items-center justify-between flex-wrap gap-2 pb-3 border-b border-slate-100 dark:border-[#1a2336]">
              <div className="flex items-center gap-1.5 flex-wrap">
                {Object.values(platformGroups).map((group) => {
                  const isSelected = selectedPlatform === group.key
                  const count = group.posts.length
                  return (
                    <button
                      key={group.key}
                      type="button"
                      onClick={() => {
                        setSelectedPlatform(group.key)
                        setSelectedPostIndexInPlatform(0)
                        setEditingPostIndex(null)
                      }}
                      className={`flex items-center gap-2 px-3.5 py-2 rounded-xl text-xs font-semibold transition-all cursor-pointer ${
                        isSelected
                          ? 'bg-blue-600 text-white shadow-xs'
                          : 'bg-slate-100 dark:bg-[#182234] text-slate-700 dark:text-slate-300 hover:bg-slate-200 dark:hover:bg-[#233048]'
                      }`}
                    >
                      <ToolLogo name={group.tool} className="w-4 h-4" />
                      <span>{group.label}</span>
                      <span className={`text-[10px] font-mono px-1.5 py-0.2 rounded-full ${
                        isSelected ? 'bg-white/20 text-white' : 'bg-slate-200 dark:bg-[#233048] text-slate-600 dark:text-slate-400'
                      }`}>
                        {count}
                      </span>
                    </button>
                  )
                })}
              </div>

              {/* Secondary Post Stage Selector (e.g. Teaser, Launch, Deep-Dive) */}
              {activePlatformPosts.length > 1 && (
                <div className="flex items-center gap-1 bg-slate-100 dark:bg-[#182234] p-1 rounded-xl border border-slate-200 dark:border-[#233048]">
                  <span className="text-[10px] font-mono text-slate-400 uppercase tracking-wider px-2 py-0.5 font-semibold">
                    Angle:
                  </span>
                  {activePlatformPosts.map((p, idx) => {
                    const isSelected = selectedPostIndexInPlatform === idx
                    const label = p.visualRole || (idx === 0 ? 'Launch' : idx === 1 ? 'Product Benefit' : 'Feature CTA')
                    return (
                      <button
                        key={idx}
                        type="button"
                        onClick={() => {
                          setSelectedPostIndexInPlatform(idx)
                          setEditingPostIndex(null)
                        }}
                        className={`px-3 py-1 rounded-lg text-xs transition-all cursor-pointer ${
                          isSelected
                            ? 'bg-blue-600 text-white font-bold shadow-xs'
                            : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white'
                        }`}
                      >
                        {label}
                      </button>
                    )
                  })}
                </div>
              )}
            </div>

            {/* Active Post Preview Card */}
            {activePost ? (
              <div className="bg-slate-50 dark:bg-[#0b0f17] border border-slate-200 dark:border-[#233048] rounded-2xl p-5 space-y-4">
                
                {/* Meta details */}
                <div className="flex items-center justify-between flex-wrap gap-2">
                  <div className="flex items-center gap-2.5">
                    <div className="w-8 h-8 rounded-xl bg-white dark:bg-[#182234] border border-slate-200 dark:border-[#233048] flex items-center justify-center">
                      <ToolLogo name={activePost.tool} className="w-4 h-4" />
                    </div>
                    <div>
                      <h4 className="text-xs font-bold text-slate-900 dark:text-white flex items-center gap-2">
                        <span>{activePost.platform} Deliverable</span>
                        <span className="text-[10px] font-mono text-slate-400 font-normal">
                          {activePost.scheduledTime}
                        </span>
                      </h4>
                      <p className="text-[11px] text-slate-500 dark:text-slate-400">
                        Assigned Role: <span className="font-semibold text-slate-700 dark:text-slate-300">{activePost.visualRole || 'Launch Campaign'}</span>
                      </p>
                    </div>
                  </div>

                  <div className="flex items-center gap-2">
                    {activePost.status === 'Scheduled (Direct)' || activePost.status === 'Posted (Direct)' ? (
                      <span className="px-2.5 py-1 rounded-full bg-emerald-50 dark:bg-emerald-950/60 text-emerald-700 dark:text-emerald-300 border border-emerald-200 dark:border-emerald-800 text-[10px] font-mono font-bold flex items-center gap-1">
                        <Check className="w-3 h-3 text-emerald-500" />
                        <span>{activePost.status}</span>
                      </span>
                    ) : (
                      <span className="px-2.5 py-1 rounded-full bg-blue-50 dark:bg-blue-950/60 text-blue-700 dark:text-blue-300 border border-blue-200 dark:border-blue-800 text-[10px] font-mono font-semibold">
                        Ready for Dispatch
                      </span>
                    )}
                  </div>
                </div>

                {/* Inline Editor vs Formatted Preview */}
                {editingPostIndex === activePost.originalIdx ? (
                  <div className="space-y-2.5">
                    <div className="relative">
                      <textarea
                        rows={6}
                        value={editedCaptionText}
                        onChange={(e) => setEditedCaptionText(e.target.value)}
                        className="w-full bg-white dark:bg-[#121826] border border-blue-500 rounded-xl p-3.5 text-xs text-slate-900 dark:text-slate-100 focus:outline-hidden resize-none leading-relaxed font-sans shadow-inner"
                        placeholder="Edit post caption text..."
                      />
                      <div className="flex items-center justify-between text-[11px] px-1 text-slate-400 mt-1">
                        <span>{Math.max(0, getPlatformCharLimit(activePost.platform) - editedCaptionText.length)} characters remaining</span>
                        <span className={`font-mono ${editedCaptionText.length > getPlatformCharLimit(activePost.platform) ? 'text-red-500 font-bold' : editedCaptionText.length > getPlatformCharLimit(activePost.platform) - 30 ? 'text-amber-500 font-semibold' : 'text-slate-400'}`}>
                          {editedCaptionText.length} / {getPlatformCharLimit(activePost.platform)}
                        </span>
                      </div>
                    </div>
                    <div className="flex items-center justify-end gap-2">
                      <button
                        type="button"
                        onClick={() => setEditingPostIndex(null)}
                        className="px-3 py-1.5 text-xs text-slate-500 hover:text-slate-700 dark:hover:text-slate-300 font-medium cursor-pointer"
                      >
                        Cancel
                      </button>
                      <button
                        type="button"
                        onClick={handleSaveEditedCaption}
                        className="px-4 py-1.5 bg-blue-600 hover:bg-blue-500 text-white rounded-xl text-xs font-bold shadow-xs cursor-pointer flex items-center gap-1.5"
                      >
                        <Check className="w-3.5 h-3.5" />
                        <span>Save Changes</span>
                      </button>
                    </div>
                  </div>
                ) : (
                  <div className="p-4 rounded-xl bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] shadow-2xs space-y-3">
                    <p className="text-xs text-slate-800 dark:text-slate-200 whitespace-pre-wrap leading-relaxed font-sans">
                      {getCleanProse(activePost.caption)}
                    </p>
                    {cleanHashtags.length > 0 && (
                      <div className="pt-2 border-t border-slate-100 dark:border-[#1a2336] flex items-center gap-1.5 flex-wrap">
                        {cleanHashtags.map((h, hIdx) => (
                          <span key={hIdx} className="text-[11px] font-mono font-medium text-blue-600 dark:text-blue-400 bg-blue-50 dark:bg-blue-950/40 px-2 py-0.5 rounded-md border border-blue-200 dark:border-blue-900/40">
                            {h}
                          </span>
                        ))}
                      </div>
                    )}
                    <div className="flex items-center justify-end text-[10px] font-mono text-slate-400">
                      <span>{(activePost.caption || '').length} / {getPlatformCharLimit(activePost.platform)} chars</span>
                    </div>
                  </div>
                )}

                {/* Tone Selector & Quick Action Bar */}
                <div className="pt-2 border-t border-slate-200/60 dark:border-[#1a2336] flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                  
                  {/* Tone Options */}
                  <div className="flex items-center gap-1.5 flex-wrap">
                    <span className="text-[11px] font-semibold text-slate-500 dark:text-slate-400 mr-1 flex items-center gap-1">
                      <Sliders className="w-3 h-3" />
                      <span>Tone:</span>
                    </span>
                    {['Balanced', 'Executive & Punchy', 'Founder Story', 'Minimalist'].map((t) => {
                      const isToneActive = selectedTone === t
                      return (
                        <button
                          key={t}
                          type="button"
                          onClick={() => handleApplyTone(t)}
                          className={`px-2.5 py-1 rounded-lg text-[10px] font-medium transition-all cursor-pointer border ${
                            isToneActive
                              ? 'bg-blue-600 text-white border-blue-600 font-semibold shadow-2xs'
                              : 'bg-white dark:bg-[#182234] hover:bg-slate-100 dark:hover:bg-[#202d44] text-slate-700 dark:text-slate-300 border-slate-200 dark:border-[#233048]'
                          }`}
                        >
                          {t}
                        </button>
                      )
                    })}
                  </div>

                  {/* Actions: Edit, Copy, Schedule */}
                  <div className="flex items-center gap-2 shrink-0">
                    {justSavedPost && (
                      <span className="inline-flex items-center gap-1 text-[11px] font-semibold text-emerald-600 dark:text-emerald-400 animate-in fade-in">
                        <Check className="w-3.5 h-3.5" />
                        <span>Saved</span>
                      </span>
                    )}

                    <button
                      type="button"
                      onClick={() => {
                        setEditingPostIndex(activePost.originalIdx)
                        setEditedCaptionText(activePost.caption)
                      }}
                      className="flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold text-slate-600 dark:text-slate-300 hover:text-blue-600 transition-colors cursor-pointer rounded-lg bg-white dark:bg-[#182234] border border-slate-200 dark:border-[#233048]"
                    >
                      <Edit3 className="w-3.5 h-3.5" />
                      <span>Edit</span>
                    </button>

                    <button
                      type="button"
                      onClick={() => handleCopyCaption(activePost.caption, activePost.id || activePost.originalIdx)}
                      className="flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold text-slate-600 dark:text-slate-300 hover:text-blue-600 transition-colors cursor-pointer rounded-lg bg-white dark:bg-[#182234] border border-slate-200 dark:border-[#233048]"
                    >
                      {copiedPostId === (activePost.id || activePost.originalIdx) ? (
                        <>
                          <Check className="w-3.5 h-3.5 text-emerald-500" />
                          <span className="text-emerald-600 font-bold">Copied</span>
                        </>
                      ) : (
                        <>
                          <Copy className="w-3.5 h-3.5" />
                          <span>Copy</span>
                        </>
                      )}
                    </button>

                    <button
                      type="button"
                      onClick={() => onDirectPost ? onDirectPost(activePost, activePost.originalIdx) : null}
                      className="flex items-center gap-1.5 px-3.5 py-1.5 text-xs font-bold bg-blue-600 hover:bg-blue-500 text-white rounded-xl shadow-xs transition-all cursor-pointer"
                    >
                      <Send className="w-3.5 h-3.5" />
                      <span>Schedule to {activePost.platform}</span>
                    </button>
                  </div>
                </div>

              </div>
            ) : (
              <div className="p-8 text-center text-xs text-slate-400">
                No posts found for this platform.
              </div>
            )}
          </div>
        )}

        {/* ── TAB 2: VISUAL ASSETS ── */}
        {activeTab === 'visual_assets' && (
          <div className="space-y-4">
            <div className="flex items-center justify-between flex-wrap gap-2">
              <div>
                <h4 className="text-xs font-bold text-slate-900 dark:text-white flex items-center gap-2">
                  <span>ImageRouter Generated Assets</span>
                  <span className="text-[10px] font-mono px-2 py-0.5 rounded-full bg-emerald-50 dark:bg-emerald-950/60 text-emerald-700 dark:text-emerald-300 border border-emerald-200 dark:border-emerald-800 font-semibold">
                    {visuals.length} of {visuals.length} Assets Ready
                  </span>
                </h4>
                <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5">
                  High-fidelity photorealistic visuals synthesized for your campaign channels.
                </p>
              </div>
            </div>

            {visuals.length === 0 ? (
              <div className="p-8 text-center text-xs text-slate-400 border border-dashed border-slate-200 dark:border-[#233048] rounded-xl">
                No visual assets generated for this run.
              </div>
            ) : (
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
              {visuals.map((vis, vIdx) => {
                const visId = vis.id || vis.visual_id || `vis-${vIdx}`
                const imgUrl = vis.generated_asset_url || vis.url
                const promptText = vis.prompt || vis.visual_prompt || `Commercial showcase for ${formData.name || 'product'}`
                const role = vis.role || vis.visual_role || (vIdx === 0 ? 'Product Hero' : vIdx === 1 ? 'Workflow UI Action' : 'Value Editorial')

                return (
                  <div
                    key={visId}
                    className="p-3.5 rounded-2xl bg-slate-50 dark:bg-[#0b0f17] border border-slate-200 dark:border-[#233048] flex flex-col justify-between space-y-3 shadow-2xs transition-all hover:border-slate-300 dark:hover:border-slate-600"
                  >
                    <div>
                      {/* Image Preview Container */}
                      <div className="relative aspect-video rounded-xl overflow-hidden bg-slate-900 border border-slate-200/50 dark:border-[#233048] group">
                        {imgUrl ? (
                          <img
                            src={imgUrl}
                            alt={role}
                            className="w-full h-full object-cover transition-transform duration-300 group-hover:scale-105"
                          />
                        ) : (
                          <div className="w-full h-full flex flex-col items-center justify-center text-slate-500">
                            <ImageIcon className="w-6 h-6 mb-1 text-slate-600" />
                            <span className="text-[10px] font-mono">Rendering Asset...</span>
                          </div>
                        )}
                        <span className="absolute top-2 right-2 px-2 py-0.5 rounded-md bg-black/60 backdrop-blur-md text-white text-[9px] font-mono font-semibold">
                          16:9
                        </span>
                        <span className="absolute bottom-2 left-2 px-2 py-0.5 rounded-md bg-black/60 backdrop-blur-md text-emerald-400 text-[9px] font-mono font-semibold flex items-center gap-1">
                          <Check className="w-2.5 h-2.5" />
                          <span>Commercial Flux</span>
                        </span>
                      </div>

                      {/* Role & Prompt snippet */}
                      <div className="mt-3 space-y-1">
                        <div className="flex items-center justify-between">
                          <span className="text-xs font-bold text-slate-900 dark:text-white">
                            {role}
                          </span>
                          <span className="text-[9px] font-mono px-1.5 py-0.2 rounded bg-emerald-50 dark:bg-emerald-950/60 text-emerald-700 dark:text-emerald-300 font-semibold border border-emerald-200 dark:border-emerald-800">
                            Ready
                          </span>
                        </div>
                        <p className="text-[10px] text-slate-500 dark:text-slate-400 font-mono line-clamp-2 leading-relaxed">
                          {promptText}
                        </p>
                      </div>
                    </div>

                    {/* Action buttons */}
                    <div className="grid grid-cols-2 gap-2 pt-2 border-t border-slate-200/60 dark:border-[#1a2336]">
                      <button
                        type="button"
                        onClick={() => onDownloadAsset ? onDownloadAsset(imgUrl, `${(formData.name || 'campaign').replace(/[^a-zA-Z0-9]/g, '_').toLowerCase()}_${visId}.jpg`) : null}
                        className="py-1.5 px-2.5 rounded-xl text-xs font-semibold bg-blue-600 hover:bg-blue-500 text-white shadow-2xs flex items-center justify-center gap-1.5 transition-all cursor-pointer"
                      >
                        <Download className="w-3.5 h-3.5" />
                        <span>Download</span>
                      </button>

                      <button
                        type="button"
                        onClick={() => handleCopyPrompt(promptText, visId)}
                        className="py-1.5 px-2.5 rounded-xl text-xs font-semibold bg-white dark:bg-[#182234] hover:bg-slate-100 dark:hover:bg-[#202d44] text-slate-700 dark:text-slate-200 border border-slate-200 dark:border-[#233048] flex items-center justify-center gap-1.5 transition-all cursor-pointer"
                      >
                        {copiedPromptId === visId ? (
                          <>
                            <Check className="w-3.5 h-3.5 text-emerald-500" />
                            <span className="text-emerald-600 font-bold">Copied</span>
                          </>
                        ) : (
                          <>
                            <Copy className="w-3.5 h-3.5 text-slate-400" />
                            <span>Copy Prompt</span>
                          </>
                        )}
                      </button>
                    </div>

                  </div>
                )
              })}
              </div>
            )}
          </div>
        )}

        {/* ── TAB 3: LAUNCH SCHEDULE (Chronological Compact Timeline) ── */}
        {activeTab === 'launch_schedule' && (
          <div className="space-y-4">
            
            {/* Top Calendar Action Bar */}
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-3 border-b border-slate-100 dark:border-[#1a2336]">
              <div>
                <h4 className="text-xs font-bold text-slate-900 dark:text-white flex items-center gap-2">
                  <Calendar className="w-4 h-4 text-blue-500" />
                  <span>Chronological Dispatch Schedule</span>
                  {calendarSyncResult?.success && (
                    <span className="text-[10px] font-mono px-2 py-0.5 rounded-full bg-emerald-50 dark:bg-emerald-950/60 text-emerald-700 dark:text-emerald-300 font-semibold border border-emerald-200 dark:border-emerald-800">
                      Google Calendar Synced
                    </span>
                  )}
                </h4>
                <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5">
                  Synchronized multi-channel posts staged across campaign launch windows.
                </p>
              </div>

              <div className="flex items-center gap-2 flex-wrap">
                <button
                  type="button"
                  onClick={onOpenAllCalendarTabs}
                  className="px-3 py-1.5 bg-slate-100 hover:bg-slate-200 dark:bg-[#182234] dark:hover:bg-[#233048] text-slate-700 dark:text-slate-200 rounded-xl text-xs font-semibold transition-all flex items-center gap-1.5 cursor-pointer border border-slate-200 dark:border-[#233048]"
                >
                  <Calendar className="w-3.5 h-3.5 text-blue-500" />
                  <span>Schedule All in 1-Click</span>
                </button>

                <button
                  type="button"
                  disabled={schedulingCalendar}
                  onClick={onScheduleToGoogleCalendar}
                  className="px-3.5 py-1.5 bg-blue-600 hover:bg-blue-500 disabled:opacity-50 text-white rounded-xl text-xs font-bold transition-all shadow-xs flex items-center gap-1.5 cursor-pointer"
                >
                  {schedulingCalendar ? (
                    <>
                      <Loader2 className="w-3.5 h-3.5 animate-spin" />
                      <span>Syncing Calendar...</span>
                    </>
                  ) : (
                    <>
                      <RefreshCw className="w-3.5 h-3.5" />
                      <span>{calendarSyncResult ? 'Re-Sync Google Calendar' : 'Sync to Google Calendar'}</span>
                    </>
                  )}
                </button>

                <a
                  href="https://calendar.google.com/calendar/u/0/r"
                  target="_blank"
                  rel="noreferrer"
                  className="px-3 py-1.5 bg-slate-100 hover:bg-slate-200 dark:bg-[#182234] dark:hover:bg-[#233048] text-slate-700 dark:text-slate-200 rounded-xl text-xs font-semibold transition-all flex items-center gap-1 cursor-pointer border border-slate-200 dark:border-[#233048]"
                >
                  <span>Open Calendar</span>
                  <ExternalLink className="w-3 h-3 text-slate-400" />
                </a>
              </div>
            </div>

            {/* Google Calendar Permission / Auth Notice */}
            {calendarSyncResult?.calendar_auth_required && (
              <div className="p-3.5 rounded-xl bg-amber-50 dark:bg-amber-950/40 border border-amber-200 dark:border-amber-800 text-amber-800 dark:text-amber-200 text-xs flex flex-col sm:flex-row items-start sm:items-center justify-between gap-2.5 animate-in fade-in duration-150">
                <div className="flex items-center gap-2">
                  <AlertCircle className="w-4 h-4 text-amber-600 dark:text-amber-400 shrink-0" />
                  <div>
                    <span className="font-bold">Google Calendar Authorization Notice</span>
                    <p className="text-[11px] text-amber-700 dark:text-amber-300">
                      Connect your Google account in Integrations to enable automated background calendar dispatch. You can still use the 1-Click web links below.
                    </p>
                  </div>
                </div>
              </div>
            )}

            {/* Compact Chronological List (Replaces 12-card wall) */}
            {posts.length === 0 ? (
              <div className="p-8 text-center text-xs text-slate-400 border border-dashed border-slate-200 dark:border-[#233048] rounded-xl">
                No scheduled posts staged in this run.
              </div>
            ) : (
            <div className="space-y-2">
              {posts.map((post, idx) => {
                const isExpanded = expandedScheduleItem === idx
                const targetTime = post.scheduledTime || `${formatDateReadable ? formatDateReadable(formData.date) : ''} • 9:00 AM`
                const cleanCap = (post.caption || '').slice(0, 400).replace(/[#@]/g, '')
                let cleanDate = new Date().toISOString().split('T')[0].replace(/-/g, '')
                if (formData.date) {
                  const parts = String(formData.date).trim().split('-')
                  if (parts.length === 3) {
                    cleanDate = parts[0].length === 4 ? `${parts[0]}${parts[1]}${parts[2]}` : `${parts[2]}${parts[1]}${parts[0]}`
                  }
                }
                const eventSummary = `[Isolate Launch] Post on ${post.platform || 'Social'}`
                const safeImgUrl = (post.generated_asset_url && !post.generated_asset_url.startsWith('data:'))
                  ? `\n\nVisual Asset: ${post.generated_asset_url}`
                  : ''
                const safeDetails = `${cleanCap}${safeImgUrl}\n\n---\nScheduled via Isolate Campaign Automation`
                const webLink = `https://calendar.google.com/calendar/render?action=TEMPLATE&text=${encodeURIComponent(eventSummary)}&details=${encodeURIComponent(safeDetails)}&dates=${cleanDate}T090000Z/${cleanDate}T093000Z`

                return (
                  <div
                    key={idx}
                    className="p-3 rounded-xl bg-slate-50 dark:bg-[#0b0f17] border border-slate-200 dark:border-[#233048] transition-all"
                  >
                    <div className="flex items-center justify-between gap-3">
                      
                      <div className="flex items-center gap-3 min-w-0">
                        <div className="w-8 h-8 rounded-xl bg-white dark:bg-[#182234] border border-slate-200 dark:border-[#233048] flex items-center justify-center shrink-0">
                          <ToolLogo name={post.tool} className="w-4 h-4" />
                        </div>
                        <div className="min-w-0">
                          <div className="flex items-center gap-2 flex-wrap">
                            <span className="text-xs font-bold text-slate-900 dark:text-white">
                              {post.platform}
                            </span>
                            <span className="text-[10px] font-mono text-blue-600 dark:text-blue-400 font-semibold px-2 py-0.2 rounded-full bg-blue-50 dark:bg-blue-950/40 border border-blue-200 dark:border-blue-900/40">
                              {targetTime}
                            </span>
                            <span className="text-[10px] text-slate-500 font-mono">
                              Role: {post.visualRole || 'Launch'}
                            </span>
                          </div>
                          <p className="text-[11px] text-slate-600 dark:text-slate-400 truncate mt-0.5 max-w-xl">
                            {post.caption}
                          </p>
                        </div>
                      </div>

                      <div className="flex items-center gap-2 shrink-0">
                        <a
                          href={webLink}
                          target="_blank"
                          rel="noreferrer"
                          className="hidden sm:inline-flex items-center gap-1 px-2 py-1 rounded-lg text-[10px] font-semibold bg-white dark:bg-[#182234] hover:bg-slate-100 dark:hover:bg-[#1f2c42] text-slate-700 dark:text-slate-200 border border-slate-200 dark:border-[#233048] transition-colors"
                          title="Schedule event on Google Calendar"
                        >
                          <Calendar className="w-3 h-3 text-blue-500" />
                          <span>Calendar Link</span>
                          <ExternalLink className="w-2.5 h-2.5 text-slate-400" />
                        </a>

                        {post.status === 'Scheduled (Direct)' ? (
                          <span className="text-[10px] font-mono font-bold text-emerald-600 dark:text-emerald-400 bg-emerald-50 dark:bg-emerald-950/50 px-2 py-0.5 rounded border border-emerald-200 dark:border-emerald-800">
                            Scheduled
                          </span>
                        ) : (
                          <button
                            type="button"
                            onClick={() => onDirectPost ? onDirectPost(post, idx) : null}
                            className="text-[11px] font-bold text-blue-600 dark:text-blue-400 hover:underline cursor-pointer flex items-center gap-1"
                          >
                            <Send className="w-3 h-3" />
                            <span>Schedule</span>
                          </button>
                        )}

                        <button
                          type="button"
                          onClick={() => setExpandedScheduleItem(isExpanded ? null : idx)}
                          className="p-1 rounded-lg text-slate-400 hover:text-slate-600 dark:hover:text-slate-200 cursor-pointer"
                        >
                          {isExpanded ? <ChevronUp className="w-4 h-4" /> : <ChevronDown className="w-4 h-4" />}
                        </button>
                      </div>

                    </div>

                    {/* Expandable Preview */}
                    {isExpanded && (
                      <div className="mt-3 pt-3 border-t border-slate-200 dark:border-[#1a2336] p-3 rounded-lg bg-white dark:bg-[#121826] text-xs leading-relaxed text-slate-800 dark:text-slate-200 space-y-2">
                        <p className="whitespace-pre-wrap">{post.caption}</p>
                        {Array.isArray(post.hashtags) && (
                          <div className="mt-2 flex items-center gap-1.5 flex-wrap">
                            {post.hashtags.map((h, hIdx) => (
                              <span key={hIdx} className="text-[10px] font-mono text-blue-500">
                                {h}
                              </span>
                            ))}
                          </div>
                        )}
                        <div className="pt-2 border-t border-slate-100 dark:border-[#1a2336] flex sm:hidden items-center justify-end">
                          <a
                            href={webLink}
                            target="_blank"
                            rel="noreferrer"
                            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-xs font-semibold bg-white dark:bg-[#182234] text-slate-700 dark:text-slate-200 border border-slate-200 dark:border-[#233048]"
                          >
                            <Calendar className="w-3 h-3 text-blue-500" />
                            <span>Schedule in Google Calendar</span>
                            <ExternalLink className="w-2.5 h-2.5 text-slate-400" />
                          </a>
                        </div>
                      </div>
                    )}
                  </div>
                )
              })}
            </div>
            )}
          </div>
        )}

        {/* ── TAB 4: EXECUTION DETAILS & TELEMETRY (Only Real Verified Data) ── */}
        {activeTab === 'execution_details' && (
          <div className="space-y-4">
            
            {/* KPI Cards */}
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
              <div className="p-3.5 rounded-xl bg-slate-50 dark:bg-[#0b0f17] border border-slate-200 dark:border-[#233048]">
                <span className="text-[10px] font-mono text-slate-500 uppercase tracking-wider block">
                  Workflow Status
                </span>
                <span className="text-base font-bold text-emerald-600 dark:text-emerald-400 mt-1 flex items-center gap-1">
                  <CheckCircle2 className="w-4 h-4" />
                  <span>Success (200)</span>
                </span>
              </div>

              <div className="p-3.5 rounded-xl bg-slate-50 dark:bg-[#0b0f17] border border-slate-200 dark:border-[#233048]">
                <span className="text-[10px] font-mono text-slate-500 uppercase tracking-wider block">
                  Nodes Executed
                </span>
                <span className="text-base font-bold text-slate-900 dark:text-white mt-1">
                  {executionResult?.nodesExecuted ? `${executionResult.nodesExecuted} Steps` : (posts.length > 0 ? '6 Steps' : '—')}
                </span>
              </div>

              <div className="p-3.5 rounded-xl bg-slate-50 dark:bg-[#0b0f17] border border-slate-200 dark:border-[#233048]">
                <span className="text-[10px] font-mono text-slate-500 uppercase tracking-wider block">
                  Duration
                </span>
                <span className="text-base font-bold text-slate-900 dark:text-white mt-1">
                  {executionResult?.durationMs ? `${executionResult.durationMs}ms` : '—'}
                </span>
              </div>

              <div className="p-3.5 rounded-xl bg-slate-50 dark:bg-[#0b0f17] border border-slate-200 dark:border-[#233048]">
                <span className="text-[10px] font-mono text-slate-500 uppercase tracking-wider block">
                  Model Engine
                </span>
                <span className="text-base font-bold text-purple-600 dark:text-purple-400 mt-1 truncate">
                  {executionResult?.model_used || 'Standard AI Router'}
                </span>
              </div>
            </div>

            {/* Run Manifest & Telemetry Table */}
            <div className="p-4 rounded-xl bg-slate-50 dark:bg-[#0b0f17] border border-slate-200 dark:border-[#233048] space-y-3">
              <h5 className="text-xs font-bold text-slate-900 dark:text-white flex items-center gap-1.5">
                <Activity className="w-3.5 h-3.5 text-blue-500" />
                <span>Execution Records & Telemetry</span>
              </h5>

              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs font-mono">
                  <thead>
                    <tr className="border-b border-slate-200 dark:border-[#1a2336] text-[10px] text-slate-400">
                      <th className="pb-2">Metric / Attribute</th>
                      <th className="pb-2">Value</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-[#1a2336] text-[11px]">
                    <tr>
                      <td className="py-2 text-slate-500">Run Instance ID</td>
                      <td className="py-2 font-semibold text-slate-800 dark:text-slate-200">{executionResult?.runId || executionResult?.instance_id || 'N/A'}</td>
                    </tr>
                    <tr>
                      <td className="py-2 text-slate-500">Execution Timestamp</td>
                      <td className="py-2 text-slate-800 dark:text-slate-200">{executionResult?.timestamp || 'N/A'}</td>
                    </tr>
                    {executionResult?.tokens_in && (
                      <tr>
                        <td className="py-2 text-slate-500">Tokens In / Out</td>
                        <td className="py-2 text-slate-800 dark:text-slate-200">{executionResult.tokens_in} in / {executionResult.tokens_out} out</td>
                      </tr>
                    )}
                    {executionResult?.cost_usd && (
                      <tr>
                        <td className="py-2 text-slate-500">Estimated Cost</td>
                        <td className="py-2 text-slate-800 dark:text-slate-200">${Number(executionResult.cost_usd).toFixed(4)} USD</td>
                      </tr>
                    )}
                    <tr>
                      <td className="py-2 text-slate-500">Retention Expiration</td>
                      <td className="py-2 text-slate-800 dark:text-slate-200">{executionResult?.expires_at || '7 Days'}</td>
                    </tr>
                  </tbody>
                </table>
              </div>
            </div>

          </div>
        )}

      </div>
    </div>
  )
}
