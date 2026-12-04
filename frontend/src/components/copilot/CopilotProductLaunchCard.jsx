import React, { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import {
  Rocket, ArrowUpRight, Loader2, Calendar,
  ArrowLeft, ArrowRight, Copy, Check, RotateCcw, Download
} from 'lucide-react'
import ToolLogo from '../common/ToolLogo'

const CHANNEL_OPTIONS = [
  { id: 'LinkedIn', label: 'LinkedIn', tool: 'linkedin' },
  { id: 'X / Twitter', label: 'X / Twitter', tool: 'twitter' },
  { id: 'Instagram', label: 'Instagram', tool: 'instagram' },
  { id: 'YouTube', label: 'YouTube', tool: 'youtube' },
  { id: 'Newsletter', label: 'Newsletter', tool: 'gmail' },
]

function getPlatformCharLimit(plat = '') {
  const p = plat.toLowerCase()
  if (p.includes('twitter') || p === 'x') return 280
  if (p.includes('instagram')) return 2200
  if (p.includes('linkedin')) return 3000
  return 5000
}

export default function CopilotProductLaunchCard({
  api,
  initialResult = null,
  onCompleted,
}) {
  const navigate = useNavigate()
  const [productName, setProductName] = useState('')
  const [description, setDescription] = useState('')
  const [launchDate, setLaunchDate] = useState(() => new Date(Date.now() + 86400000).toISOString().split('T')[0])
  const [channels, setChannels] = useState(['LinkedIn', 'X / Twitter', 'Instagram'])
  const [submitting, setSubmitting] = useState(false)
  const [statusLabel, setStatusLabel] = useState('')
  const [error, setError] = useState('')
  const [result, setResult] = useState(initialResult)

  // Interactive card deck state
  const [currentIndex, setCurrentIndex] = useState(0)
  const [copiedId, setCopiedId] = useState(null)
  const [editingIdx, setEditingIdx] = useState(null)
  const [editedCaption, setEditedCaption] = useState('')
  const [schedulingCal, setSchedulingCal] = useState(false)
  const [savingRevision, setSavingRevision] = useState(false)
  const [toast, setToast] = useState('')

  const toggleChannel = (ch) => {
    setChannels(prev => prev.includes(ch) ? (prev.length > 1 ? prev.filter(c => c !== ch) : prev) : [...prev, ch])
  }

  const showToast = (msg) => {
    setToast(msg)
    setTimeout(() => setToast(''), 3000)
  }

  async function handleGenerate(e) {
    e.preventDefault()
    if (!productName.trim() || !description.trim()) {
      setError('Please enter both the product name and a short description.')
      return
    }
    setError('')
    setSubmitting(true)
    setStatusLabel('Generating campaign posts...')
    try {
      const res = await api.post('/workflows/product-launch/create-campaign', {
        brief_data: {
          productName: productName.trim(),
          shortDescription: description.trim(),
          launchDescription: description.trim(),
          launchDate,
          platforms: channels,
          has_images: 'ai_generate',
          desiredCta: `Explore ${productName.trim()}`,
          toneOfVoice: 'Professional',
        },
      })
      if (!res?.instance_id) {
        throw new Error(res?.detail || 'Failed to create launch campaign.')
      }

      let visuals = Array.isArray(res.visuals) ? [...res.visuals] : []
      let posts = Array.isArray(res.posts) ? [...res.posts] : []

      // Generate real campaign visuals via ImageRouter
      if (visuals.length > 0) {
        setStatusLabel('Generating campaign visuals...')
        const visResults = await Promise.all(
          visuals.map(async (v) => {
            const visId = v.visual_id || v.id
            try {
              const imgRes = await api.post(`/workflows/product-launch/campaign/${res.instance_id}/visuals/${visId}/generate`).catch(() => null)
              if (imgRes?.visual?.generated_asset_url) {
                return { visId, url: imgRes.visual.generated_asset_url }
              }
            } catch {
              // ignore individual visual error
            }
            return { visId, url: null }
          })
        )

        const urlByVisId = {}
        visResults.forEach(r => {
          if (r.url) urlByVisId[r.visId] = r.url
        })

        visuals = visuals.map(v => {
          const id = v.visual_id || v.id
          return urlByVisId[id] ? { ...v, status: 'ready', generated_asset_url: urlByVisId[id] } : v
        })

        const firstUrl = Object.values(urlByVisId)[0] || null
        posts = posts.map(p => ({
          ...p,
          generated_asset_url: p.generated_asset_url || urlByVisId[p.visual_id] || firstUrl,
        }))
      }

      const runObj = {
        runId: res.instance_id,
        instance_id: res.instance_id,
        timestamp: new Date().toISOString(),
        product_name: productName.trim(),
        outputs: { name: productName.trim(), desc: description.trim(), date: launchDate, channels: channels.join(', ') },
        posts,
        visuals,
      }

      try {
        const existing = JSON.parse(localStorage.getItem('smbflow_runs_history_product_launch_sprint') || '[]')
        const updated = [runObj, ...existing.filter(r => (r.runId || r.instance_id) !== res.instance_id)].slice(0, 15)
        localStorage.setItem('smbflow_runs_history_product_launch_sprint', JSON.stringify(updated))
        localStorage.setItem('smbflow_runs_history_product_launch', JSON.stringify(updated))
      } catch {
        // ignore storage errors
      }

      setResult(runObj)
      setCurrentIndex(0)
      if (onCompleted) onCompleted(runObj)
    } catch (err) {
      setError(err?.response?.data?.detail || err?.message || 'Unable to generate campaign.')
    } finally {
      setSubmitting(false)
      setStatusLabel('')
    }
  }

  async function handleSchedulePost(post, idx) {
    if (!post || !result) return
    setSchedulingCal(true)
    setError('')
    try {
      if (!post.approval_id) {
        throw new Error('This post is missing its approval record. Reopen the campaign workspace and try again.')
      }
      const scheduledDate = result.outputs?.date || launchDate
      const scheduledTime = '09:00'
      await api.post(`/workflows/product-launch/posts/${post.approval_id}/schedule`, {
        scheduled_date: scheduledDate,
        scheduled_time: scheduledTime,
        timezone: Intl.DateTimeFormat().resolvedOptions().timeZone,
        platform: post.platform,
      })

      const updatedPosts = (result.posts || []).map((p, i) =>
        i === idx ? { ...p, status: 'Scheduled in Isolate', scheduledTime: `${scheduledDate} • ${scheduledTime}` } : p
      )
      const updatedResult = { ...result, posts: updatedPosts }
      setResult(updatedResult)
      if (onCompleted) onCompleted(updatedResult)
      showToast(post.platform === 'YouTube'
        ? 'Saved to the Isolate schedule. Upload and schedule the video in YouTube Studio.'
        : `Saved ${post.platform} post to the Isolate schedule.`)
      if (currentIndex < updatedPosts.length - 1) {
        setCurrentIndex(prev => prev + 1)
      }
    } catch (err) {
      setError(err?.response?.data?.detail || err?.message || 'Could not schedule this post.')
    } finally {
      setSchedulingCal(false)
    }
  }

  async function handleSaveRevision(idx) {
    if (!result) return
    const post = result.posts?.[idx]
    setSavingRevision(true)
    setError('')
    try {
      if (post?.approval_id) {
        await api.put(`/workflows/product-launch/posts/${post.approval_id}/update`, { caption: editedCaption })
      }
      const updatedPosts = (result.posts || []).map((p, i) =>
        i === idx ? { ...p, caption: editedCaption, status: p.status || 'Revised' } : p
      )
      const updatedResult = { ...result, posts: updatedPosts }
      setResult(updatedResult)
      if (onCompleted) onCompleted(updatedResult)
      setEditingIdx(null)
      showToast('Copy updated!')
    } catch (err) {
      setError(err?.response?.data?.detail || err?.message || 'Could not save this copy.')
    } finally {
      setSavingRevision(false)
    }
  }

  if (result) {
    const posts = result.posts || []
    const activePost = posts[currentIndex] || posts[0]
    const activeUrl = activePost?.generated_asset_url || result.visuals?.[0]?.generated_asset_url
    const charLimit = getPlatformCharLimit(activePost?.platform)
    const hashtags = Array.isArray(activePost?.hashtags) ? activePost.hashtags : []

    return (
      <div className="mt-3 rounded-2xl border border-slate-200 dark:border-[#233048] bg-slate-50/80 dark:bg-[#0d1320] overflow-hidden">
        {/* Top Summary & Carousel Navigation */}
        <div className="px-4 py-2.5 bg-white dark:bg-[#121826] border-b border-slate-200 dark:border-[#233048] flex items-center justify-between gap-2">
          <div className="text-xs font-bold text-slate-900 dark:text-white truncate">
            {result.product_name || result.outputs?.name || 'Product Launch'} • {posts.length} Deliverables
          </div>
          {posts.length > 0 && (
            <div className="flex items-center gap-1.5 shrink-0">
              <span className="text-[11px] font-mono text-slate-500">
                {currentIndex + 1} of {posts.length}
              </span>
              <button
                type="button"
                disabled={currentIndex === 0}
                onClick={() => setCurrentIndex(prev => Math.max(0, prev - 1))}
                className="p-1 rounded-lg border border-slate-200 dark:border-[#233048] text-slate-600 dark:text-slate-300 disabled:opacity-40 hover:bg-slate-100 dark:hover:bg-[#182234] cursor-pointer"
              >
                <ArrowLeft className="w-3.5 h-3.5" />
              </button>
              <button
                type="button"
                disabled={currentIndex >= posts.length - 1}
                onClick={() => setCurrentIndex(prev => Math.min(posts.length - 1, prev + 1))}
                className="p-1 rounded-lg border border-slate-200 dark:border-[#233048] text-slate-600 dark:text-slate-300 disabled:opacity-40 hover:bg-slate-100 dark:hover:bg-[#182234] cursor-pointer"
              >
                <ArrowRight className="w-3.5 h-3.5" />
              </button>
            </div>
          )}
        </div>

        {toast && (
          <div className="px-4 py-1.5 bg-blue-600 text-white text-[11px] font-semibold text-center">
            {toast}
          </div>
        )}

        {/* Active Deliverable Card (Matches Product Launch Card Deck) */}
        {activePost && (
          <div className="p-4">
            <div className="rounded-2xl bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] p-4 shadow-xs space-y-3">
              {/* Card Header */}
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2.5 min-w-0">
                  <div className="w-8 h-8 rounded-xl bg-slate-50 dark:bg-[#182234] border border-slate-200 dark:border-[#233048] flex items-center justify-center shrink-0">
                    <ToolLogo name={activePost.platform} className="w-4 h-4" />
                  </div>
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <span className="text-xs font-bold text-slate-900 dark:text-white truncate">
                        {activePost.platform} Deliverable
                      </span>
                      <span className={`text-[10px] font-mono px-2 py-0.5 rounded-full font-semibold ${
                        String(activePost.status || '').toLowerCase().startsWith('scheduled')
                          ? 'bg-emerald-50 dark:bg-emerald-950/60 text-emerald-700 dark:text-emerald-300 border border-emerald-200 dark:border-emerald-800'
                          : 'bg-amber-50 dark:bg-amber-950/60 text-amber-700 dark:text-amber-300 border border-amber-200 dark:border-amber-800'
                      }`}>
                        {activePost.status || 'Draft'}
                      </span>
                    </div>
                    <p className="text-[11px] text-slate-400 font-mono">
                      {activePost.scheduledTime || `${result.outputs?.date || launchDate} • 9:00 AM`}
                    </p>
                  </div>
                </div>

                <button
                  type="button"
                  onClick={() => {
                    const copyText = [activePost.caption || '', hashtags.join(' ')].filter(Boolean).join('\n\n')
                    navigator.clipboard?.writeText(copyText)
                    setCopiedId(currentIndex)
                    setTimeout(() => setCopiedId(null), 1500)
                  }}
                  className="p-1.5 rounded-lg border border-slate-200 dark:border-[#233048] text-slate-500 hover:text-slate-900 dark:hover:text-white cursor-pointer"
                  title="Copy caption and hashtags"
                >
                  {copiedId === currentIndex ? <Check className="w-3.5 h-3.5 text-emerald-500" /> : <Copy className="w-3.5 h-3.5" />}
                </button>
              </div>

              {/* Angle & Char count */}
              <div className="flex items-center gap-2 text-[11px]">
                <span className="px-2 py-0.5 rounded-full bg-blue-50 dark:bg-blue-950/60 text-blue-700 dark:text-blue-300 font-semibold border border-blue-200 dark:border-blue-800">
                  Angle: {activePost.content_role || activePost.assignedRole || 'Launch'}
                </span>
                <span className="font-mono text-slate-400">
                  {(activePost.caption || '').length} / {charLimit} chars
                </span>
              </div>

              {/* Generated Image */}
              {activeUrl && (
                <div className="relative aspect-video rounded-xl overflow-hidden bg-slate-900 border border-slate-200 dark:border-[#233048]">
                  <img
                    src={activeUrl}
                    alt={activePost.platform}
                    className="w-full h-full object-cover"
                  />
                  <a
                    href={activeUrl}
                    download={`launch_${(activePost.platform || 'visual').toLowerCase()}.png`}
                    target="_blank"
                    rel="noreferrer"
                    className="absolute bottom-2 right-2 px-2.5 py-1 rounded-lg bg-slate-900/80 hover:bg-slate-900 text-white text-[11px] font-semibold inline-flex items-center gap-1"
                  >
                    <Download className="w-3 h-3" />
                    <span>Download</span>
                  </a>
                </div>
              )}
              {activePost.platform === 'YouTube' && (
                <p className="text-[11px] text-amber-700 dark:text-amber-300 bg-amber-50 dark:bg-amber-950/30 border border-amber-200 dark:border-amber-900 rounded-lg px-3 py-2">
                  Scheduling here saves this deliverable in Isolate. It does not upload a video or create a scheduled video in YouTube Studio.
                </p>
              )}

              {/* Caption or Inline Editor */}
              {editingIdx === currentIndex ? (
                <div className="space-y-2">
                  <textarea
                    rows={4}
                    value={editedCaption}
                    onChange={(e) => setEditedCaption(e.target.value)}
                    className="w-full bg-slate-50 dark:bg-[#0b0f17] border border-blue-400 rounded-xl p-2.5 text-xs text-slate-900 dark:text-white focus:outline-hidden"
                  />
                  <div className="flex justify-end gap-2">
                    <button
                      type="button"
                      onClick={() => setEditingIdx(null)}
                      className="px-3 py-1 rounded-lg text-xs text-slate-500 hover:bg-slate-100 dark:hover:bg-[#182234] cursor-pointer"
                    >
                      Cancel
                    </button>
                    <button
                      type="button"
                      disabled={savingRevision}
                      onClick={() => handleSaveRevision(currentIndex)}
                      className="px-3 py-1 rounded-lg bg-blue-600 text-white text-xs font-semibold disabled:opacity-50 cursor-pointer"
                    >
                      {savingRevision ? 'Saving…' : 'Save Copy'}
                    </button>
                  </div>
                </div>
              ) : (
                <div className="p-3 rounded-xl bg-slate-50 dark:bg-[#0b0f17] border border-slate-200/80 dark:border-[#1e2a3f] text-xs text-slate-800 dark:text-slate-200 leading-relaxed whitespace-pre-wrap">
                  {activePost.caption}
                </div>
              )}

              {/* Hashtags */}
              {hashtags.length > 0 && (
                <div className="flex flex-wrap gap-1.5">
                  {hashtags.map((tag, tIdx) => (
                    <span
                      key={tIdx}
                      className="text-[11px] font-mono px-2 py-0.5 rounded-full bg-blue-50 dark:bg-blue-950/40 text-blue-700 dark:text-blue-300 border border-blue-200 dark:border-blue-800/60"
                    >
                      {tag}
                    </span>
                  ))}
                </div>
              )}

              {/* Bottom Action Buttons (Revise Left / Schedule Right) */}
              <div className="pt-2 border-t border-slate-100 dark:border-[#1e2a3f] flex items-center justify-between gap-2 flex-wrap">
                <button
                  type="button"
                  onClick={() => {
                    setEditingIdx(currentIndex)
                    setEditedCaption(activePost.caption || '')
                  }}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-slate-100 dark:bg-[#182234] hover:bg-slate-200 dark:hover:bg-[#233048] text-slate-700 dark:text-slate-200 text-xs font-semibold cursor-pointer"
                >
                  <RotateCcw className="w-3.5 h-3.5 text-rose-500" />
                  <span>Revise Copy (←)</span>
                </button>

                <button
                  type="button"
                  disabled={schedulingCal}
                  onClick={() => handleSchedulePost(activePost, currentIndex)}
                  className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl bg-blue-600 hover:bg-blue-500 disabled:opacity-50 text-white text-xs font-semibold cursor-pointer"
                >
                  {schedulingCal ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Calendar className="w-3.5 h-3.5" />}
                  <span>Schedule Post (→)</span>
                </button>
              </div>
              {error && <p role="alert" className="text-[11px] text-rose-600 dark:text-rose-400">{error}</p>}
            </div>
          </div>
        )}

        {/* Footer Workspace Link */}
        <div className="px-4 py-2.5 bg-white dark:bg-[#121826] border-t border-slate-200 dark:border-[#233048] flex items-center justify-between gap-2">
          <button
            type="button"
            onClick={() => navigate(`/workflows/product_launch_sprint?run_id=${result.instance_id || result.runId}`)}
            className="inline-flex items-center gap-1.5 px-3.5 py-1.5 bg-slate-100 dark:bg-[#182234] hover:bg-slate-200 dark:hover:bg-[#233048] text-slate-800 dark:text-slate-200 rounded-lg text-xs font-semibold border border-slate-200 dark:border-[#233048] transition-all cursor-pointer"
          >
            <span>Open Full Campaign Workspace</span>
            <ArrowUpRight className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>
    )
  }

  return (
    <form
      onSubmit={handleGenerate}
      className="mt-3 p-4 rounded-2xl border border-slate-200 dark:border-[#233048] bg-slate-50/80 dark:bg-[#0d1320] space-y-3"
    >
      <div className="flex items-center gap-2 text-xs font-bold text-slate-900 dark:text-white">
        <Rocket className="w-4 h-4 text-blue-600" />
        <span>Enter Launch Details</span>
      </div>

      {error && (
        <div className="text-[11px] text-rose-600 dark:text-rose-400 bg-rose-50 dark:bg-rose-950/40 border border-rose-200 dark:border-rose-800 px-3 py-1.5 rounded-lg">
          {error}
        </div>
      )}

      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
        <div>
          <label className="block text-[11px] font-semibold text-slate-600 dark:text-slate-400 mb-1">
            Product / Feature Name
          </label>
          <input
            type="text"
            value={productName}
            onChange={(e) => setProductName(e.target.value)}
            placeholder="e.g. Acme Analytics v2"
            className="w-full bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] rounded-xl px-3 py-1.5 text-xs text-slate-900 dark:text-white focus:outline-hidden focus:border-blue-500"
          />
        </div>
        <div>
          <label className="block text-[11px] font-semibold text-slate-600 dark:text-slate-400 mb-1 flex items-center gap-1">
            <Calendar className="w-3 h-3" />
            <span>Launch Date</span>
          </label>
          <input
            type="date"
            value={launchDate}
            onChange={(e) => setLaunchDate(e.target.value)}
            className="w-full bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] rounded-xl px-3 py-1.5 text-xs text-slate-900 dark:text-white focus:outline-hidden focus:border-blue-500"
          />
        </div>
      </div>

      <div>
        <label className="block text-[11px] font-semibold text-slate-600 dark:text-slate-400 mb-1">
          Description & Target Audience
        </label>
        <textarea
          rows={2}
          value={description}
          onChange={(e) => setDescription(e.target.value)}
          placeholder="What does it do and who is it for?"
          className="w-full bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] rounded-xl px-3 py-1.5 text-xs text-slate-900 dark:text-white focus:outline-hidden focus:border-blue-500 resize-none"
        />
      </div>

      <div>
        <label className="block text-[11px] font-semibold text-slate-600 dark:text-slate-400 mb-1">
          Channels
        </label>
        <div className="flex flex-wrap gap-1.5">
          {CHANNEL_OPTIONS.map((ch) => {
            const active = channels.includes(ch.id)
            return (
              <button
                key={ch.id}
                type="button"
                onClick={() => toggleChannel(ch.id)}
                className={`inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-[11px] font-semibold border transition-all cursor-pointer ${
                  active
                    ? 'bg-blue-600 text-white border-blue-600 shadow-2xs'
                    : 'bg-white dark:bg-[#121826] text-slate-600 dark:text-slate-400 border-slate-200 dark:border-[#233048] hover:border-slate-400'
                }`}
              >
                <ToolLogo name={ch.tool} className="w-3.5 h-3.5 shrink-0" />
                <span>{ch.label}</span>
              </button>
            )
          })}
        </div>
      </div>

      <div className="flex justify-end pt-1">
        <button
          type="submit"
          disabled={submitting}
          className="inline-flex items-center gap-1.5 px-4 py-2 bg-blue-600 hover:bg-blue-500 disabled:opacity-50 text-white rounded-xl text-xs font-semibold transition-all cursor-pointer"
        >
          {submitting ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Rocket className="w-3.5 h-3.5" />}
          <span>{submitting ? (statusLabel || 'Generating Campaign...') : 'Generate Launch Campaign'}</span>
        </button>
      </div>
    </form>
  )
}
