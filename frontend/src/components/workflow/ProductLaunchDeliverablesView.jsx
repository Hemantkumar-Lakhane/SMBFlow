import React, { useState, useEffect, useMemo, useRef, useCallback } from 'react'
import {
  ArrowLeft,
  ArrowRight,
  RotateCcw,
  Check,
  CheckCircle2,
  X,
  Clock,
  Send,
  Copy,
  Edit3,
  ExternalLink,
  ChevronDown,
  ChevronUp,
  Sliders,
  Calendar,
  Download,
  RefreshCw,
  Loader2,
  Rocket,
  Share2,
  FileText,
  Image as ImageIcon,
  BarChart2,
  Layers,
  Search,
  Plus,
  AlertCircle,
  CheckSquare,
  Archive,
  Star,
  SlidersHorizontal,
  Eye,
  Undo2,
  Play,
  CheckCheck,
  Tag,
  Flame,
  Globe,
} from 'lucide-react'
import ToolLogo from '../common/ToolLogo'

const SWIPE_THRESHOLD = 90

// Platform character limit helper
function getPlatformCharLimit(plat = '') {
  const p = plat.toLowerCase()
  if (p.includes('twitter') || p.includes('x')) return 280
  if (p.includes('instagram')) return 2200
  if (p.includes('linkedin')) return 3000
  if (p.includes('newsletter') || p.includes('email')) return 5000
  return 3000
}

// Clean trailing hashtags from caption prose
function getCleanProse(caption = '') {
  if (!caption) return ''
  return caption.replace(/(?:\s*#[a-zA-Z0-9_]+)+\s*$/, '').trim()
}

function getCampaignFormats(platform = '') {
  const value = platform.toLowerCase()
  if (value.includes('youtube')) return ['long']
  if (value.includes('instagram')) return ['short', 'square']
  if (value.includes('linkedin') || value.includes('twitter') || value === 'x') return ['square']
  return []
}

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
  onSchedulePostInIsolate,
  onScheduleYouTubePost,
  onGeneratePromoVideo,
  onLoadPromoVideo,
  onRetryCampaignVisual,
  onScheduleToGoogleCalendar,
  onOpenAllCalendarTabs,
  onDownloadAsset,
  onDirectPost,
  formatDateReadable,
  getISTTime,
}) {
  // Navigation Tabs matching Email Summarizer style
  const [activeTab, setActiveTab] = useState('review') // 'review' | 'visuals' | 'schedule' | 'logs'

  // Deliverables State
  const initialPosts = useMemo(() => {
    const raw = executionResult?.posts || []
    return raw.map((p, idx) => ({
      ...p,
      id: p.id || `post-${idx}`,
      originalIdx: idx,
      status: p.status || 'Ready for Review',
      assignedRole: p.assignedRole || p.visualRole || p.content_role || (idx === 0 ? 'Launch Announcement' : idx === 1 ? 'Product Benefit' : 'Feature CTA'),
    }))
  }, [executionResult?.posts])

  const [posts, setPosts] = useState(initialPosts)
  useEffect(() => {
    if (initialPosts.length > 0) {
      setPosts(initialPosts)
    }
  }, [initialPosts])

  const visuals = executionResult?.visuals || []
  const [promoVideos, setPromoVideos] = useState({})
  const [promoVideoFormat, setPromoVideoFormat] = useState('short')
  const automaticPromoVideos = useRef(new Set())
  const [retryingVisuals, setRetryingVisuals] = useState({})
  const promoVideoUrls = useRef(new Set())
  const loadedPromoVideoIds = useRef(new Set())

  useEffect(() => () => {
    promoVideoUrls.current.forEach(url => URL.revokeObjectURL(url))
    promoVideoUrls.current.clear()
  }, [])

  useEffect(() => {
    if (!onLoadPromoVideo) return
    const readyPosts = (executionResult?.posts || []).filter(post => (post.generated_videos?.[promoVideoFormat]?.video_id && post.generated_videos?.[promoVideoFormat]?.status === 'ready') || (promoVideoFormat === 'short' && post.generated_video_id && post.video_status === 'ready' && (post.generated_video_format === 'short' || !post.generated_video_format)))
    readyPosts.forEach(async post => {
      const visualId = post.visual_id || post.id
      const key = `${visualId}:${promoVideoFormat}`
      if (loadedPromoVideoIds.current.has(key) || promoVideos[key]?.url || promoVideos[key]?.loading) return
      loadedPromoVideoIds.current.add(key)
      setPromoVideos(prev => ({ ...prev, [key]: { ...prev[key], loading: true } }))
      try {
        const videoUrl = await onLoadPromoVideo(post, promoVideoFormat)
        promoVideoUrls.current.add(videoUrl)
        setPromoVideos(prev => ({ ...prev, [key]: { url: videoUrl, postId: post.id, loading: false, status: 'ready' } }))
      } catch (error) {
        setPromoVideos(prev => ({ ...prev, [key]: { ...prev[key], loading: false, status: 'failed', error: error.message } }))
      }
    })
  }, [executionResult?.posts, onLoadPromoVideo, promoVideos, promoVideoFormat])

  async function generatePromoVideo(visual, format = promoVideoFormat) {
    const visualId = visual.visual_id || visual.id
    const key = `${visualId}:${format}`
    setPromoVideos(prev => ({ ...prev, [key]: { ...prev[key], loading: true, status: 'generating', error: '' } }))
    try {
      const result = await onGeneratePromoVideo(visual, format, progress => {
        setPromoVideos(prev => ({ ...prev, [key]: { ...prev[key], loading: true, status: 'generating', progress_percent: progress.progress_percent || 0 } }))
      })
      if (result.postId) loadedPromoVideoIds.current.add(key)
      if (result.videoUrl) promoVideoUrls.current.add(result.videoUrl)
      setPromoVideos(prev => ({
        ...prev,
        [key]: { url: result.videoUrl, postId: result.postId, videoId: result.videoId, loading: false, status: 'ready' },
      }))
    } catch (error) {
      setPromoVideos(prev => ({ ...prev, [key]: { ...prev[key], loading: false, status: 'failed', error: error.message || 'Video render failed.' } }))
    }
  }

  useEffect(() => {
    if (!onGeneratePromoVideo) return
    visuals.forEach(visual => {
      const visualId = visual.visual_id || visual.id
      const imageUrl = visual.generated_asset_url || visual.url
      const linkedPosts = (executionResult?.posts || []).filter(post => post.visual_id === visualId)
      const formats = [...new Set(linkedPosts.flatMap(post => getCampaignFormats(post.platform)))]
      formats.forEach(format => {
        const key = `${visualId}:${format}`
        const hasVideo = linkedPosts.some(post => post.generated_videos?.[format]?.status === 'ready' || (format === 'short' && post.video_status === 'ready' && (!post.generated_video_format || post.generated_video_format === 'short')))
        if (!imageUrl || hasVideo || automaticPromoVideos.current.has(key)) return
        automaticPromoVideos.current.add(key)
        void generatePromoVideo(visual, format)
      })
    })
  }, [visuals, executionResult?.posts, onGeneratePromoVideo])

  async function retryCampaignVisual(visual) {
    const visualId = visual.visual_id || visual.id
    Object.entries(promoVideos).filter(([key]) => key.startsWith(`${visualId}:`)).forEach(([, record]) => {
      if (record.url) { URL.revokeObjectURL(record.url); promoVideoUrls.current.delete(record.url) }
    })
    setPromoVideos(prev => { const next = { ...prev }; Object.keys(next).filter(key => key.startsWith(`${visualId}:`)).forEach(key => delete next[key]); return next })
    setRetryingVisuals(prev => ({ ...prev, [visualId]: true }))
    try {
      await onRetryCampaignVisual(visual)
      showToast('Image generated successfully.')
    } catch (error) {
      showToast(error.message || 'Image generation failed. Please retry.')
    } finally {
      setRetryingVisuals(prev => ({ ...prev, [visualId]: false }))
    }
  }

  // Queue and Filter State
  const [currentIndex, setCurrentIndex] = useState(0)
  const [channelFilter, setChannelFilter] = useState('all') // 'all' | 'linkedin' | 'twitter' | 'instagram' | 'newsletter'
  const [searchQuery, setSearchQuery] = useState('')

  // Undo Stack & Activity Logs
  const [undoStack, setUndoStack] = useState([])
  const [toastMessage, setToastMessage] = useState(null)
  const [activityLogs, setActivityLogs] = useState([
    {
      id: 1,
      action: 'Campaign Synthesized',
      detail: `Generated tailored posts across configured channels for ${formData.name || 'product'}`,
      timestamp: 'Just now',
      type: 'success',
      platform: 'AI Engine',
    },
    {
      id: 2,
      action: 'Visuals Rendered',
      detail: `Synthesized ${visuals.length} high-fidelity studio assets with ImageRouter`,
      timestamp: '1m ago',
      type: 'info',
      platform: 'ImageRouter',
    },
  ])

  // Modals for Swipe Actions
  const [showScheduleModal, setShowScheduleModal] = useState(false)
  const [showReviseModal, setShowReviseModal] = useState(false)
  const [showPreviewModal, setShowPreviewModal] = useState(false)

  // Schedule Modal Inputs (Swipe Right)
  const [selectedChannelsToPost, setSelectedChannelsToPost] = useState(['Google Calendar'])
  const [youtubeScheduleMessage, setYoutubeScheduleMessage] = useState('')
  const [customScheduleDate, setCustomScheduleDate] = useState('')
  const [customScheduleTime, setCustomScheduleTime] = useState('09:00')
  const [directPosting, setDirectPosting] = useState(false)

  // Revise Modal Inputs (Swipe Left)
  const [selectedReviseTone, setSelectedReviseTone] = useState('Executive & Punchy')
  const [editedCaptionText, setEditedCaptionText] = useState('')
  const [isEditingManually, setIsEditingManually] = useState(false)

  // Toast Helper
  const showToast = useCallback((msg) => {
    setToastMessage(msg)
    setTimeout(() => setToastMessage(null), 3500)
  }, [])

  // Filtered Queue
  const filteredPosts = useMemo(() => {
    return posts.filter((post) => {
      // Channel Filter
      if (channelFilter !== 'all') {
        const plat = (post.platform || '').toLowerCase()
        if (channelFilter === 'linkedin' && !plat.includes('linkedin')) return false
        if (channelFilter === 'twitter' && (!plat.includes('twitter') && !plat.includes('x'))) return false
        if (channelFilter === 'instagram' && !plat.includes('instagram') && !plat.includes('insta')) return false
        if (channelFilter === 'newsletter' && !plat.includes('newsletter') && !plat.includes('email') && !plat.includes('mail')) return false
      }

      // Search Filter
      if (searchQuery.trim()) {
        const q = searchQuery.toLowerCase()
        const matchCaption = (post.caption || '').toLowerCase().includes(q)
        const matchRole = (post.assignedRole || '').toLowerCase().includes(q)
        const matchPlatform = (post.platform || '').toLowerCase().includes(q)
        return matchCaption || matchRole || matchPlatform
      }

      return true
    })
  }, [posts, channelFilter, searchQuery])

  // Keep currentIndex bounded
  useEffect(() => {
    if (currentIndex >= filteredPosts.length && filteredPosts.length > 0) {
      setCurrentIndex(filteredPosts.length - 1)
    }
  }, [filteredPosts.length, currentIndex])

  const activePost = filteredPosts[currentIndex] || null
  const activeVideoFormats = getCampaignFormats(activePost?.platform)
  useEffect(() => {
    const preferred = getCampaignFormats(activePost?.platform)[0]
    if (preferred) setPromoVideoFormat(preferred)
  }, [activePost?.id])
  const nextPost = filteredPosts[currentIndex + 1] || null
  const thirdPost = filteredPosts[currentIndex + 2] || null

  // Associated Visual Asset for active post
  const activeVisual = useMemo(() => {
    if (!activePost) return null
    if (activePost.generated_asset_url) {
      return { url: activePost.generated_asset_url, prompt: activePost.visual_prompt || activePost.caption }
    }
    if (activePost.visual_id) {
      const match = visuals.find(v => (v.visual_id === activePost.visual_id || v.id === activePost.visual_id))
      if (match) return { ...match, url: match.generated_asset_url || match.url }
    }
    // Fallback: visual by index
    if (visuals.length > 0) {
      const fallback = visuals[currentIndex % visuals.length]
      return { ...fallback, url: fallback.generated_asset_url || fallback.url }
    }
    return null
  }, [activePost, visuals, currentIndex])
  const activeVisualId = activePost?.visual_id || activeVisual?.visual_id || activeVisual?.id
  const activePromoVideo = promoVideos[`${activeVisualId}:${promoVideoFormat}`]

  // Hashtags deduplicated
  const activeHashtags = useMemo(() => {
    if (!activePost?.hashtags) return []
    const tags = Array.isArray(activePost.hashtags) ? activePost.hashtags : [activePost.hashtags]
    const set = new Set()
    tags.forEach(t => {
      if (typeof t === 'string') {
        const clean = t.trim()
        if (clean) set.add(clean.startsWith('#') ? clean : `#${clean}`)
      }
    })
    return Array.from(set)
  }, [activePost])

  // Drag / Swipe Gestures State
  const [dragOffset, setDragOffset] = useState({ x: 0, y: 0 })
  const [isDragging, setIsDragging] = useState(false)
  const [dragStart, setDragStart] = useState({ x: 0, y: 0 })
  const [swipeDirection, setSwipeDirection] = useState(null) // 'left' | 'right' | null
  const cardRef = useRef(null)

  // ── Drag Handlers (Mouse & Touch) ──────────────────────────────────────────
  const handleMouseDown = (e) => {
    if (e.target.closest('button') || e.target.closest('input') || e.target.closest('textarea') || e.target.closest('.no-drag')) {
      return
    }
    setIsDragging(true)
    setDragStart({ x: e.clientX, y: e.clientY })
    setDragOffset({ x: 0, y: 0 })
  }

  const handleMouseMove = useCallback((e) => {
    if (!isDragging) return
    const dx = e.clientX - dragStart.x
    const dy = (e.clientY - dragStart.y) * 0.25
    setDragOffset({ x: dx, y: dy })
  }, [isDragging, dragStart])

  const handleMouseUp = useCallback(() => {
    if (!isDragging) return
    setIsDragging(false)

    if (dragOffset.x < -SWIPE_THRESHOLD) {
      // Swiped Left -> Revise
      triggerSwipeLeft()
    } else if (dragOffset.x > SWIPE_THRESHOLD) {
      // Swiped Right -> Schedule
      triggerSwipeRight()
    } else {
      setDragOffset({ x: 0, y: 0 })
    }
  }, [isDragging, dragOffset])

  const handleTouchStart = (e) => {
    if (e.target.closest('button') || e.target.closest('input') || e.target.closest('textarea') || e.target.closest('.no-drag')) {
      return
    }
    const touch = e.touches[0]
    setIsDragging(true)
    setDragStart({ x: touch.clientX, y: touch.clientY })
    setDragOffset({ x: 0, y: 0 })
  }

  const handleTouchMove = useCallback((e) => {
    if (!isDragging) return
    const touch = e.touches[0]
    const dx = touch.clientX - dragStart.x
    const dy = (touch.clientY - dragStart.y) * 0.25
    setDragOffset({ x: dx, y: dy })
  }, [isDragging, dragStart])

  const handleTouchEnd = useCallback(() => {
    if (!isDragging) return
    setIsDragging(false)

    if (dragOffset.x < -SWIPE_THRESHOLD) {
      triggerSwipeLeft()
    } else if (dragOffset.x > SWIPE_THRESHOLD) {
      triggerSwipeRight()
    } else {
      setDragOffset({ x: 0, y: 0 })
    }
  }, [isDragging, dragOffset])

  useEffect(() => {
    if (isDragging) {
      window.addEventListener('mousemove', handleMouseMove)
      window.addEventListener('mouseup', handleMouseUp)
      window.addEventListener('touchmove', handleTouchMove)
      window.addEventListener('touchend', handleTouchEnd)
    }
    return () => {
      window.removeEventListener('mousemove', handleMouseMove)
      window.removeEventListener('mouseup', handleMouseUp)
      window.removeEventListener('touchmove', handleTouchMove)
      window.removeEventListener('touchend', handleTouchEnd)
    }
  }, [isDragging, handleMouseMove, handleMouseUp, handleTouchMove, handleTouchEnd])

  // Keyboard navigation
  useEffect(() => {
    const handleKeyDown = (e) => {
      if (e.target.tagName === 'INPUT' || e.target.tagName === 'TEXTAREA') return
      if (showScheduleModal || showReviseModal || showPreviewModal) return

      if (e.key === 'ArrowRight') {
        e.preventDefault()
        triggerSwipeRight()
      } else if (e.key === 'ArrowLeft') {
        e.preventDefault()
        triggerSwipeLeft()
      } else if (e.key === 'ArrowDown') {
        e.preventDefault()
        setCurrentIndex(prev => Math.min(filteredPosts.length - 1, prev + 1))
      } else if (e.key === 'ArrowUp') {
        e.preventDefault()
        setCurrentIndex(prev => Math.max(0, prev - 1))
      }
    }
    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [filteredPosts.length, showScheduleModal, showReviseModal, showPreviewModal])

  // ── Trigger Actions ────────────────────────────────────────────────────────
  const triggerSwipeRight = () => {
    if (!activePost) return
    const p = (activePost.platform || '').toLowerCase()
    const mappedPlat = p.includes('insta')
      ? 'Instagram'
      : (p.includes('twitter') || p === 'x' || p.includes('x /'))
        ? 'X / Twitter'
        : p.includes('youtube')
          ? 'YouTube'
          : (p.includes('news') || p.includes('mail'))
            ? 'Newsletter'
            : 'LinkedIn'
    setSelectedChannelsToPost([mappedPlat, 'Google Calendar'])
    const defaultDate = activePost.scheduledDate || formData.date || new Date(Date.now() + 86400000).toISOString().split('T')[0]
    setCustomScheduleDate(String(defaultDate).slice(0, 10))
    setCustomScheduleTime('09:00')
    setShowScheduleModal(true)
    setDragOffset({ x: 0, y: 0 })
  }

  const triggerSwipeLeft = () => {
    if (!activePost) return
    setEditedCaptionText(activePost.caption || '')
    setIsEditingManually(false)
    setShowReviseModal(true)
    setDragOffset({ x: 0, y: 0 })
  }

  // ── Action Handlers ────────────────────────────────────────────────────────
  const handleConfirmSchedule = async () => {
    if (!activePost) return
    setDirectPosting(true)
    setYoutubeScheduleMessage('')

    const formattedDisplayTime = `${customScheduleDate || 'Launch Day'} • ${customScheduleTime || '09:00'}`
    const prevPost = { ...activePost }
    let updatedPost = {
      ...activePost,
      status: 'Scheduled in Isolate',
      scheduledDate: customScheduleDate || activePost.scheduledDate,
      scheduledTime: formattedDisplayTime,
      scheduledChannels: selectedChannelsToPost,
    }

    try {
      if (selectedChannelsToPost.includes('YouTube')) {
        if (!onScheduleYouTubePost) throw new Error('YouTube upload scheduling is unavailable. Please refresh and try again.')
        const otherIsolateChannels = selectedChannelsToPost.filter(channel => !['YouTube', 'Google Calendar'].includes(channel))
        if (otherIsolateChannels.length) {
          if (!onSchedulePostInIsolate) throw new Error('Could not save the other selected channels to the Isolate schedule.')
          await onSchedulePostInIsolate({
            approvalId: activePost.approval_id,
            date: customScheduleDate,
            time: customScheduleTime,
            platform: activePost.platform,
          })
        }
        const result = await onScheduleYouTubePost({
          post: activePost,
          date: customScheduleDate,
          time: customScheduleTime,
          onProgress: progress => setYoutubeScheduleMessage(progress?.message || 'Uploading and scheduling on YouTube…'),
        })
        updatedPost = {
          ...updatedPost,
          status: 'Scheduled on YouTube',
          external_schedule_status: 'scheduled',
          external_platform: 'YouTube',
          youtube_video_id: result?.youtube_video_id,
          youtube_url: result?.youtube_url,
          generated_video_id: result?.generated_video_id || activePost.generated_video_id,
          generated_video_format: 'long',
          generated_videos: {
            ...(activePost.generated_videos || {}),
            long: { ...(activePost.generated_videos?.long || {}), video_id: result?.generated_video_id || activePost.generated_videos?.long?.video_id, status: 'ready', format: 'long' },
          },
        }
      } else {
        if (!onSchedulePostInIsolate) throw new Error('Scheduling is unavailable. Please refresh and try again.')
        await onSchedulePostInIsolate({
          approvalId: activePost.approval_id,
          date: customScheduleDate,
          time: customScheduleTime,
          platform: activePost.platform,
        })
      }
    } catch (err) {
      setDirectPosting(false)
      showToast(err?.response?.data?.detail || err?.message || 'Could not save this post to the Isolate schedule.')
      return
    }

    // Save to Undo Stack
    setUndoStack(prev => [{ type: 'schedule', post: prevPost, index: currentIndex }, ...prev])

    // Update both local posts state and parent executionResult so Schedule tab & history stay synced
    setPosts(prev => prev.map(p => p.id === activePost.id ? updatedPost : p))
    if (setExecutionResult) {
      setExecutionResult(prev => prev ? {
        ...prev,
        posts: (prev.posts || []).map((p, i) => ((p.id || `post-${i}`) === activePost.id ? updatedPost : p)),
      } : prev)
    }

    // Record activity log
    setActivityLogs(prev => [
      {
        id: Date.now(),
        action: selectedChannelsToPost.includes('YouTube') ? 'Video Scheduled on YouTube' : 'Post Scheduled',
        detail: selectedChannelsToPost.includes('YouTube')
          ? `Uploaded and scheduled YouTube video for ${formattedDisplayTime}`
          : `Saved ${activePost.platform} post to the Isolate schedule for ${formattedDisplayTime}`,
        timestamp: 'Just now',
        type: 'success',
        platform: activePost.platform,
      },
      ...prev,
    ])

    // Google Calendar sync ONLY for this specific post at the selected date & time
    if (selectedChannelsToPost.includes('Google Calendar') && onScheduleToGoogleCalendar) {
      try {
        await onScheduleToGoogleCalendar({
          postIds: [activePost.id],
          customDate: customScheduleDate,
          customTime: customScheduleTime,
        })
      } catch (_) {}
    }

    setDirectPosting(false)
    setShowScheduleModal(false)
    showToast(selectedChannelsToPost.includes('YouTube')
      ? `Video uploaded and scheduled on YouTube for ${formattedDisplayTime}.`
      : `Saved ${activePost.platform} post to Isolate for ${formattedDisplayTime}.`)

    // Smoothly animate card and advance
    setSwipeDirection('right')
    setTimeout(() => {
      setSwipeDirection(null)
      if (currentIndex < filteredPosts.length - 1) {
        setCurrentIndex(prev => prev + 1)
      }
    }, 200)
  }

  const handleApplyReviseTone = (toneName) => {
    if (!activePost) return
    setSelectedReviseTone(toneName)
    const prodName = formData.name || executionResult?.outputs?.name || 'our product'
    const desc = formData.desc || formData.description || 'Enterprise multi-agent AI orchestration platform.'

    let newCap = activePost.caption || ''
    if (toneName === 'Executive & Punchy') {
      newCap = `Announcing ${prodName}.\n\nBuilt for operations and growth teams requiring precision at scale. Deterministic safety gates, zero manual overhead, and 10x faster execution.\n\nDeploy your first pipeline today.`
    } else if (toneName === 'Founder Story') {
      newCap = `Why we built ${prodName}:\n\nWe spent months wrestling with brittle scripts and disconnected SaaS tools. Teams shouldn't have to choose between rigid RPA and unpredictable agents.\n\nToday, we're launching the solution we needed. Here's what we learned building it...`
    } else if (toneName === 'Viral Hook') {
      newCap = `Most teams waste 20+ hours a week on manual workflow handoffs.\n\nHere is how ${prodName} automates end-to-end execution with deterministic AI agents in under 5 minutes:\n\nThread below 👇`
    } else if (toneName === 'Minimalist') {
      newCap = `${prodName} is live.\n\nAutomate complex cross-platform workflows with deterministic governance.\n\nLink in comments.`
    } else {
      newCap = `Solving the biggest bottleneck in operational workflows: ${prodName}.\n\n${desc}\n\nSay goodbye to manual syncs. Explore the launch release now.`
    }

    setEditedCaptionText(newCap)
  }

  const handleSaveRevise = (saveAsDraftOnly = false) => {
    if (!activePost) return

    const prevPost = { ...activePost }
    const updatedPost = {
      ...activePost,
      caption: isEditingManually || editedCaptionText ? editedCaptionText : activePost.caption,
      status: saveAsDraftOnly ? 'Draft' : 'Revised',
    }

    setUndoStack(prev => [{ type: saveAsDraftOnly ? 'draft' : 'revise', post: prevPost, index: currentIndex }, ...prev])
    setPosts(prev => prev.map(p => p.id === activePost.id ? updatedPost : p))

    setActivityLogs(prev => [
      {
        id: Date.now(),
        action: saveAsDraftOnly ? 'Saved as Draft' : 'Revised Copy',
        detail: saveAsDraftOnly ? `Saved ${activePost.platform} post to draft queue` : `Re-crafted copy with ${selectedReviseTone} tone`,
        timestamp: 'Just now',
        type: saveAsDraftOnly ? 'draft' : 'info',
        platform: activePost.platform,
      },
      ...prev,
    ])

    setShowReviseModal(false)
    showToast(saveAsDraftOnly ? 'Saved to drafts' : '✓ Copy revised and saved!')

    setSwipeDirection('left')
    setTimeout(() => {
      setSwipeDirection(null)
      if (currentIndex < filteredPosts.length - 1) {
        setCurrentIndex(prev => prev + 1)
      }
    }, 200)
  }

  const handleUndo = () => {
    if (undoStack.length === 0) return
    const [lastAction, ...rest] = undoStack
    setUndoStack(rest)

    setPosts(prev => prev.map(p => p.id === lastAction.post.id ? lastAction.post : p))
    setCurrentIndex(lastAction.index)
    showToast(`Undid ${lastAction.type} action for ${lastAction.post.platform}`)
  }

  const [copiedCaption, setCopiedCaption] = useState(false)
  const handleCopy = () => {
    if (!activePost) return
    const cleanProse = getCleanProse(activePost.caption)
    const tags = activeHashtags.join(' ')
    const fullText = tags ? `${cleanProse}\n\n${tags}` : cleanProse
    navigator.clipboard.writeText(fullText)
    setCopiedCaption(true)
    setTimeout(() => setCopiedCaption(false), 2000)
    showToast('✓ Caption copied to clipboard!')
  }

  // Calculate rotation and indicator opacities based on drag
  const rotationDeg = dragOffset.x * 0.05
  const leftOpacity = Math.min(1, Math.max(0, -dragOffset.x / SWIPE_THRESHOLD))
  const rightOpacity = Math.min(1, Math.max(0, dragOffset.x / SWIPE_THRESHOLD))

  // Channel summary counts
  const channelCounts = useMemo(() => {
    const counts = { all: posts.length, linkedin: 0, twitter: 0, instagram: 0, newsletter: 0 }
    posts.forEach(p => {
      const plat = (p.platform || '').toLowerCase()
      if (plat.includes('linkedin')) counts.linkedin++
      else if (plat.includes('twitter') || plat.includes('x')) counts.twitter++
      else if (plat.includes('instagram')) counts.instagram++
      else if (plat.includes('newsletter') || plat.includes('email')) counts.newsletter++
    })
    return counts
  }, [posts])

  const pendingCount = useMemo(() => {
    return posts.filter(p => !String(p.status || '').toLowerCase().startsWith('scheduled')).length
  }, [posts])

  return (
    <div className="w-full flex flex-col md:h-[calc(100vh-135px)] md:min-h-[560px] md:max-h-[760px] bg-[#faf8f5] dark:bg-[#0d1017] text-stone-900 dark:text-slate-100 font-sans transition-colors rounded-3xl overflow-hidden border border-slate-200/80 dark:border-[#1e2a3f] shadow-sm">
      
      {/* ── Top Header Bar (Matching Email Summarizer) ── */}
      <div className="bg-white dark:bg-[#121826] border-b border-slate-200 dark:border-[#1e2a3f] px-5 sm:px-6 py-3 flex flex-col md:flex-row md:items-center justify-between gap-3 shrink-0">
        <div className="flex items-center gap-3">
          <div className="w-9 h-9 rounded-2xl bg-indigo-50 dark:bg-indigo-950/60 border border-indigo-200 dark:border-indigo-800/60 flex items-center justify-center text-indigo-600 dark:text-indigo-400 shrink-0 shadow-2xs">
            <Rocket className="w-4.5 h-4.5" />
          </div>
          <div>
            <div className="flex items-center gap-2 flex-wrap">
              <h2 className="text-base font-bold text-slate-900 dark:text-white tracking-tight">
                Product Launch Sprint
              </h2>
              <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full bg-emerald-50 dark:bg-emerald-950/60 text-emerald-700 dark:text-emerald-400 border border-emerald-200 dark:border-emerald-800 text-[10px] font-semibold">
                <span className="w-1.5 h-1.5 rounded-full bg-emerald-500 animate-pulse" />
                Active Campaign
              </span>
              <span className="text-[10px] font-mono text-slate-400 uppercase tracking-wider px-2 py-0.5 rounded-md bg-slate-100 dark:bg-[#182234]">
                Marketing
              </span>
            </div>
            <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
              Review, edit, and 1-click schedule platform deliverables generated for {formData.name || 'your product'}.
            </p>
          </div>
        </div>

        {/* Header Tabs & Run Controls */}
        <div className="flex items-center gap-2 flex-wrap">
          <div className="inline-flex items-center p-1 rounded-xl bg-slate-100 dark:bg-[#182234] border border-slate-200 dark:border-[#223049] text-xs font-semibold">
            <button
              type="button"
              onClick={() => setActiveTab('review')}
              className={`px-3 py-1 rounded-lg transition-all cursor-pointer flex items-center gap-1.5 ${
                activeTab === 'review'
                  ? 'bg-white dark:bg-[#121826] text-blue-600 dark:text-blue-400 shadow-2xs'
                  : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white'
              }`}
            >
              <Layers className="w-3.5 h-3.5" />
              <span>Campaign & Review</span>
            </button>
            <button
              type="button"
              onClick={() => setActiveTab('visuals')}
              className={`px-3 py-1 rounded-lg transition-all cursor-pointer flex items-center gap-1.5 ${
                activeTab === 'visuals'
                  ? 'bg-white dark:bg-[#121826] text-blue-600 dark:text-blue-400 shadow-2xs'
                  : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white'
              }`}
            >
              <ImageIcon className="w-3.5 h-3.5" />
              <span>Visuals ({visuals.length})</span>
            </button>
            <button
              type="button"
              onClick={() => setActiveTab('schedule')}
              className={`px-3 py-1 rounded-lg transition-all cursor-pointer flex items-center gap-1.5 ${
                activeTab === 'schedule'
                  ? 'bg-white dark:bg-[#121826] text-blue-600 dark:text-blue-400 shadow-2xs'
                  : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white'
              }`}
            >
              <Calendar className="w-3.5 h-3.5" />
              <span>Schedule</span>
            </button>
            <button
              type="button"
              onClick={() => setActiveTab('logs')}
              className={`px-3 py-1 rounded-lg transition-all cursor-pointer flex items-center gap-1.5 ${
                activeTab === 'logs'
                  ? 'bg-white dark:bg-[#121826] text-blue-600 dark:text-blue-400 shadow-2xs'
                  : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white'
              }`}
            >
              <Clock className="w-3.5 h-3.5" />
              <span>Logs ({activityLogs.length})</span>
            </button>
          </div>

          {runsHistory.length > 1 && (
            <select
              value={executionResult.runId || executionResult.instance_id}
              onChange={(e) => {
                const selected = runsHistory.find(r => (r.runId || r.instance_id) === e.target.value)
                if (selected && onSelectRun) onSelectRun(selected)
              }}
              className="bg-white dark:bg-[#182234] border border-slate-200 dark:border-[#223049] text-slate-700 dark:text-slate-300 text-xs rounded-xl px-2.5 py-1.5 font-mono focus:outline-hidden cursor-pointer shadow-2xs"
            >
              {runsHistory.map((r, rIdx) => {
                const rId = r.runId || r.instance_id
                const rName = r.product_name || r.outputs?.name || rId?.slice(0, 8) || 'Campaign'
                return (
                  <option key={rId} value={rId}>
                    Run {rIdx + 1}: {rName}
                  </option>
                )
              })}
            </select>
          )}

          <button
            type="button"
            onClick={onStartNewRun}
            className="px-3 py-1.5 bg-white dark:bg-[#182234] hover:bg-slate-50 dark:hover:bg-[#202d44] text-slate-700 dark:text-slate-200 rounded-xl text-xs font-semibold border border-slate-200 dark:border-[#223049] shadow-2xs transition-all cursor-pointer flex items-center gap-1"
          >
            <Plus className="w-3.5 h-3.5" />
            <span>New Launch</span>
          </button>
        </div>
      </div>

      {/* ── Toast Notification Bar ── */}
      {toastMessage && (
        <div className="bg-blue-600 text-white text-xs font-semibold px-4 py-2 text-center shadow-md animate-in fade-in flex items-center justify-center gap-2 shrink-0">
          <CheckCircle2 className="w-3.5 h-3.5" />
          <span>{toastMessage}</span>
        </div>
      )}

      {/* ── TAB 1: CAMPAIGN & REVIEW (2-Column Layout) ── */}
      {activeTab === 'review' && (
        <div className="flex-1 min-h-0 flex flex-col md:flex-row overflow-hidden">
          
          {/* Left Column: Deliverables Queue Feeder */}
          <div className="w-full md:w-80 lg:w-96 shrink-0 h-full border-r border-slate-200 dark:border-[#1e2a3f] bg-white dark:bg-[#121826] flex flex-col">
            
            {/* Feeder Top Bar */}
            <div className="p-4 border-b border-slate-200 dark:border-[#1e2a3f] space-y-3">
              <div className="flex items-center justify-between">
                <div>
                  <h3 className="text-sm font-bold text-slate-900 dark:text-white">Deliverables</h3>
                  <p className="text-[11px] text-slate-500 font-mono">
                    {posts.length} posts staged • {pendingCount} in review
                  </p>
                </div>
                <span className="text-[10px] font-mono font-bold px-2 py-0.5 rounded-full bg-blue-50 dark:bg-blue-950/60 text-blue-700 dark:text-blue-300 border border-blue-200 dark:border-blue-900/60">
                  Sprint Queue
                </span>
              </div>

              {/* Channel Filter Pills */}
              <div className="flex items-center gap-1 flex-wrap">
                {[
                  { key: 'all', label: 'All', count: channelCounts.all },
                  { key: 'linkedin', label: 'LinkedIn', count: channelCounts.linkedin },
                  { key: 'twitter', label: 'X / Twitter', count: channelCounts.twitter },
                  { key: 'instagram', label: 'Instagram', count: channelCounts.instagram },
                  { key: 'newsletter', label: 'Newsletter', count: channelCounts.newsletter },
                ].map((ch) => (
                  <button
                    key={ch.key}
                    type="button"
                    onClick={() => {
                      setChannelFilter(ch.key)
                      setCurrentIndex(0)
                      setDragOffset({ x: 0, y: 0 })
                      setSwipeDirection(null)
                    }}
                    className={`px-2.5 py-1 rounded-lg text-xs font-semibold transition-all cursor-pointer flex items-center gap-1 ${
                      channelFilter === ch.key
                        ? 'bg-blue-600 text-white shadow-2xs'
                        : 'bg-slate-100 dark:bg-[#182234] text-slate-600 dark:text-slate-400 hover:bg-slate-200 dark:hover:bg-[#202c44]'
                    }`}
                  >
                    <span>{ch.label}</span>
                    <span className={`text-[10px] font-mono px-1 rounded-full ${
                      channelFilter === ch.key ? 'bg-white/20 text-white' : 'text-slate-500'
                    }`}>
                      {ch.count}
                    </span>
                  </button>
                ))}
              </div>

              {/* Search Bar */}
              <div className="relative">
                <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                <input
                  type="text"
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  placeholder="Search copy, angle, hook..."
                  className="w-full bg-slate-50 dark:bg-[#0b0f17] border border-slate-200 dark:border-[#223049] rounded-xl pl-8 pr-3 py-1.5 text-xs text-slate-900 dark:text-white placeholder:text-slate-400 focus:outline-hidden focus:border-blue-500 transition-colors"
                />
              </div>
            </div>

            {/* Scrollable Post Cards List */}
            <div className="flex-1 overflow-y-auto divide-y divide-slate-100 dark:divide-[#1a2336]">
              {filteredPosts.length === 0 ? (
                <div className="p-8 text-center text-xs text-slate-400">
                  No deliverables match the selected filter.
                </div>
              ) : (
                filteredPosts.map((post, idx) => {
                  const isSelected = currentIndex === idx
                  const cleanProse = getCleanProse(post.caption)
                  const targetTime = post.scheduledTime || `${formatDateReadable ? formatDateReadable(formData.date) : 'Launch Day'} • 9:00 AM`

                  return (
                    <div
                      key={post.id}
                      onClick={() => setCurrentIndex(idx)}
                      className={`p-3.5 transition-all cursor-pointer select-none ${
                        isSelected
                          ? 'bg-blue-50/70 dark:bg-blue-950/40 border-l-4 border-blue-600 dark:border-blue-500'
                          : 'hover:bg-slate-50 dark:hover:bg-[#161d2c]'
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <div className="flex items-center gap-2">
                          <ToolLogo name={post.platform} className="w-4 h-4 shrink-0" />
                          <span className="text-xs font-bold text-slate-900 dark:text-white">
                            {post.platform}
                          </span>
                        </div>
                        <span className={`text-[9px] font-mono px-2 py-0.5 rounded-full font-bold ${
                          String(post.status || '').toLowerCase().startsWith('scheduled')
                            ? 'bg-emerald-50 dark:bg-emerald-950/60 text-emerald-700 dark:text-emerald-300 border border-emerald-200 dark:border-emerald-800'
                            : post.status === 'Draft'
                            ? 'bg-amber-50 dark:bg-amber-950/60 text-amber-700 dark:text-amber-300 border border-amber-200 dark:border-amber-800'
                            : post.status === 'Revised'
                            ? 'bg-purple-50 dark:bg-purple-950/60 text-purple-700 dark:text-purple-300 border border-purple-200 dark:border-purple-800'
                            : 'bg-blue-50 dark:bg-blue-950/60 text-blue-700 dark:text-blue-300 border border-blue-200 dark:border-blue-800'
                        }`}>
                          {post.status}
                        </span>
                      </div>

                      <div className="text-[11px] font-semibold text-slate-700 dark:text-slate-300 mt-1 line-clamp-1">
                        {post.assignedRole}
                      </div>

                      <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5 line-clamp-2 leading-relaxed">
                        {cleanProse}
                      </p>

                      <div className="mt-2 flex items-center justify-between text-[10px] font-mono text-slate-400">
                        <span>{targetTime}</span>
                        <span>{post.caption?.length || 0} chars</span>
                      </div>
                    </div>
                  )
                })
              )}
            </div>

          </div>

          {/* Right Column: AI Campaign Review Card Deck */}
          <div className="flex-1 min-h-0 flex flex-col bg-slate-50/50 dark:bg-[#0c121e] overflow-y-auto p-4 sm:p-5">
            
            {/* Review Deck Header Sub-bar */}
            <div className="flex items-center justify-between pb-3 border-b border-slate-200/80 dark:border-[#1e2a3f]">
              <div className="flex items-center gap-2">
                <span className="w-2 h-2 rounded-full bg-blue-600 animate-pulse" />
                <span className="text-xs font-bold text-slate-900 dark:text-white">
                  AI Campaign Review Mode
                </span>
                <span className="text-xs text-slate-400">•</span>
                <span className="text-xs text-slate-500 font-mono">
                  {pendingCount} pending review
                </span>
              </div>

              {filteredPosts.length > 0 && (
                <div className="flex items-center gap-2">
                  <span className="text-xs font-mono text-slate-500">
                    {currentIndex + 1} of {filteredPosts.length}
                  </span>
                  <div className="flex items-center gap-1">
                    <button
                      type="button"
                      disabled={currentIndex === 0}
                      onClick={() => setCurrentIndex(prev => Math.max(0, prev - 1))}
                      className="p-1 rounded-lg border border-slate-200 dark:border-[#223049] text-slate-600 dark:text-slate-400 disabled:opacity-40 hover:bg-white dark:hover:bg-[#182234] transition-colors cursor-pointer"
                      title="Previous (ArrowUp)"
                    >
                      <ArrowLeft className="w-3.5 h-3.5" />
                    </button>
                    <button
                      type="button"
                      disabled={currentIndex >= filteredPosts.length - 1}
                      onClick={() => setCurrentIndex(prev => Math.min(filteredPosts.length - 1, prev + 1))}
                      className="p-1 rounded-lg border border-slate-200 dark:border-[#223049] text-slate-600 dark:text-slate-400 disabled:opacity-40 hover:bg-white dark:hover:bg-[#182234] transition-colors cursor-pointer"
                      title="Next (ArrowDown)"
                    >
                      <ArrowRight className="w-3.5 h-3.5" />
                    </button>
                  </div>
                </div>
              )}
            </div>

            {/* Interactive Card Deck Center */}
            <div className="relative w-full flex-1 flex items-center justify-center py-3">
              
              {/* Stacked Card Deck Wrapper */}
              <div className="relative w-full max-w-[540px] lg:max-w-[560px] mx-auto flex items-center justify-center">

                {/* Left Swipe Arrow (Revise / Draft) */}
                <button
                  type="button"
                  onClick={triggerSwipeLeft}
                  title="Revise / Draft (Swipe Left)"
                  className={`hidden sm:flex absolute -left-12 lg:-left-14 top-1/2 -translate-y-1/2 z-30 w-9 h-9 rounded-full border items-center justify-center transition-all cursor-pointer shadow-xs ${
                    leftOpacity > 0.4
                      ? 'bg-rose-500 text-white border-rose-600 scale-110 shadow-md'
                      : 'bg-white/90 dark:bg-[#151c2a] text-rose-500 border-slate-200 dark:border-[#233048] hover:border-rose-300 hover:scale-105'
                  }`}
                >
                  <ArrowLeft className="w-4 h-4" />
                </button>

                {/* Right Swipe Arrow (Schedule Post) */}
                <button
                  type="button"
                  onClick={triggerSwipeRight}
                  title="Schedule Post (Swipe Right)"
                  className={`hidden sm:flex absolute -right-12 lg:-right-14 top-1/2 -translate-y-1/2 z-30 w-9 h-9 rounded-full border items-center justify-center transition-all cursor-pointer shadow-xs ${
                    rightOpacity > 0.4
                      ? 'bg-emerald-500 text-white border-emerald-600 scale-110 shadow-md'
                      : 'bg-white/90 dark:bg-[#151c2a] text-emerald-500 border-slate-200 dark:border-[#233048] hover:border-emerald-300 hover:scale-105'
                  }`}
                >
                  <ArrowRight className="w-4 h-4" />
                </button>

                {/* Stacked Background Card 3 (Lowest) - perfectly aligned, no tilt */}
                {thirdPost && (
                  <div
                    className="absolute inset-0 rounded-3xl bg-slate-100 dark:bg-[#0f172a] border border-slate-200/70 dark:border-[#1e293b] shadow-xs pointer-events-none transition-transform"
                    style={{
                      transform: 'translateY(14px) scale(0.94)',
                      zIndex: 10,
                    }}
                  />
                )}

                {/* Stacked Background Card 2 (Middle) - perfectly aligned, no tilt */}
                {nextPost && (
                  <div
                    className="absolute inset-0 rounded-3xl bg-white dark:bg-[#131c2e] border border-slate-200/80 dark:border-[#202d42] shadow-sm pointer-events-none transition-transform"
                    style={{
                      transform: `translateY(${isDragging ? 5 : 7}px) scale(${isDragging ? 0.98 : 0.97})`,
                      zIndex: 15,
                    }}
                  />
                )}

                {/* Active Focused Card (Top) */}
                {activePost ? (
                  <div
                    ref={cardRef}
                    onMouseDown={handleMouseDown}
                    onTouchStart={handleTouchStart}
                    className={`relative z-20 w-full bg-white dark:bg-[#121826] border border-slate-200/90 dark:border-[#233048] rounded-3xl p-4 sm:p-6 shadow-xl transition-shadow select-none cursor-grab active:cursor-grabbing ${
                      isDragging ? 'shadow-2xl' : 'hover:shadow-xl'
                    }`}
                    style={{
                      transform: swipeDirection === 'right'
                        ? 'translateX(120%) rotate(12deg)'
                        : swipeDirection === 'left'
                        ? 'translateX(-120%) rotate(-12deg)'
                        : `translate3d(${dragOffset.x}px, ${dragOffset.y}px, 0) rotate(${rotationDeg}deg)`,
                      transition: isDragging ? 'none' : 'transform 0.25s ease-out',
                    }}
                  >
                    {/* Card Meta Top Header */}
                    <div className="flex items-center justify-between pb-3 border-b border-slate-100 dark:border-[#1a2336] gap-3 flex-wrap no-drag">
                      <div className="flex items-center gap-2.5">
                        <div className="w-9 h-9 rounded-xl bg-slate-50 dark:bg-[#182234] border border-slate-200 dark:border-[#223049] flex items-center justify-center shrink-0 shadow-2xs">
                          <ToolLogo name={activePost.platform} className="w-4 h-4" />
                        </div>
                        <div>
                          <div className="flex items-center gap-2">
                            <h4 className="text-xs sm:text-sm font-bold text-slate-900 dark:text-white">
                              {activePost.platform} Deliverable
                            </h4>
                            <span className={`text-[9px] sm:text-[10px] font-mono px-2 py-0.5 rounded-full font-bold ${
                              String(activePost.status || '').toLowerCase().startsWith('scheduled')
                                ? 'bg-emerald-50 dark:bg-emerald-950/60 text-emerald-700 dark:text-emerald-300 border border-emerald-200 dark:border-emerald-800'
                                : activePost.status === 'Draft'
                                ? 'bg-amber-50 dark:bg-amber-950/60 text-amber-700 dark:text-amber-300 border border-amber-200 dark:border-amber-800'
                                : 'bg-blue-50 dark:bg-blue-950/60 text-blue-700 dark:text-blue-300 border border-blue-200 dark:border-blue-800'
                            }`}>
                              {activePost.status}
                            </span>
                          </div>
                          <p className="text-[10px] sm:text-[11px] font-mono text-slate-400 mt-0.5">
                            {activePost.scheduledTime || `${formatDateReadable ? formatDateReadable(formData.date) : 'Launch Day'} • 9:00 AM`}
                          </p>
                        </div>
                      </div>

                      <div className="flex items-center gap-2">
                        <button
                          type="button"
                          onClick={handleCopy}
                          className="p-1.5 rounded-xl border border-slate-200 dark:border-[#223049] hover:bg-slate-50 dark:hover:bg-[#182234] text-slate-600 dark:text-slate-400 transition-colors cursor-pointer"
                          title="Copy caption to clipboard"
                        >
                          {copiedCaption ? <Check className="w-4 h-4 text-emerald-500" /> : <Copy className="w-4 h-4" />}
                        </button>
                      </div>
                    </div>

                    {/* Card Title & Role Hook */}
                    <div className="py-2.5">
                      <h3 className="text-sm sm:text-base font-bold text-slate-900 dark:text-white tracking-tight leading-snug line-clamp-2">
                        "{activePost.assignedRole}: {formData.name || 'Launch Campaign'}"
                      </h3>
                      <div className="mt-1.5 flex items-center gap-2 flex-wrap">
                        <span className="text-[10px] sm:text-[11px] font-semibold px-2 py-0.5 rounded-full bg-blue-50 dark:bg-blue-950/50 text-blue-700 dark:text-blue-300 border border-blue-200 dark:border-blue-900/50">
                          Angle: {activePost.assignedRole}
                        </span>
                        <span className="text-[10px] sm:text-[11px] font-mono text-slate-500">
                          {activePost.caption?.length || 0} / {getPlatformCharLimit(activePost.platform)} chars
                        </span>
                      </div>
                    </div>

                    {activeVisual && (
                      <div className="grid grid-cols-1 md:grid-cols-2 gap-3 no-drag">
                        {activeVisual.url && <div className="relative aspect-video rounded-xl overflow-hidden bg-slate-900 border border-slate-200 dark:border-[#233048] group">
                          <img src={activeVisual.url} alt={activeVisual.role || 'Campaign visual'} className="w-full h-full object-cover" />
                          <div className="absolute inset-x-0 bottom-0 flex items-center justify-between gap-2 bg-gradient-to-t from-black/70 to-transparent p-2.5">
                            <span className="text-[10px] font-semibold text-white">{activeVisual.role || 'Campaign image'}</span>
                            {onDownloadAsset && <button type="button" onClick={() => onDownloadAsset(activeVisual.url, `${activePost.platform.toLowerCase()}_asset.jpg`)} className="rounded-lg bg-black/60 px-2 py-1 text-[10px] font-semibold text-white"><Download className="mr-1 inline h-3 w-3" />Download</button>}
                          </div>
                        </div>}
                        <div className="rounded-xl border border-slate-200 dark:border-[#233048] bg-slate-50 dark:bg-[#0b0f17] p-2.5 space-y-2">
                          {activeVideoFormats.length > 1 && <div className="flex gap-1 rounded-lg bg-white dark:bg-[#121826] p-1">{activeVideoFormats.map(format => <button key={format} type="button" onClick={() => setPromoVideoFormat(format)} className={`flex-1 rounded-md px-2 py-1 text-[10px] font-semibold ${promoVideoFormat === format ? 'bg-blue-600 text-white' : 'text-slate-500'}`}>{format === 'short' ? 'Story / Reel · 9:16' : format === 'square' ? 'Feed · 1:1' : 'Landscape · 16:9'}</button>)}</div>}
                          <div className="px-1 text-[10px] font-semibold text-slate-600 dark:text-slate-300">{promoVideoFormat === 'short' ? 'Vertical social cut · 20 sec' : promoVideoFormat === 'square' ? 'Square feed cut · 20 sec' : 'Landscape brand film · 60 sec'} · generated automatically</div>
                          {activePromoVideo?.url
                            ? <video className="w-full max-h-40 rounded-lg bg-black" src={activePromoVideo.url} controls playsInline />
                            : <div className="aspect-video rounded-lg bg-slate-900/5 dark:bg-white/5 flex items-center justify-center text-xs text-slate-500">{activePromoVideo?.loading ? `Rendering ${promoVideoFormat} video…` : `${promoVideoFormat === 'short' ? 'Vertical 9:16 social cut' : promoVideoFormat === 'square' ? 'Square 1:1 feed cut' : 'Landscape 16:9 brand film'}`}</div>}
                          {activePromoVideo?.url
                            ? <a className="block text-center text-xs font-semibold text-blue-600 underline" href={activePromoVideo.url} download={`campaign_${activeVisualId}_${promoVideoFormat}.mp4`}>Download MP4</a>
                            : <div className="rounded-lg bg-white dark:bg-[#121826] p-2 text-center text-[10px] text-slate-500">{activePromoVideo?.loading ? `Rendering campaign video · ${activePromoVideo.progress_percent || 0}%` : 'Video rendering starts automatically when the image is ready.'}{activePromoVideo?.loading && <div className="mt-1.5 h-1 overflow-hidden rounded-full bg-slate-200 dark:bg-slate-700"><div className="h-full rounded-full bg-blue-600 transition-all" style={{ width: `${activePromoVideo.progress_percent || 0}%` }} /></div>}</div>}
                          {activePromoVideo?.error && <p className="text-[11px] text-rose-600">{activePromoVideo.error}</p>}
                        </div>
                      </div>
                    )}

                    {/* Executive Post Copy Box */}
                    <div className="rounded-2xl bg-slate-50/80 dark:bg-[#0b0f17]/80 border border-slate-200/80 dark:border-[#1a2336] p-3 text-xs sm:text-sm text-slate-800 dark:text-slate-200 whitespace-pre-wrap leading-relaxed font-sans max-h-32 sm:max-h-36 overflow-y-auto no-drag">
                      {getCleanProse(activePost.caption)}
                    </div>

                    {/* Hashtags Strip */}
                    {activeHashtags.length > 0 && (
                      <div className="pt-2 flex items-center gap-1.5 flex-wrap no-drag">
                        {activeHashtags.map((h, hIdx) => (
                          <span
                            key={hIdx}
                            className="text-[10px] sm:text-[11px] font-mono font-medium text-blue-600 dark:text-blue-400 bg-blue-50 dark:bg-blue-950/40 px-2 py-0.5 rounded-lg border border-blue-200 dark:border-blue-900/40"
                          >
                            {h}
                          </span>
                        ))}
                      </div>
                    )}

                    {/* Card Bottom Direct Actions */}
                    <div className="pt-3 mt-2.5 border-t border-slate-100 dark:border-[#1a2336] flex items-center justify-between gap-2.5 flex-wrap no-drag">
                      <button
                        type="button"
                        onClick={triggerSwipeLeft}
                        className="px-3.5 py-2 rounded-xl text-xs font-semibold bg-slate-100 hover:bg-slate-200 dark:bg-[#182234] dark:hover:bg-[#202d44] text-slate-700 dark:text-slate-200 transition-all cursor-pointer flex items-center gap-1.5"
                      >
                        <RotateCcw className="w-3.5 h-3.5 text-rose-500" />
                        <span>Revise Copy (← Swipe Left)</span>
                      </button>

                      <button
                        type="button"
                        onClick={triggerSwipeRight}
                        className="px-4 py-2 rounded-xl text-xs font-bold bg-blue-600 hover:bg-blue-500 text-white shadow-sm transition-all cursor-pointer flex items-center gap-1.5 hover:scale-[1.02]"
                      >
                        <Calendar className="w-3.5 h-3.5" />
                        <span>Schedule Post (Swipe Right →)</span>
                      </button>
                    </div>

                  </div>
                ) : (
                  <div className="text-center p-12 bg-white dark:bg-[#121826] rounded-3xl border border-slate-200 dark:border-[#233048] w-full">
                    <CheckCircle2 className="w-12 h-12 text-emerald-500 mx-auto mb-3" />
                    <h3 className="text-base font-bold text-slate-900 dark:text-white">All Deliverables Reviewed!</h3>
                    <p className="text-xs text-slate-500 mt-1">
                      Every staged post has been scheduled or saved. You can review scheduled dispatches in the Schedule tab.
                    </p>
                    <button
                      type="button"
                      onClick={() => setActiveTab('schedule')}
                      className="mt-4 px-4 py-2 bg-blue-600 hover:bg-blue-500 text-white text-xs font-bold rounded-xl cursor-pointer"
                    >
                      View Launch Schedule
                    </button>
                  </div>
                )}

              </div>

            </div>

            {/* Bottom Controls Bar (Matching Email Summarizer) */}
            <div className="pt-4 flex items-center justify-center gap-4 no-drag">
              {/* Undo Button */}
              <button
                type="button"
                disabled={undoStack.length === 0}
                onClick={handleUndo}
                className="w-10 h-10 rounded-full bg-white dark:bg-[#182234] border border-slate-200 dark:border-[#223049] flex items-center justify-center text-slate-600 dark:text-slate-300 disabled:opacity-40 hover:bg-slate-100 dark:hover:bg-[#202d44] transition-colors cursor-pointer shadow-2xs"
                title="Undo last action"
              >
                <Undo2 className="w-4 h-4" />
              </button>

              {/* Revise / Edit Button */}
              <button
                type="button"
                onClick={triggerSwipeLeft}
                className="w-10 h-10 rounded-full bg-rose-50 dark:bg-rose-950/40 border border-rose-200 dark:border-rose-900/60 flex items-center justify-center text-rose-600 dark:text-rose-400 hover:bg-rose-100 dark:hover:bg-rose-900/60 transition-colors cursor-pointer shadow-2xs"
                title="Revise / Options (Swipe Left)"
              >
                <Edit3 className="w-4 h-4" />
              </button>

              {/* Copy Button */}
              <button
                type="button"
                onClick={handleCopy}
                className="w-10 h-10 rounded-full bg-white dark:bg-[#182234] border border-slate-200 dark:border-[#223049] flex items-center justify-center text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-[#202d44] transition-colors cursor-pointer shadow-2xs"
                title="Copy caption"
              >
                {copiedCaption ? <Check className="w-4 h-4 text-emerald-500" /> : <Copy className="w-4 h-4" />}
              </button>

              {/* Schedule Button */}
              <button
                type="button"
                onClick={triggerSwipeRight}
                className="w-10 h-10 rounded-full bg-emerald-50 dark:bg-emerald-950/40 border border-emerald-200 dark:border-emerald-900/60 flex items-center justify-center text-emerald-600 dark:text-emerald-400 hover:bg-emerald-100 dark:hover:bg-emerald-900/60 transition-colors cursor-pointer shadow-2xs"
                title="Schedule Post (Swipe Right)"
              >
                <Calendar className="w-4 h-4" />
              </button>

              {/* Google Calendar Web Link */}
              {activePost && (
                <a
                  href={`https://calendar.google.com/calendar/render?action=TEMPLATE&text=${encodeURIComponent(`[Launch] ${activePost.platform}: ${activePost.assignedRole}`)}&details=${encodeURIComponent(activePost.caption || '')}`}
                  target="_blank"
                  rel="noreferrer"
                  className="w-10 h-10 rounded-full bg-white dark:bg-[#182234] border border-slate-200 dark:border-[#223049] flex items-center justify-center text-blue-600 hover:bg-blue-50 dark:hover:bg-blue-950/40 transition-colors cursor-pointer shadow-2xs"
                  title="Open in Google Calendar"
                >
                  <ExternalLink className="w-4 h-4" />
                </a>
              )}
            </div>

          </div>

        </div>
      )}

      {/* ── TAB 2: VISUAL ASSETS GALLERY ── */}
      {activeTab === 'visuals' && (
        <div className="flex-1 p-6 sm:p-8 overflow-y-auto space-y-6">
          <div className="flex items-center justify-between flex-wrap gap-3">
            <div>
              <h3 className="text-base font-bold text-slate-900 dark:text-white">Campaign Visual Assets</h3>
              <p className="text-xs text-slate-500 mt-0.5">
                {visuals.length} photorealistic assets synthesized for your multi-channel launch campaign.
              </p>
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 items-start gap-4">
            {visuals.map((vis, vIdx) => {
              const imgUrl = vis.generated_asset_url || vis.url
              const visualId = vis.visual_id || vis.id
              const status = imgUrl ? 'ready' : (vis.status || 'pending_generation')
              const video = promoVideos[`${visualId}:${promoVideoFormat}`]
              const linkedPost = (executionResult?.posts || []).find(post => post.visual_id === visualId)
              const role = vis.role || vis.visual_role || (vIdx === 0 ? 'Product Hero' : vIdx === 1 ? 'Workflow DAG UI' : 'Collaborative Operations')
              const prompt = vis.prompt || vis.visual_prompt || 'Commercial studio visual.'

              return (
                <div
                  key={vIdx}
                  className="self-start rounded-2xl bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] p-4 flex flex-col gap-3 shadow-2xs hover:shadow-md transition-shadow"
                >
                  <div>
                    <div className="relative aspect-video rounded-xl overflow-hidden bg-slate-900 border border-slate-200/60 dark:border-[#233048] group">
                      {imgUrl ? (
                        <img
                          src={imgUrl}
                          alt={role}
                          className="w-full h-full object-cover group-hover:scale-105 transition-transform duration-300"
                        />
                      ) : (
                        <div className="w-full h-full flex flex-col items-center justify-center text-slate-500 text-xs">
                          {status === 'generating' || retryingVisuals[visualId] ? <Loader2 className="w-6 h-6 mb-1 animate-spin" /> : <ImageIcon className="w-6 h-6 mb-1" />}
                          <span>{retryingVisuals[visualId] || status === 'generating' ? 'Generating image…' : status === 'failed' ? 'Image generation failed' : 'Image not generated yet'}</span>
                        </div>
                      )}
                    </div>
                    <div className="mt-3">
                      <div className="flex items-center justify-between">
                        <span className="text-xs font-bold text-slate-900 dark:text-white">{role}</span>
                        <span className={`text-[10px] font-mono px-2 py-0.5 rounded-full font-semibold border ${status === 'ready' ? 'bg-emerald-50 dark:bg-emerald-950/60 text-emerald-700 dark:text-emerald-300 border-emerald-200 dark:border-emerald-800' : status === 'failed' ? 'bg-red-50 dark:bg-red-950/50 text-red-700 dark:text-red-300 border-red-200 dark:border-red-800' : 'bg-amber-50 dark:bg-amber-950/50 text-amber-700 dark:text-amber-300 border-amber-200 dark:border-amber-800'}`}>{status === 'ready' ? 'Ready' : retryingVisuals[visualId] || status === 'generating' ? 'Generating' : status === 'failed' ? 'Needs retry' : 'Waiting'}</span>
                      </div>
                      <p className="text-[11px] text-slate-500 mt-1 line-clamp-2 leading-relaxed font-mono">
                        {prompt}
                      </p>
                      {(vis.provider || vis.fallback_used) && <span className="mt-1 inline-flex rounded-full bg-violet-50 dark:bg-violet-950/40 px-2 py-0.5 text-[10px] font-medium text-violet-700 dark:text-violet-300">Generated with {vis.provider || 'fallback image provider'}</span>}
                    </div>
                  </div>

                  {vis.error && !imgUrl && <p className="text-[11px] text-red-600 dark:text-red-300">{vis.error}</p>}
                  {!imgUrl && onRetryCampaignVisual && (
                    <button type="button" disabled={Boolean(retryingVisuals[visualId])} onClick={() => retryCampaignVisual(vis)} className="w-full py-1.5 px-3 rounded-xl border border-amber-300 text-amber-800 dark:text-amber-200 text-xs font-semibold flex items-center justify-center gap-1.5 disabled:opacity-50">
                      {retryingVisuals[visualId] ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <RefreshCw className="w-3.5 h-3.5" />}
                      {retryingVisuals[visualId] ? 'Generating…' : 'Retry image'}
                    </button>
                  )}
                  {imgUrl && onGeneratePromoVideo && (
                    <div className="space-y-2">
                      <div className="text-[10px] font-semibold text-slate-600 dark:text-slate-300">{promoVideoFormat === 'short' ? 'Vertical 9:16 social cut' : promoVideoFormat === 'square' ? 'Square 1:1 feed cut' : 'Landscape 16:9 brand film'} · generated automatically</div>
                      {video?.url && <video className="w-full max-h-48 rounded-lg bg-black object-contain" src={video.url} controls playsInline />}
                      {video?.error && <p className="text-[11px] text-red-600 dark:text-red-300">{video.error}</p>}
                      {!video?.url && <div className="text-center text-[10px] text-slate-500">{video?.loading ? `Rendering campaign video · ${video.progress_percent || 0}%` : 'Video rendering starts automatically.'}{video?.loading && <div className="mt-1.5 h-1 overflow-hidden rounded-full bg-slate-200 dark:bg-slate-700"><div className="h-full rounded-full bg-blue-600 transition-all" style={{ width: `${video.progress_percent || 0}%` }} /></div>}</div>}
                      {video?.url && <a className="block text-center text-xs text-blue-600 underline" href={video.url} download={`campaign_${visualId}_${promoVideoFormat}.mp4`}>Download MP4</a>}
                      <p className="text-[10px] text-slate-500">{promoVideoFormat === 'long' ? '60 sec · 1920 × 1080 · landscape' : promoVideoFormat === 'square' ? '20 sec · 1080 × 1080 · square' : '20 sec · 1080 × 1920 · vertical'} · multi-shot campaign cut with timed captions.</p>
                    </div>
                  )}
                  {linkedPost?.caption && <div className="rounded-xl border border-slate-200 dark:border-[#233048] bg-slate-50 dark:bg-[#0b0f17] p-3">
                    <div className="mb-1 text-[10px] uppercase tracking-wide font-semibold text-slate-500">Matching {linkedPost.platform} caption</div>
                    <p className="text-xs leading-relaxed text-slate-700 dark:text-slate-300 line-clamp-4 whitespace-pre-wrap">{linkedPost.caption}</p>
                    <button type="button" className="mt-2 text-[11px] font-semibold text-blue-600 underline" onClick={() => { navigator.clipboard.writeText(linkedPost.caption); showToast('Post caption copied.') }}>Copy caption</button>
                  </div>}
                  <div className="pt-2 border-t border-slate-100 dark:border-[#1a2336] flex items-center gap-2">
                    {onDownloadAsset && imgUrl && (
                      <button
                        type="button"
                        onClick={() => onDownloadAsset(imgUrl, `launch_${role.toLowerCase().replace(/[^a-z0-9]/g, '_')}.jpg`)}
                        className="flex-1 py-1.5 px-3 rounded-xl bg-blue-600 hover:bg-blue-500 text-white text-xs font-semibold flex items-center justify-center gap-1.5 transition-colors cursor-pointer"
                      >
                        <Download className="w-3.5 h-3.5" />
                        <span>Download</span>
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => {
                        navigator.clipboard.writeText(prompt)
                        showToast('Prompt copied!')
                      }}
                      className="py-1.5 px-3 rounded-xl border border-slate-200 dark:border-[#233048] text-xs font-semibold text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-[#182234] transition-colors cursor-pointer"
                    >
                      Copy Prompt
                    </button>
                  </div>
                </div>
              )
            })}
          </div>
        </div>
      )}

      {/* ── TAB 3: LAUNCH SCHEDULE CALENDAR ── */}
      {activeTab === 'schedule' && (
        <div className="flex-1 p-6 sm:p-8 overflow-y-auto space-y-6 max-w-5xl mx-auto w-full">
          <div className="flex items-center justify-between flex-wrap gap-3 pb-3 border-b border-slate-200 dark:border-[#1e2a3f]">
            <div>
              <h3 className="text-base font-bold text-slate-900 dark:text-white flex items-center gap-2">
                <Calendar className="w-5 h-5 text-blue-600" />
                <span>Chronological Dispatch Schedule</span>
              </h3>
              <p className="text-xs text-slate-500 mt-0.5">
                Staged multi-channel posts aligned with your planned launch date ({formatDateReadable ? formatDateReadable(formData.date) : 'Launch Day'}).
              </p>
            </div>

            <div className="flex items-center gap-2 flex-wrap">
              <button
                type="button"
                onClick={onOpenAllCalendarTabs}
                className="px-3.5 py-1.5 rounded-xl border border-slate-200 dark:border-[#233048] bg-white dark:bg-[#182234] text-xs font-semibold text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-[#202d44] transition-colors cursor-pointer flex items-center gap-1.5 shadow-2xs"
              >
                <Calendar className="w-3.5 h-3.5 text-blue-500" />
                <span>Schedule All in 1-Click</span>
              </button>

              <button
                type="button"
                disabled={schedulingCalendar}
                onClick={onScheduleToGoogleCalendar}
                className="px-4 py-1.5 rounded-xl bg-blue-600 hover:bg-blue-500 text-white text-xs font-bold shadow-xs transition-colors cursor-pointer flex items-center gap-1.5"
              >
                {schedulingCalendar ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <RefreshCw className="w-3.5 h-3.5" />}
                <span>Sync Google Calendar</span>
              </button>
            </div>
          </div>

          <div className="space-y-2.5">
            {posts.map((post, idx) => (
              <div
                key={post.id || idx}
                className="p-3.5 rounded-2xl bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] flex items-center justify-between gap-3 shadow-2xs hover:border-slate-300 dark:hover:border-slate-600 transition-colors"
              >
                <div className="flex items-center gap-3 min-w-0">
                  <div className="w-9 h-9 rounded-xl bg-slate-50 dark:bg-[#182234] border border-slate-200 dark:border-[#223049] flex items-center justify-center shrink-0">
                    <ToolLogo name={post.platform} className="w-4 h-4" />
                  </div>
                  <div className="min-w-0">
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className="text-xs font-bold text-slate-900 dark:text-white">
                        {post.platform}
                      </span>
                      <span className="text-[10px] font-mono text-blue-600 dark:text-blue-400 font-semibold px-2 py-0.5 rounded-full bg-blue-50 dark:bg-blue-950/40 border border-blue-200 dark:border-blue-900/40">
                        {post.scheduledTime || `${formatDateReadable ? formatDateReadable(formData.date) : 'Launch Day'} • 9:00 AM`}
                      </span>
                      <span className="text-[10px] font-semibold text-slate-500">
                        {post.assignedRole}
                      </span>
                    </div>
                    <p className="text-[11px] text-slate-600 dark:text-slate-400 truncate mt-0.5 max-w-xl">
                      {getCleanProse(post.caption)}
                    </p>
                  </div>
                </div>

                <div className="flex items-center gap-2 shrink-0">
                  {Array.isArray(post.scheduledChannels) && post.scheduledChannels.length > 0 && (
                    <div className="hidden sm:flex items-center gap-1">
                      {post.scheduledChannels.slice(0, 3).map(ch => (
                        <span key={ch} className="text-[10px] px-1.5 py-0.5 rounded bg-slate-100 dark:bg-[#182234] text-slate-600 dark:text-slate-300 border border-slate-200 dark:border-[#233048]">
                          {ch}
                        </span>
                      ))}
                    </div>
                  )}
                  <span className={`text-[10px] font-mono px-2.5 py-0.5 rounded-full font-bold ${
                    String(post.status || '').toLowerCase().startsWith('scheduled')
                      ? 'bg-emerald-50 dark:bg-emerald-950/60 text-emerald-700 dark:text-emerald-300 border border-emerald-200 dark:border-emerald-800'
                      : 'bg-blue-50 dark:bg-blue-950/60 text-blue-700 dark:text-blue-300 border border-blue-200 dark:border-blue-800'
                  }`}>
                    {post.status}
                  </span>
                  {onDirectPost && (
                    <button
                      type="button"
                      onClick={() => onDirectPost(post, idx)}
                      className="px-2.5 py-1 rounded-lg border border-slate-200 dark:border-[#233048] bg-white dark:bg-[#182234] hover:border-blue-400 text-[11px] font-semibold text-slate-700 dark:text-slate-200 transition-colors cursor-pointer"
                      title="Copy caption, download visual, and open platform"
                    >
                      Publish
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* ── TAB 4: ACTIVITY LOGS ── */}
      {activeTab === 'logs' && (
        <div className="flex-1 p-6 sm:p-8 overflow-y-auto space-y-4 max-w-3xl mx-auto w-full">
          <div>
            <h3 className="text-base font-bold text-slate-900 dark:text-white">Campaign Execution Logs</h3>
            <p className="text-xs text-slate-500 mt-0.5">
              Live audit trail of generated, revised, and scheduled campaign deliverables.
            </p>
          </div>

          <div className="space-y-2 pt-2">
            {activityLogs.map((log) => (
              <div
                key={log.id}
                className="p-3 rounded-2xl bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] flex items-center justify-between gap-3 text-xs shadow-2xs"
              >
                <div className="flex items-center gap-3">
                  <div className={`w-2 h-2 rounded-full ${
                    log.type === 'success' ? 'bg-emerald-500' : log.type === 'archive' ? 'bg-rose-500' : 'bg-blue-500'
                  }`} />
                  <div>
                    <div className="font-bold text-slate-900 dark:text-white flex items-center gap-2">
                      <span>{log.action}</span>
                      {log.platform && (
                        <span className="text-[10px] font-mono text-slate-400 font-normal">
                          [{log.platform}]
                        </span>
                      )}
                    </div>
                    <div className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5">
                      {log.detail}
                    </div>
                  </div>
                </div>
                <span className="text-[10px] font-mono text-slate-400 shrink-0">
                  {log.timestamp}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* ── MODAL: SCHEDULE & MULTI-CHANNEL DISPATCH (SWIPED RIGHT) ── */}
      {showScheduleModal && activePost && (
        <div className="fixed inset-0 z-50 bg-black/60 backdrop-blur-xs flex items-center justify-center p-4 animate-in fade-in duration-150">
          <div className="w-full max-w-lg bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] rounded-3xl p-6 shadow-2xl space-y-5 animate-in zoom-in-95 duration-200">
            
            {/* Modal Header */}
            <div className="flex items-center justify-between pb-3 border-b border-slate-100 dark:border-[#1a2336]">
              <div className="flex items-center gap-2.5">
                <div className="w-9 h-9 rounded-xl bg-emerald-50 dark:bg-emerald-950/60 border border-emerald-200 dark:border-emerald-800 flex items-center justify-center text-emerald-600">
                  <Calendar className="w-5 h-5" />
                </div>
                <div>
                  <h3 className="text-sm font-bold text-slate-900 dark:text-white">
                    Schedule Deliverable
                  </h3>
                  <p className="text-[11px] text-slate-500">
                    Select publishing channels and confirm scheduled dispatch.
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setShowScheduleModal(false)}
                className="p-1 rounded-lg text-slate-400 hover:text-slate-600 dark:hover:text-slate-200 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            {/* Post Summary Preview */}
            <div className="p-3 rounded-2xl bg-slate-50 dark:bg-[#0b0f17] border border-slate-200/80 dark:border-[#1e2a3f] text-xs space-y-1">
              <div className="flex items-center gap-2 font-bold text-slate-900 dark:text-white">
                <ToolLogo name={activePost.platform} className="w-3.5 h-3.5" />
                <span>{activePost.assignedRole}</span>
              </div>
              <p className="text-slate-600 dark:text-slate-400 line-clamp-2 text-[11px]">
                {getCleanProse(activePost.caption)}
              </p>
            </div>

            {/* Destinations Checklist */}
            <div className="space-y-2">
              <label className="text-xs font-bold text-slate-900 dark:text-white">
                Select Channels & Calendar:
              </label>

              <div className="grid grid-cols-2 gap-2">
                {[
                  { id: 'LinkedIn', label: 'LinkedIn', tool: 'linkedin' },
                  { id: 'Instagram', label: 'Instagram', tool: 'instagram' },
                  { id: 'X / Twitter', label: 'X / Twitter', tool: 'twitter' },
                  { id: 'YouTube', label: 'YouTube', tool: 'youtube' },
                  { id: 'Newsletter', label: 'Newsletter', tool: 'gmail' },
                  { id: 'Google Calendar', label: 'Google Calendar', tool: 'calendar' },
                ].map((ch) => {
                  const isChecked = selectedChannelsToPost.includes(ch.id)
                  return (
                    <button
                      key={ch.id}
                      type="button"
                      onClick={() => {
                        setSelectedChannelsToPost(prev =>
                          prev.includes(ch.id) ? prev.filter(c => c !== ch.id) : [...prev, ch.id]
                        )
                      }}
                      className={`p-2.5 rounded-xl border text-xs font-semibold flex items-center justify-between transition-all cursor-pointer ${
                        isChecked
                          ? 'bg-blue-50 dark:bg-blue-950/60 border-blue-500 text-blue-700 dark:text-blue-300 ring-1 ring-blue-500/30'
                          : 'bg-white dark:bg-[#182234] border-slate-200 dark:border-[#223049] text-slate-700 dark:text-slate-300 hover:border-slate-400'
                      }`}
                    >
                      <div className="flex items-center gap-2">
                        <ToolLogo name={ch.tool} className="w-4 h-4 shrink-0" />
                        <span>{ch.label}</span>
                      </div>
                      <div className={`w-4 h-4 rounded flex items-center justify-center text-[10px] ${
                        isChecked ? 'bg-blue-600 text-white' : 'border border-slate-300 dark:border-slate-600'
                      }`}>
                        {isChecked && <Check className="w-3 h-3 stroke-[3]" />}
                      </div>
                    </button>
                  )
                })}
              </div>

              {selectedChannelsToPost.some(channel => ['LinkedIn', 'Instagram'].includes(channel)) && (
                <div className="rounded-xl border border-amber-200 dark:border-amber-900 bg-amber-50 dark:bg-amber-950/30 p-3 text-[11px] leading-relaxed text-amber-900 dark:text-amber-200">
                  Publishing is not connected for LinkedIn or Instagram yet. Download the image or MP4 and upload it there manually; copy the caption from this post card.
                </div>
              )}

              <p className="text-[11px] text-slate-500 dark:text-slate-400">
                {selectedChannelsToPost.includes('YouTube')
      ? 'YouTube uploads the generated campaign video and schedules it on your channel. Other selected channels are saved to Isolate for manual publishing. Google Calendar adds a reminder when selected.'
                  : 'Queues this post in your Isolate Schedule tab for manual publishing. Google Calendar adds a reminder event when selected.'}
              </p>
            </div>

            {youtubeScheduleMessage && <div role="status" className="rounded-lg bg-blue-50 dark:bg-blue-950/30 px-3 py-2 text-xs text-blue-700 dark:text-blue-300">{youtubeScheduleMessage}</div>}

            {/* Scheduled Date & Time Inputs */}
            <div className="grid grid-cols-2 gap-3">
              <div className="space-y-1">
                <label className="text-xs font-bold text-slate-900 dark:text-white">
                  Date
                </label>
                <input
                  type="date"
                  value={customScheduleDate}
                  onChange={(e) => setCustomScheduleDate(e.target.value)}
                  className="w-full bg-slate-50 dark:bg-[#0b0f17] border border-slate-200 dark:border-[#223049] rounded-xl px-3 py-2 text-xs font-mono text-slate-900 dark:text-white focus:outline-hidden focus:border-blue-500"
                />
              </div>
              <div className="space-y-1">
                <label className="text-xs font-bold text-slate-900 dark:text-white">
                  Time
                </label>
                <input
                  type="time"
                  value={customScheduleTime}
                  onChange={(e) => setCustomScheduleTime(e.target.value)}
                  className="w-full bg-slate-50 dark:bg-[#0b0f17] border border-slate-200 dark:border-[#223049] rounded-xl px-3 py-2 text-xs font-mono text-slate-900 dark:text-white focus:outline-hidden focus:border-blue-500"
                />
              </div>
            </div>

            {/* Action Buttons */}
            <div className="flex items-center justify-end gap-2.5 pt-2 border-t border-slate-100 dark:border-[#1a2336]">
              <button
                type="button"
                onClick={() => setShowScheduleModal(false)}
                className="px-4 py-2 rounded-xl text-xs font-medium text-slate-600 dark:text-slate-400 hover:bg-slate-100 dark:hover:bg-[#182234] transition-colors cursor-pointer"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={directPosting || selectedChannelsToPost.length === 0}
                onClick={handleConfirmSchedule}
                className="px-5 py-2 rounded-xl bg-blue-600 hover:bg-blue-500 disabled:opacity-50 text-white text-xs font-bold shadow-md transition-all cursor-pointer flex items-center gap-1.5"
              >
                {directPosting ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Calendar className="w-3.5 h-3.5" />}
                <span>Confirm & Schedule ({selectedChannelsToPost.length})</span>
              </button>
            </div>

          </div>
        </div>
      )}

      {/* ── MODAL: REVISE, CHANGE INPUT OR DRAFT (SWIPED LEFT) ── */}
      {showReviseModal && activePost && (
        <div className="fixed inset-0 z-50 bg-black/60 backdrop-blur-xs flex items-center justify-center p-4 animate-in fade-in duration-150">
          <div className="w-full max-w-lg bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] rounded-3xl p-6 shadow-2xl space-y-5 animate-in zoom-in-95 duration-200">
            
            {/* Modal Header */}
            <div className="flex items-center justify-between pb-3 border-b border-slate-100 dark:border-[#1a2336]">
              <div className="flex items-center gap-2.5">
                <div className="w-9 h-9 rounded-xl bg-rose-50 dark:bg-rose-950/60 border border-rose-200 dark:border-rose-800 flex items-center justify-center text-rose-600">
                  <RotateCcw className="w-5 h-5" />
                </div>
                <div>
                  <h3 className="text-sm font-bold text-slate-900 dark:text-white">
                    Revise Deliverable
                  </h3>
                  <p className="text-[11px] text-slate-500">
                    Re-generate with AI tone, edit copy manually, or save as draft.
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setShowReviseModal(false)}
                className="p-1 rounded-lg text-slate-400 hover:text-slate-600 dark:hover:text-slate-200 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            {/* Mode 1: AI Tone Selector */}
            <div className="space-y-2">
              <label className="text-xs font-bold text-slate-900 dark:text-white flex items-center justify-between">
                <span>1. Re-generate Tone with AI:</span>
                <span className="text-[10px] font-mono text-blue-600">Instant Preview</span>
              </label>

              <div className="flex items-center gap-1.5 flex-wrap">
                {['Executive & Punchy', 'Founder Story', 'Viral Hook', 'Minimalist', 'Problem / Solution'].map((tone) => (
                  <button
                    key={tone}
                    type="button"
                    onClick={() => handleApplyReviseTone(tone)}
                    className={`px-3 py-1 rounded-xl text-xs font-medium transition-all cursor-pointer border ${
                      selectedReviseTone === tone
                        ? 'bg-blue-600 text-white border-blue-600 font-semibold shadow-2xs'
                        : 'bg-slate-100 dark:bg-[#182234] text-slate-700 dark:text-slate-300 border-slate-200 dark:border-[#223049] hover:bg-slate-200 dark:hover:bg-[#202d44]'
                    }`}
                  >
                    {tone}
                  </button>
                ))}
              </div>
            </div>

            {/* Mode 2: Live Copy Editor */}
            <div className="space-y-1.5">
              <div className="flex items-center justify-between text-xs">
                <span className="font-bold text-slate-900 dark:text-white">2. Edit Caption Text:</span>
                <span className="text-[11px] font-mono text-slate-400">
                  {editedCaptionText.length} / {getPlatformCharLimit(activePost.platform)} chars
                </span>
              </div>
              <textarea
                rows={5}
                value={editedCaptionText}
                onChange={(e) => {
                  setEditedCaptionText(e.target.value)
                  setIsEditingManually(true)
                }}
                className="w-full bg-slate-50 dark:bg-[#0b0f17] border border-slate-200 dark:border-[#223049] rounded-2xl p-3 text-xs text-slate-900 dark:text-white focus:outline-hidden focus:border-blue-500 leading-relaxed font-sans resize-none"
                placeholder="Tweak post copy..."
              />
            </div>

            {/* Action Buttons */}
            <div className="flex items-center justify-between gap-2.5 pt-2 border-t border-slate-100 dark:border-[#1a2336] flex-wrap">
              <button
                type="button"
                onClick={() => handleSaveRevise(true)}
                className="px-4 py-2 rounded-xl text-xs font-semibold bg-amber-50 hover:bg-amber-100 dark:bg-amber-950/40 text-amber-700 dark:text-amber-300 border border-amber-200 dark:border-amber-800 transition-colors cursor-pointer flex items-center gap-1.5"
              >
                <Archive className="w-3.5 h-3.5" />
                <span>Save as Draft & Next</span>
              </button>

              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => setShowReviseModal(false)}
                  className="px-3.5 py-2 rounded-xl text-xs font-medium text-slate-600 dark:text-slate-400 hover:bg-slate-100 dark:hover:bg-[#182234] transition-colors cursor-pointer"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  onClick={() => handleSaveRevise(false)}
                  className="px-5 py-2 rounded-xl bg-blue-600 hover:bg-blue-500 text-white text-xs font-bold shadow-md transition-all cursor-pointer flex items-center gap-1.5"
                >
                  <Check className="w-3.5 h-3.5" />
                  <span>Apply & Save</span>
                </button>
              </div>
            </div>

          </div>
        </div>
      )}

    </div>
  )
}
