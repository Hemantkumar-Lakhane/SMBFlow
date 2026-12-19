import React, { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import {
  Rocket, ArrowUpRight, Loader2, Calendar,
  ArrowLeft, ArrowRight, Copy, Check, RotateCcw, Download,
  Pencil, ExternalLink, X, Mail
} from 'lucide-react'
import ToolLogo from '../common/ToolLogo'

const CHANNEL_OPTIONS = [
  { id: 'LinkedIn', label: 'LinkedIn', tool: 'linkedin' },
  { id: 'X / Twitter', label: 'X / Twitter', tool: 'twitter' },
  { id: 'Instagram', label: 'Instagram', tool: 'instagram' },
  { id: 'YouTube', label: 'YouTube', tool: 'youtube' },
  { id: 'Newsletter', label: 'Newsletter', tool: 'gmail' },
]

const SCHEDULE_TARGET_OPTIONS = [
  ...CHANNEL_OPTIONS,
  { id: 'Google Calendar', label: 'Google Calendar', tool: 'calendar' },
]

function getPlatformCharLimit(plat = '') {
  const p = plat.toLowerCase()
  if (p.includes('twitter') || p === 'x') return 280
  if (p.includes('instagram')) return 2200
  if (p.includes('linkedin')) return 3000
  return 5000
}

function getLocalTimezone() {
  const detected = Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'
  return detected === 'Asia/Calcutta' ? 'Asia/Kolkata' : detected
}

function getLocalDateValue(date = new Date()) {
  const parts = new Intl.DateTimeFormat('en-CA', { year: 'numeric', month: '2-digit', day: '2-digit' }).formatToParts(date)
  const part = type => parts.find(item => item.type === type)?.value || ''
  return `${part('year')}-${part('month')}-${part('day')}`
}

function getAmPmParts(value = '09:00') {
  const [rawHour = '9', minute = '00'] = value.split(':')
  const hour24 = Number(rawHour) || 0
  return { hour: String(hour24 % 12 || 12).padStart(2, '0'), minute, period: hour24 >= 12 ? 'PM' : 'AM' }
}

function to24Hour(hour, minute, period) {
  const hour12 = Number(hour) % 12
  return `${String(hour12 + (period === 'PM' ? 12 : 0)).padStart(2, '0')}:${minute}`
}

function formatsForPlatform(platform = '') {
  const value = platform.toLowerCase()
  if (value.includes('youtube')) return ['long']
  if (value.includes('instagram')) return ['short', 'square']
  if (value.includes('linkedin') || value.includes('twitter') || value === 'x') return ['square']
  return []
}

function postVisualKey(post = {}) {
  return post.visual_id || post.visualId || post.visual?.visual_id || post.visual?.id || ''
}

function findPostVisual(post, visuals = []) {
  const key = postVisualKey(post)
  return visuals.find(visual => (visual.visual_id || visual.visualId || visual.id) === key)
    || visuals.find(visual => visual.generated_asset_url && post.generated_asset_url && visual.generated_asset_url === post.generated_asset_url)
    || null
}

function loadSessionCampaign(initialResult) {
  if (initialResult) return initialResult
  try {
    const id = sessionStorage.getItem('smbflow_active_campaign_id')
    return id ? JSON.parse(sessionStorage.getItem(`smbflow_session_campaign_${id}`) || 'null') : null
  } catch { return null }
}

function interleavePostsByPlatform(posts = []) {
  const groups = new Map()
  const family = platform => {
    const value = String(platform || '').toLowerCase()
    if (value.includes('linkedin')) return 'linkedin'
    if (value === 'x' || value.includes('twitter')) return 'x'
    if (value.includes('instagram')) return 'instagram'
    if (value.includes('youtube')) return 'youtube'
    if (value.includes('newsletter') || value.includes('email')) return 'newsletter'
    return value
  }
  posts.forEach(post => {
    const key = family(post.platform)
    if (!groups.has(key)) groups.set(key, [])
    groups.get(key).push(post)
  })
  const mixed = []
  while ([...groups.values()].some(group => group.length)) {
    for (const group of groups.values()) if (group.length) mixed.push(group.shift())
  }
  return mixed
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
  const [result, setResult] = useState(() => loadSessionCampaign(initialResult))

  // Interactive card deck state
  const [currentIndex, setCurrentIndex] = useState(0)
  const [copiedId, setCopiedId] = useState(null)
  const [editingIdx, setEditingIdx] = useState(null)
  const [editedCaption, setEditedCaption] = useState('')
  const [savingRevision, setSavingRevision] = useState(false)
  const [toast, setToast] = useState('')
  const [scheduleModalOpen, setScheduleModalOpen] = useState(false)
  const [scheduleTarget, setScheduleTarget] = useState('')
  const [scheduleDate, setScheduleDate] = useState('')
  const [scheduleTime, setScheduleTime] = useState('09:00')
  const [campaignLoading, setCampaignLoading] = useState(false)
  const [submittingSchedule, setSubmittingSchedule] = useState(false)
  const [youtubeScheduleProgress, setYoutubeScheduleProgress] = useState(null)
  const [touchStart, setTouchStart] = useState(null)
  const [promoVideoUrl, setPromoVideoUrl] = useState('')
  const [promoVideoLoading, setPromoVideoLoading] = useState(false)
  const [promoVideoError, setPromoVideoError] = useState('')
  const [promoVideoFormat, setPromoVideoFormat] = useState('short')
  const [youtubeConnection, setYoutubeConnection] = useState(null)
  const [connectionsLoading, setConnectionsLoading] = useState(false)
  const [emailPackageOpen, setEmailPackageOpen] = useState(false)
  const [emailRecipient, setEmailRecipient] = useState('lakhanehemant@gmail.com')
  const [emailSending, setEmailSending] = useState(false)
  const resultRef = React.useRef(loadSessionCampaign(initialResult))
  const autoVideoCampaigns = React.useRef(new Set())
  const autoVideoQueues = React.useRef(new Map())
  const autoVideoWorkers = React.useRef(new Set())
  const autoImageCampaigns = React.useRef(new Set())
  const autoEmailCampaigns = React.useRef(new Set())

  const toggleChannel = (ch) => {
    setChannels(prev => prev.includes(ch) ? (prev.length > 1 ? prev.filter(c => c !== ch) : prev) : [...prev, ch])
  }

  const showToast = (msg) => {
    setToast(msg)
    setTimeout(() => setToast(''), 3000)
  }

  function publishCampaignResult(next) {
    const visuals = next.visuals || []
    const posts = interleavePostsByPlatform(next.posts || []).map(post => {
      const visual = findPostVisual(post, visuals)
      const imageUrl = post.generated_asset_url || visual?.generated_asset_url || visual?.url
      return {
        ...post,
        ...(imageUrl ? { generated_asset_url: imageUrl, visual_status: 'ready' } : {}),
        ...(!imageUrl && visual?.status ? { visual_status: visual.status } : {}),
      }
    })
    next = { ...next, posts }
    resultRef.current = next
    setResult(next)
    onCompleted?.(next)
    const id = next?.instance_id || next?.runId
    if (!id) return
    try {
      sessionStorage.setItem('smbflow_active_campaign_id', id)
      sessionStorage.setItem(`smbflow_session_campaign_${id}`, JSON.stringify(next))
      const compactRun = {
        ...next,
        visuals: (next.visuals || []).map(visual => ({ ...visual, generated_asset_url: null, url: null })),
        posts: (next.posts || []).map(post => ({ ...post, generated_asset_url: null })),
      }
      const existing = JSON.parse(localStorage.getItem('smbflow_runs_history_product_launch_sprint') || '[]')
      const updated = [compactRun, ...existing.filter(item => (item.runId || item.instance_id) !== id)].slice(0, 15)
      localStorage.setItem('smbflow_runs_history_product_launch_sprint', JSON.stringify(updated))
      localStorage.setItem('smbflow_runs_history_product_launch', JSON.stringify(updated))
    } catch { /* Keep the active campaign usable if browser storage is full. */ }
  }

  function startAutomaticCampaignImages(campaign) {
    const id = campaign?.instance_id || campaign?.runId
    if (!id || autoImageCampaigns.current.has(id)) return
    autoImageCampaigns.current.add(id)
    const update = (visualId, changes) => {
      const current = resultRef.current || campaign
      if ((current.instance_id || current.runId) !== id) return
      const visuals = (current.visuals || []).map(item => (item.visual_id || item.visualId || item.id) === visualId ? { ...item, ...changes } : item)
      const visual = visuals.find(item => (item.visual_id || item.visualId || item.id) === visualId)
      const posts = (current.posts || []).map(post => postVisualKey(post) === visualId
        ? { ...post, generated_asset_url: visual?.generated_asset_url || post.generated_asset_url, visual_status: visual?.status || 'pending_generation' }
        : post)
      publishCampaignResult({ ...current, visuals, posts })
    }
    void (async () => {
      const pending = (resultRef.current?.visuals || campaign.visuals || []).filter(item => !(item.generated_asset_url || item.url))
      for (const visual of pending) {
        const visualId = visual.visual_id || visual.id
        update(visualId, { status: 'generating', progress_percent: 0, error: null })
        try {
          const response = await api.post(`/workflows/product-launch/campaign/${id}/visuals/${encodeURIComponent(visualId)}/generate`, {}, { timeout: 120000 })
          const generated = response?.visual
          if (!generated?.generated_asset_url) throw new Error(generated?.error || 'Image provider returned no image.')
          update(visualId, { ...generated, status: 'ready', progress_percent: 100, generated_asset_url: generated.generated_asset_url })
          startAutomaticPromoVideos(resultRef.current || campaign)
        } catch (imageError) {
          update(visualId, { status: 'failed', progress_percent: 0, error: imageError.message || 'Image generation failed.' })
        }
      }
      startAutomaticPromoVideos(resultRef.current || campaign)
      void maybeEmailCompletedCampaign(resultRef.current || campaign)
    })()
  }

  function startAutomaticPromoVideos(campaign) {
    const id = campaign?.instance_id || campaign?.runId
    if (!id) return
    const videosToCreate = (campaign.posts || []).flatMap(post => formatsForPlatform(post.platform).map(format => ({ post, format }))).filter(({ post, format }) => {
      const taskKey = `${id}:${post.id}:${format}`
      const saved = post.generated_videos?.[format]
      const legacyReady = post.generated_video_id && post.video_status === 'ready' && (post.generated_video_format === format || (!post.generated_video_format && format === 'short'))
      const hasImage = post.generated_asset_url || findPostVisual(post, campaign.visuals || [])?.generated_asset_url || findPostVisual(post, campaign.visuals || [])?.url
      return hasImage && saved?.status !== 'ready' && !legacyReady && !autoVideoCampaigns.current.has(taskKey)
    })
    const queue = autoVideoQueues.current.get(id) || []
    if (videosToCreate.length) {
      videosToCreate.forEach(task => {
        const taskKey = `${id}:${task.post.id}:${task.format}`
        autoVideoCampaigns.current.add(taskKey)
        queue.push(task)
      })
      autoVideoQueues.current.set(id, queue)
      const queued = { ...(resultRef.current || campaign), posts: (resultRef.current || campaign).posts.map(post => {
        const formats = videosToCreate.filter(item => item.post.id === post.id).map(item => item.format)
        return formats.length ? { ...post, generated_videos: { ...(post.generated_videos || {}), ...Object.fromEntries(formats.map(format => [format, { ...(post.generated_videos?.[format] || {}), status: 'queued', format }])) } } : post
      }) }
      publishCampaignResult(queued)
    }
    if (!queue.length || autoVideoWorkers.current.has(id)) return
    autoVideoWorkers.current.add(id)
    const worker = async () => {
      while (queue.length) {
        const { post, format, retryCount = 0 } = queue.shift()
        const update = changes => {
          const current = resultRef.current || campaign
          if ((current.instance_id || current.runId) !== id) return
          publishCampaignResult({ ...current, posts: (current.posts || []).map(item => item.id === post.id ? { ...item, ...changes(item) } : item) })
        }
        update(item => ({ generated_videos: { ...(item.generated_videos || {}), [format]: { status: 'generating', format, progress_percent: 0 } } }))
        try {
          let response = null
          let renderError = null
          let finished = false
          const renderRequest = api.post(`/workflows/product-launch/campaign/${id}/posts/${encodeURIComponent(post.id)}/generate-video`, { video_format: format }, { timeout: 600000 })
            .then(value => { response = value })
            .catch(error => { renderError = error })
            .finally(() => { finished = true })
          while (!finished) {
            await new Promise(resolve => setTimeout(resolve, 600))
            try {
              const progress = await api.get(`/workflows/product-launch/campaign/${id}/posts/${encodeURIComponent(post.id)}/video-status?video_format=${format}`)
              update(item => ({ generated_videos: { ...(item.generated_videos || {}), [format]: { status: progress.status, format, progress_percent: progress.progress_percent || 0 } } }))
            } catch { /* The render request still reports its final result. */ }
          }
          await renderRequest
          if (renderError) throw renderError
          update(item => ({ generated_video_id: response.video_id, generated_video_format: format, video_status: 'ready', video_error: null, generated_videos: { ...(item.generated_videos || {}), [format]: { video_id: response.video_id, status: 'ready', format, duration_seconds: response.duration_seconds, width: response.width, height: response.height } } }))
        } catch (videoError) {
          const message = videoError?.response?.data?.detail || videoError.message || 'Promo video could not be rendered.'
          const networkFailure = !videoError?.response || /network|cannot reach api|timeout|failed to fetch/i.test(message)
          if (networkFailure && retryCount < 3) {
            const waitMs = 1500 * (retryCount + 1)
            update(item => ({ generated_videos: { ...(item.generated_videos || {}), [format]: { status: 'queued', format, progress_percent: 0, error: `Backend reconnecting… retry ${retryCount + 1}/3` } } }))
            await new Promise(resolve => setTimeout(resolve, waitMs))
            queue.push({ post, format, retryCount: retryCount + 1 })
          } else {
            autoVideoCampaigns.current.delete(`${id}:${post.id}:${format}`)
            update(item => ({ video_error: message, generated_videos: { ...(item.generated_videos || {}), [format]: { status: 'failed', format, error: message } } }))
          }
        }
      }
      await maybeEmailCompletedCampaign(resultRef.current || campaign)
    }
    // Serialize renders so commits to this campaign's shared JSON context cannot race.
    void worker().finally(() => {
      autoVideoWorkers.current.delete(id)
      autoVideoQueues.current.delete(id)
    })
  }

  async function maybeEmailCompletedCampaign(campaign) {
    const id = campaign?.instance_id || campaign?.runId
    if (!id || autoEmailCampaigns.current.has(id)) return
    const posts = campaign?.posts || []
    const visuals = campaign?.visuals || []
    if (!posts.length || visuals.some(visual => !(visual.generated_asset_url || visual.url))) return
    const complete = posts.every(post => formatsForPlatform(post.platform).every(format => post.generated_videos?.[format]?.status === 'ready'))
    if (!complete) return
    autoEmailCampaigns.current.add(id)
    try {
      const response = await api.post(`/workflows/product-launch/campaign/${id}/email-package`, { recipient_email: emailRecipient.trim() }, { timeout: 120000 })
      showToast(response?.message || `Completed campaign package sent to ${emailRecipient.trim()}.`)
    } catch (emailError) {
      autoEmailCampaigns.current.delete(id)
      showToast(emailError?.response?.data?.detail || 'Campaign finished, but the automatic email could not be sent. Check Gmail connection.')
    }
  }

  const campaignId = result?.instance_id || result?.runId
  React.useEffect(() => {
    if (!scheduleModalOpen) return undefined
    let active = true
    setConnectionsLoading(true)
    api.get('/connections')
      .then(items => { if (active) setYoutubeConnection((items || []).find(item => item.tool_name?.toLowerCase() === 'youtube') || null) })
      .catch(() => { if (active) setYoutubeConnection(null) })
      .finally(() => { if (active) setConnectionsLoading(false) })
    return () => { active = false }
  }, [api, scheduleModalOpen])
  React.useEffect(() => {
    const restoredSession = loadSessionCampaign(initialResult)
    setResult(restoredSession || null)
    resultRef.current = restoredSession || null
    if (!campaignId) return undefined
    let active = true
    setCampaignLoading(true)
    api.get(`/workflows/product-launch/campaign/${campaignId}`)
      .then(campaign => {
        if (!active) return
        const brief = campaign.brief || {}
        const restored = {
          ...(initialResult || {}),
          ...campaign,
          runId: campaign.runId || campaign.instance_id || campaignId,
          instance_id: campaign.instance_id || campaignId,
          product_name: initialResult?.product_name || brief.productName || initialResult?.outputs?.name || 'Product Launch',
          outputs: {
            ...(initialResult?.outputs || {}),
            name: brief.productName || initialResult?.outputs?.name,
            desc: brief.shortDescription || initialResult?.outputs?.desc,
            date: brief.launchDate || initialResult?.outputs?.date,
            channels: Array.isArray(brief.platforms) ? brief.platforms.join(', ') : (brief.platforms || initialResult?.outputs?.channels),
          },
          posts: (campaign.posts || []).map(post => ({
            ...post,
            status: post.external_schedule_status === 'scheduled'
              ? `Scheduled on ${post.external_platform || post.platform}`
              : ['scheduled', 'scheduled in isolate'].includes(String(post.status || '').toLowerCase())
                ? 'Draft'
                : post.status,
          })),
        }
        publishCampaignResult(restored)
        if ((restored.visuals || []).some(visual => !(visual.generated_asset_url || visual.url))) {
          startAutomaticCampaignImages(restored)
        }
        startAutomaticPromoVideos(restored)
      })
      .catch(() => {
        // Keep the saved chat card usable when the campaign has expired or the API is offline.
      })
      .finally(() => { if (active) setCampaignLoading(false) })
    return () => { active = false }
  }, [api, campaignId])

  const activePostForVideo = result?.posts?.[currentIndex]
  React.useEffect(() => {
    const preferred = formatsForPlatform(activePostForVideo?.platform)[0]
    if (preferred) setPromoVideoFormat(preferred)
  }, [activePostForVideo?.id])
  const activeVideoRecord = activePostForVideo?.generated_videos?.[promoVideoFormat]
  const activeVideoId = activeVideoRecord?.video_id || (activePostForVideo?.generated_video_id && (activePostForVideo?.generated_video_format === promoVideoFormat || (!activePostForVideo?.generated_video_format && promoVideoFormat === 'short')) ? activePostForVideo.generated_video_id : null)
  React.useEffect(() => {
    let active = true
    let objectUrl = ''
    setPromoVideoUrl('')
    setPromoVideoError('')
    const post = activePostForVideo
    const id = result?.instance_id || result?.runId
    if (!id || !post?.id || !activeVideoId || activeVideoRecord?.status === 'generating') return undefined
    api.getBlob(`/workflows/product-launch/campaign/${id}/posts/${encodeURIComponent(post.id)}/video?video_format=${promoVideoFormat}`)
      .then(blob => {
        if (!active) return
        objectUrl = URL.createObjectURL(blob)
        setPromoVideoUrl(objectUrl)
      })
      .catch(err => { if (active) setPromoVideoError(err.message || 'Could not load the saved promo video.') })
    return () => {
      active = false
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    }
  }, [api, result?.instance_id, result?.runId, activePostForVideo?.id, activeVideoId, activeVideoRecord?.status, promoVideoFormat])

  async function generatePromoVideo(post, idx) {
    const id = result?.instance_id || result?.runId
    if (!id || !post?.id) return
    setPromoVideoLoading(true)
    setPromoVideoError('')
    try {
      const response = await api.post(`/workflows/product-launch/campaign/${id}/posts/${encodeURIComponent(post.id)}/generate-video`, { video_format: promoVideoFormat }, { timeout: 600000 })
      const updatedPosts = (result.posts || []).map((item, index) => index === idx ? {
        ...item,
        generated_video_id: response.video_id,
        generated_video_format: promoVideoFormat,
        video_status: 'ready',
        generated_videos: { ...(item.generated_videos || {}), [promoVideoFormat]: { video_id: response.video_id, status: 'ready', format: promoVideoFormat, duration_seconds: response.duration_seconds } },
      } : item)
      const updatedResult = { ...(resultRef.current || result), posts: updatedPosts }
      publishCampaignResult(updatedResult)
      showToast('Promo video is ready.')
    } catch (err) {
      setPromoVideoError(err.message || 'Could not render the promo video.')
    } finally {
      setPromoVideoLoading(false)
    }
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
          notificationEmail: emailRecipient.trim(),
        },
      }, { timeout: 90000 })
      if (!res?.instance_id) {
        throw new Error(res?.detail || 'Failed to create launch campaign.')
      }

      let visuals = Array.isArray(res.visuals) ? [...res.visuals] : []
      let posts = Array.isArray(res.posts) ? [...res.posts] : []

      // Show the generated copy immediately while image requests continue in the background.
      visuals = visuals.map(visual => ({ ...visual, status: visual.generated_asset_url ? 'ready' : 'pending_generation', progress_percent: visual.generated_asset_url ? 100 : 0 }))
      posts = posts.map(post => {
        const visual = findPostVisual(post, visuals)
        const assetUrl = post.generated_asset_url || visual?.generated_asset_url || visual?.url
        return { ...post, ...(assetUrl ? { generated_asset_url: assetUrl } : {}), visual_status: assetUrl ? 'ready' : visual?.status || 'pending_generation' }
      })
      const progressiveRun = {
        runId: res.instance_id,
        instance_id: res.instance_id,
        timestamp: new Date().toISOString(),
        product_name: productName.trim(),
        outputs: { name: productName.trim(), desc: description.trim(), date: launchDate, channels: channels.join(', ') },
        posts,
        visuals,
      }
      publishCampaignResult(progressiveRun)
      setCurrentIndex(0)
      showToast('Campaign generated. We’ll notify you by email while media finishes rendering.')

      startAutomaticCampaignImages(progressiveRun)
    } catch (err) {
      setError(err?.response?.data?.detail || err?.message || 'Unable to generate campaign.')
    } finally {
      setSubmitting(false)
      setStatusLabel('')
    }
  }

  function openScheduleOptions(post) {
    setScheduleTarget(post?.platform || 'LinkedIn')
    setScheduleDate(result?.outputs?.date || launchDate)
    setScheduleTime('09:00')
    const defaultFormat = formatsForPlatform(post?.platform)[0]
    if (defaultFormat) setPromoVideoFormat(defaultFormat)
    setError('')
    setYoutubeScheduleProgress(null)
    setScheduleModalOpen(true)
  }

  const scheduleClock = getAmPmParts(scheduleTime)
  const scheduleTimezone = getLocalTimezone()

  async function preparePlatformPost(post) {
    const captionText = [post?.caption || '', ...(Array.isArray(post?.hashtags) ? post.hashtags : [])].filter(Boolean).join('\n\n')
    navigator.clipboard?.writeText(captionText).catch(() => {})
    const visual = result?.visuals?.find(item => (item.visual_id || item.id) === post?.visual_id)
    const imageUrl = post?.generated_asset_url || visual?.generated_asset_url || visual?.url
    if (scheduleTarget === 'Google Calendar') {
      setSubmittingSchedule(true)
      setError('')
      const calendarTab = window.open('about:blank', '_blank')
      try {
        const response = await api.post(`/workflows/product-launch/campaign/${result.instance_id || result.runId}/schedule-to-calendar`, {
          post_ids: [post.id],
          custom_date: scheduleDate,
          custom_time: scheduleTime,
          timezone: scheduleTimezone,
        })
        const event = response?.events?.[0]
        if (response?.calendar_auth_required && event?.web_calendar_url && calendarTab) calendarTab.location.href = event.web_calendar_url
        else if (calendarTab) calendarTab.close()
        setScheduleModalOpen(false)
        showToast(response?.calendar_auth_required ? 'Calendar event prepared. Finish saving it in Google Calendar.' : 'Post added to Google Calendar.')
      } catch (calendarError) {
        if (calendarTab) calendarTab.close()
        setError(calendarError.message || 'Could not schedule this post in Google Calendar.')
      } finally {
        setSubmittingSchedule(false)
      }
      return
    }
    const destinations = {
      linkedin: 'https://www.linkedin.com/feed/',
      instagram: 'https://www.instagram.com/',
      youtube: 'https://studio.youtube.com/',
      x: 'https://x.com/compose/post',
      twitter: 'https://x.com/compose/post',
      newsletter: 'https://mail.google.com/',
    }
    const key = scheduleTarget.toLowerCase()
    window.open(destinations[key] || destinations[key.split(/[ /]/)[0]] || 'https://www.linkedin.com/feed/', '_blank', 'noopener,noreferrer')
    if (imageUrl) {
      const link = document.createElement('a')
      link.href = imageUrl
      link.download = `campaign_${(post.platform || 'post').toLowerCase().replace(/[^a-z0-9]+/g, '_')}_asset.png`
      document.body.appendChild(link)
      link.click()
      link.remove()
    }
    const videoRecord = post?.generated_videos?.[promoVideoFormat]
    if (videoRecord?.status === 'ready') {
      try {
        const blob = await api.getBlob(`/workflows/product-launch/campaign/${result.instance_id || result.runId}/posts/${encodeURIComponent(post.id)}/video?video_format=${promoVideoFormat}`)
        const videoUrl = URL.createObjectURL(blob)
        const videoLink = document.createElement('a')
        videoLink.href = videoUrl
        videoLink.download = `campaign_${promoVideoFormat}.mp4`
        document.body.appendChild(videoLink)
        videoLink.click()
        videoLink.remove()
        setTimeout(() => URL.revokeObjectURL(videoUrl), 60000)
      } catch (_) {}
    }
    setScheduleModalOpen(false)
    showToast(`Caption copied and campaign media downloaded. Finish scheduling in ${scheduleTarget} for ${scheduleDate} at ${scheduleTime}.`)
  }

  async function scheduleYouTubePost(post, idx) {
    const instanceId = result?.instance_id || result?.runId
    if (!instanceId || !post?.id) {
      setError('Campaign post is missing its saved ID. Reopen the campaign and try again.')
      return
    }
    setSubmittingSchedule(true)
    setError('')
    setYoutubeScheduleProgress({ status: 'preparing', progress_percent: 0, message: 'Preparing YouTube video' })
    try {
      const base = `/workflows/product-launch/campaign/${instanceId}/posts/${encodeURIComponent(post.id)}`
      let currentPost = post
      let videoRecord = currentPost.generated_videos?.[promoVideoFormat]
      if (!videoRecord?.video_id && currentPost.generated_video_format === promoVideoFormat) videoRecord = { video_id: currentPost.generated_video_id, status: currentPost.video_status }
      if (videoRecord?.status === 'queued' || videoRecord?.status === 'generating' || (promoVideoFormat === 'short' && ['queued', 'generating'].includes(post.video_status))) {
        setYoutubeScheduleProgress({ status: 'rendering', progress_percent: videoRecord?.progress_percent || 0, message: 'Waiting for campaign video render' })
        while (videoRecord?.status === 'queued' || videoRecord?.status === 'generating') {
          await new Promise(resolve => setTimeout(resolve, 700))
          const renderProgress = await api.get(`${base}/video-status?video_format=${promoVideoFormat}`)
          setYoutubeScheduleProgress({ ...renderProgress, message: renderProgress.status === 'ready' ? 'Campaign video ready' : `Rendering campaign video · ${renderProgress.progress_percent || 0}%` })
          videoRecord = { ...videoRecord, ...renderProgress }
        }
        if (videoRecord.status === 'failed') throw new Error(videoRecord.error || 'Campaign video rendering failed.')
        if (videoRecord.video_id) currentPost = { ...currentPost, generated_videos: { ...(currentPost.generated_videos || {}), [promoVideoFormat]: videoRecord } }
      }
      if (!videoRecord?.video_id || videoRecord.status !== 'ready') {
        setYoutubeScheduleProgress({ status: 'rendering', progress_percent: 0, message: `Rendering ${promoVideoFormat} YouTube video` })
        let rendered = null
        let renderError = null
        let renderFinished = false
        const renderRequest = api.post(`${base}/generate-video`, { video_format: promoVideoFormat }, { timeout: 600000 }).then(value => { rendered = value }).catch(err => { renderError = err }).finally(() => { renderFinished = true })
        while (!renderFinished) {
          await new Promise(resolve => setTimeout(resolve, 700))
          try {
            const progress = await api.get(`${base}/video-status?video_format=${promoVideoFormat}`)
            setYoutubeScheduleProgress({ ...progress, message: `Rendering ${promoVideoFormat} video · ${progress.progress_percent || 0}%` })
          } catch { /* The render request still provides its final response. */ }
        }
        await renderRequest
        if (renderError) throw renderError
        videoRecord = { video_id: rendered.video_id, status: 'ready', format: promoVideoFormat, duration_seconds: rendered.duration_seconds }
        currentPost = { ...currentPost, generated_video_id: rendered.video_id, generated_video_format: promoVideoFormat, video_status: 'ready', generated_videos: { ...(currentPost.generated_videos || {}), [promoVideoFormat]: videoRecord } }
      }
      let scheduled = null
      let scheduleError = null
      let scheduleFinished = false
      const scheduleRequest = api.post(`${base}/schedule-youtube`, {
        scheduled_date: scheduleDate,
        scheduled_time: scheduleTime,
        timezone: scheduleTimezone,
        video_format: promoVideoFormat,
      }, { timeout: 600000 }).then(value => { scheduled = value }).catch(err => { scheduleError = err }).finally(() => { scheduleFinished = true })
      setYoutubeScheduleProgress({ status: 'preparing', progress_percent: 0, message: 'Connecting to YouTube for upload' })
      while (!scheduleFinished) {
        await new Promise(resolve => setTimeout(resolve, 700))
        try {
          const progress = await api.get(`${base}/youtube-schedule-status`)
          setYoutubeScheduleProgress(progress)
        } catch { /* The upload request still returns its final result or error. */ }
      }
      await scheduleRequest
      if (scheduleError) throw scheduleError
      const currentResult = resultRef.current || result
      const updatedPosts = (currentResult.posts || []).map((item, index) => index === idx ? {
        ...currentPost,
        status: 'Scheduled on YouTube',
        external_schedule_status: 'scheduled',
        external_platform: 'YouTube',
        youtube_video_id: scheduled.youtube_video_id,
        youtube_url: scheduled.youtube_url,
        scheduledTime: `${scheduleDate} ${scheduleTime}`,
      } : item)
      const updatedResult = { ...currentResult, posts: updatedPosts }
      publishCampaignResult(updatedResult)
      setScheduleModalOpen(false)
      showToast('Video uploaded and scheduled in YouTube Studio.')
      if (currentIndex < updatedPosts.length - 1) setCurrentIndex(i => i + 1)
    } catch (scheduleError) {
      setYoutubeScheduleProgress(current => ({ ...(current || {}), status: 'failed', message: 'YouTube scheduling failed' }))
      setError(scheduleError?.message || 'YouTube could not upload or schedule this video.')
    } finally {
      setSubmittingSchedule(false)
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

  async function emailCampaignPackage() {
    const instanceId = result?.instance_id || result?.runId
    if (!instanceId || !emailRecipient.trim()) return
    setEmailSending(true)
    setError('')
    try {
      const response = await api.post(`/workflows/product-launch/campaign/${instanceId}/email-package`, {
        recipient_email: emailRecipient.trim(),
      }, { timeout: 120000 })
      setEmailPackageOpen(false)
      showToast(response?.message || `Campaign package sent to ${emailRecipient.trim()}.`)
    } catch (err) {
      setError(err?.response?.data?.detail || err?.message || 'Could not email the campaign package.')
    } finally {
      setEmailSending(false)
    }
  }

  if (result) {
    const posts = result.posts || []
    const activePost = posts[currentIndex] || posts[0]
    const activeFormats = formatsForPlatform(activePost?.platform)
    const activeVisual = findPostVisual(activePost, result.visuals || [])
    const activeUrl = activePost?.generated_asset_url || activeVisual?.generated_asset_url || activeVisual?.url
    const campaignVisuals = result.visuals || []
    const imageReadyCount = campaignVisuals.filter(visual => visual.status === 'ready' || visual.generated_asset_url || visual.url).length
    const imageProgress = campaignVisuals.length ? Math.round((imageReadyCount / campaignVisuals.length) * 100) : 100
    const charLimit = getPlatformCharLimit(activePost?.platform)
    const hashtags = Array.isArray(activePost?.hashtags) ? activePost.hashtags : []
    const postStatusLabel = activePost?.external_schedule_status === 'scheduled'
      ? `Scheduled on ${activePost.external_platform || activePost.platform}`
      : ['scheduled', 'scheduled in isolate'].includes(String(activePost?.status || '').toLowerCase())
        ? 'Draft'
        : (activePost?.status || 'Draft')
    const hasYouTubeConnection = youtubeConnection?.status === 'connected'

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
        <div className="px-4 pt-2 text-center text-[10px] text-slate-400">Swipe left or right to browse posts</div>

        {toast && (
          <div className="px-4 py-1.5 bg-blue-600 text-white text-[11px] font-semibold text-center">
            {toast}
          </div>
        )}

        {/* Compact campaign queue: every post stays reachable while media renders. */}
        {posts.length > 0 && (
          <div className="px-4 py-3 border-b border-slate-200 dark:border-[#233048] bg-slate-50/70 dark:bg-[#0b0f17]">
            <div className="flex items-center justify-between gap-3 mb-2">
              <span className="text-[10px] font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400">Campaign queue</span>
              <span className="text-[10px] font-mono text-slate-500 dark:text-slate-400">{posts.length} posts · {imageReadyCount}/{campaignVisuals.length} images ready</span>
            </div>
            <div className="flex gap-2 overflow-x-auto pb-1">
              {posts.map((post, index) => {
                const visual = findPostVisual(post, campaignVisuals)
                const videoRecord = formatsForPlatform(post.platform).map(format => post.generated_videos?.[format]).find(record => record?.status === 'generating' || record?.status === 'queued') || formatsForPlatform(post.platform).map(format => post.generated_videos?.[format]).find(record => record?.status === 'ready')
                const imageReady = Boolean(post.generated_asset_url || visual?.generated_asset_url || visual?.url || visual?.status === 'ready')
                const mediaLabel = imageReady ? (videoRecord?.status === 'ready' ? `${videoRecord.format} video ready` : videoRecord?.status === 'generating' ? `${videoRecord.progress_percent || 0}% video` : 'Image ready') : visual?.status === 'failed' ? 'Image needs retry' : visual?.status === 'generating' ? 'Generating image' : 'Waiting for image'
                return (
                  <button key={post.id || index} type="button" onClick={() => setCurrentIndex(index)} className={`min-w-[155px] max-w-[220px] rounded-xl border px-3 py-2 text-left transition-colors ${index === currentIndex ? 'border-blue-500 bg-blue-50 dark:bg-blue-950/40' : 'border-slate-200 dark:border-[#233048] bg-white dark:bg-[#121826]'}`}>
                    <div className="flex items-center gap-1.5 text-[10px] font-bold text-slate-800 dark:text-slate-200 truncate"><ToolLogo name={post.platform} className="w-3.5 h-3.5 shrink-0" /><span className="truncate">{post.platform} · {post.content_role || post.assignedRole || 'Post'}</span></div>
                    <span className="mt-1 block text-[10px] text-slate-500 dark:text-slate-400">{mediaLabel}</span>
                  </button>
                )
              })}
            </div>
            {campaignVisuals.length > 0 && imageReadyCount < campaignVisuals.length && (
              <div className="mt-2 flex items-center gap-2">
                <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-slate-200 dark:bg-slate-700"><div className="h-full rounded-full bg-blue-600 transition-all" style={{ width: `${imageProgress}%` }} /></div>
                <span className="text-[10px] font-mono text-slate-500">{imageProgress}%</span>
              </div>
            )}
          </div>
        )}

        {/* Active Deliverable Card (Matches Product Launch Card Deck) */}
        {activePost && (
          <div
            className="p-4"
            onTouchStart={event => setTouchStart({ x: event.touches[0].clientX, y: event.touches[0].clientY })}
            onTouchEnd={event => {
              if (!touchStart) return
              const dx = event.changedTouches[0].clientX - touchStart.x
              const dy = event.changedTouches[0].clientY - touchStart.y
              if (Math.abs(dx) > 75 && Math.abs(dx) > Math.abs(dy)) {
                if (dx < 0) setCurrentIndex(index => Math.min(posts.length - 1, index + 1))
                else setCurrentIndex(index => Math.max(0, index - 1))
              }
              setTouchStart(null)
            }}
          >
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
                        postStatusLabel.toLowerCase().startsWith('scheduled')
                          ? 'bg-emerald-50 dark:bg-emerald-950/60 text-emerald-700 dark:text-emerald-300 border border-emerald-200 dark:border-emerald-800'
                          : 'bg-amber-50 dark:bg-amber-950/60 text-amber-700 dark:text-amber-300 border border-amber-200 dark:border-amber-800'
                      }`}>
                        {postStatusLabel}
                      </span>
                    </div>
                    <p className="text-[11px] text-slate-400 font-mono">
                      {activePost.scheduledTime || `${result.outputs?.date || launchDate} • 9:00 AM`}
                    </p>
                    {activePost.youtube_url && <a href={activePost.youtube_url} target="_blank" rel="noreferrer" className="text-[11px] text-blue-600 underline">Open scheduled YouTube video</a>}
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

              {/* Campaign image and promo video */}
              {activePost && (
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                  <div className="relative aspect-video rounded-xl overflow-hidden bg-slate-900 border border-slate-200 dark:border-[#233048]">
                  {activeUrl ? <img
                    src={activeUrl}
                    alt={activePost.platform}
                    className="w-full h-full object-cover"
                  /> : <div className="w-full h-full flex flex-col items-center justify-center gap-2 px-5 text-center text-slate-300">
                    <Loader2 className={`w-5 h-5 ${['pending_generation', 'generating'].includes(activePost.visual_status) ? 'animate-spin' : ''}`} />
                    <span className="text-xs font-semibold">{activePost.visual_status === 'failed' ? 'Image generation failed' : activePost.visual_status === 'generating' ? 'Creating this campaign image…' : 'Waiting for this image'}</span>
                    {activePost.visual_status === 'generating' && <span className="text-[10px] text-slate-400">Other campaign assets continue in the background.</span>}
                  </div>}
                  {activeUrl && <a
                    href={activeUrl}
                    download={`launch_${(activePost.platform || 'visual').toLowerCase()}.png`}
                    target="_blank"
                    rel="noreferrer"
                    className="absolute bottom-2 right-2 px-2.5 py-1 rounded-lg bg-slate-900/80 hover:bg-slate-900 text-white text-[11px] font-semibold inline-flex items-center gap-1"
                  >
                    <Download className="w-3 h-3" />
                    <span>Download</span>
                  </a>}
                  </div>
                  <div className="rounded-xl border border-slate-200 dark:border-[#233048] bg-slate-50 dark:bg-[#0b0f17] p-2 space-y-2">
                    {activeFormats.length > 1 && <div className="flex gap-1 rounded-lg bg-white dark:bg-[#121826] p-1">{activeFormats.map(format => <button key={format} type="button" onClick={() => setPromoVideoFormat(format)} className={`flex-1 rounded-md px-2 py-1 text-[10px] font-semibold ${promoVideoFormat === format ? 'bg-blue-600 text-white' : 'text-slate-500'}`}>{format === 'short' ? 'Story / Reel · 9:16' : format === 'square' ? 'Feed · 1:1' : 'Landscape · 16:9'}</button>)}</div>}
                    {promoVideoUrl ? <video className="w-full max-h-48 rounded-lg bg-black" src={promoVideoUrl} controls playsInline /> : (
                      <div className="aspect-video rounded-lg bg-slate-900/5 dark:bg-white/5 flex flex-col items-center justify-center gap-2 px-4 text-center text-[11px] text-slate-500">
                        {['queued', 'generating'].includes(activeVideoRecord?.status || activePost.video_status) ? <Loader2 className="w-4 h-4 animate-spin" /> : <Calendar className="w-4 h-4" />}
                        <span>{activeVideoRecord?.status === 'generating' ? `Rendering ${promoVideoFormat} video ${activeVideoRecord.progress_percent || 0}%` : activeVideoRecord?.status === 'queued' ? `${promoVideoFormat} video queued` : activeVideoRecord?.status === 'failed' ? 'Video generation failed' : activeUrl ? `${promoVideoFormat} video is created automatically` : 'Video rendering starts when its image is ready'}</span>
                        {['queued', 'generating'].includes(activeVideoRecord?.status) && <div className="w-4/5 h-1.5 overflow-hidden rounded-full bg-slate-200 dark:bg-slate-700"><div className="h-full rounded-full bg-blue-600 transition-all" style={{ width: `${activeVideoRecord?.progress_percent || 0}%` }} /></div>}
                      </div>
                    )}
                    {promoVideoUrl && <a href={promoVideoUrl} download={`campaign_${(activePost.platform || 'post').toLowerCase()}_${promoVideoFormat}.mp4`} className="block text-center text-[11px] font-semibold text-blue-600 underline">Download {promoVideoFormat === 'short' ? 'Vertical' : promoVideoFormat === 'square' ? 'Square' : 'Landscape'} MP4</a>}
                    {promoVideoError && <p className="text-[10px] text-rose-600">{promoVideoError}</p>}
                    {activePost.video_error && <p className="text-[10px] text-rose-600">{activePost.video_error}</p>}
                    <p className="text-center text-[9px] text-slate-500">{promoVideoFormat === 'short' ? 'Vertical 9:16 · 20 seconds' : promoVideoFormat === 'square' ? 'Square 1:1 · 20 seconds' : 'Landscape 16:9 · 60 seconds'} · generated automatically after the campaign image is ready.</p>
                  </div>
                </div>
              )}
              {!activeUrl && (
                <div className="rounded-xl border border-amber-200 dark:border-amber-900 bg-amber-50 dark:bg-amber-950/30 px-3 py-2 text-[11px] text-amber-800 dark:text-amber-200">
                  {result.visuals?.find(v => (v.visual_id || v.id) === activePost?.visual_id)?.status === 'failed'
                    ? `Image generation failed: ${result.visuals.find(v => (v.visual_id || v.id) === activePost?.visual_id)?.error || 'provider unavailable'}. Retry by starting a new campaign.`
                    : 'This post’s image is still waiting for generation.'}
                </div>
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
                  <span>Revise Copy</span>
                </button>

                <button
                  type="button"
                  onClick={() => openScheduleOptions(activePost)}
                  className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl bg-blue-600 hover:bg-blue-500 disabled:opacity-50 text-white text-xs font-semibold cursor-pointer"
                >
                  <Calendar className="w-3.5 h-3.5" />
                  <span>Schedule Post</span>
                </button>
              </div>
              <div className="flex items-center justify-center gap-3 pt-1" aria-label="Post actions">
                <button type="button" title="Revise copy" onClick={() => { setEditingIdx(currentIndex); setEditedCaption(activePost.caption || '') }} className="w-10 h-10 rounded-full border border-rose-200 bg-rose-50 text-rose-600"><Pencil className="w-4 h-4 mx-auto" /></button>
                <button type="button" title="Copy caption" onClick={() => { navigator.clipboard?.writeText([activePost.caption || '', hashtags.join(' ')].filter(Boolean).join('\n\n')); showToast('Caption copied.') }} className="w-10 h-10 rounded-full border border-slate-200 dark:border-[#233048] text-slate-500"><Copy className="w-4 h-4 mx-auto" /></button>
                <button type="button" title="Choose platform and schedule" onClick={() => openScheduleOptions(activePost)} className="w-10 h-10 rounded-full border border-emerald-200 bg-emerald-50 text-emerald-600"><Calendar className="w-4 h-4 mx-auto" /></button>
                <button type="button" title={`Open ${activePost.platform}`} onClick={() => { const key = (activePost.platform || '').toLowerCase(); const url = key.includes('youtube') ? 'https://studio.youtube.com/' : key.includes('instagram') ? 'https://www.instagram.com/' : key.includes('x') || key.includes('twitter') ? 'https://x.com/compose/post' : 'https://www.linkedin.com/feed/'; window.open(url, '_blank', 'noopener,noreferrer') }} className="w-10 h-10 rounded-full border border-slate-200 dark:border-[#233048] text-slate-500"><ExternalLink className="w-4 h-4 mx-auto" /></button>
              </div>
              {campaignLoading && <p className="text-center text-[10px] text-slate-400">Restoring saved campaign images…</p>}
              {error && <p role="alert" className="text-[11px] text-rose-600 dark:text-rose-400">{error}</p>}
            </div>
          </div>
        )}

        {/* Footer Workspace Link */}
        <div className="px-4 py-2.5 bg-white dark:bg-[#121826] border-t border-slate-200 dark:border-[#233048] flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <button type="button" onClick={() => setEmailPackageOpen(true)} className="inline-flex items-center gap-1.5 px-3.5 py-1.5 bg-emerald-600 hover:bg-emerald-500 text-white rounded-lg text-xs font-semibold transition-all cursor-pointer">
              <Mail className="w-3.5 h-3.5" />
              <span>Email Campaign Package</span>
            </button>
            <button type="button" onClick={() => navigate(`/workflows/product_launch_sprint?run_id=${result.instance_id || result.runId}`)} className="inline-flex items-center gap-1.5 px-3.5 py-1.5 bg-slate-100 dark:bg-[#182234] hover:bg-slate-200 dark:hover:bg-[#233048] text-slate-800 dark:text-slate-200 rounded-lg text-xs font-semibold border border-slate-200 dark:border-[#233048] transition-all cursor-pointer">
              <span>Open Full Campaign Workspace</span><ArrowUpRight className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>
        {emailPackageOpen && (
          <div className="fixed inset-0 z-[110] flex items-center justify-center bg-slate-950/50 p-4" role="dialog" aria-modal="true" aria-label="Email campaign package">
            <div className="w-full max-w-md rounded-2xl bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] p-5 shadow-2xl space-y-4">
              <div className="flex items-center justify-between"><div><h3 className="font-bold text-slate-900 dark:text-white">Email campaign package</h3><p className="text-xs text-slate-500 mt-1">Posts, captions, links, images, and ready videos will be included.</p></div><button type="button" onClick={() => setEmailPackageOpen(false)} className="p-2 rounded-lg hover:bg-slate-100 dark:hover:bg-[#182234]" aria-label="Close"><X className="w-4 h-4" /></button></div>
              <label className="block text-xs font-semibold text-slate-600 dark:text-slate-300">Recipient email<input type="email" value={emailRecipient} onChange={event => setEmailRecipient(event.target.value)} className="mt-1 w-full rounded-xl border border-slate-200 dark:border-[#233048] bg-white dark:bg-[#0b0f17] p-2.5 text-sm" /></label>
              <div className="rounded-xl border border-blue-200 dark:border-blue-900 bg-blue-50 dark:bg-blue-950/30 p-3 text-[11px] text-blue-900 dark:text-blue-200">The package uses your connected Gmail account and sends immediately after you confirm.</div>
              <div className="flex justify-end gap-2"><button type="button" onClick={() => setEmailPackageOpen(false)} className="px-3 py-2 rounded-xl border border-slate-200 dark:border-[#233048] text-xs font-semibold">Cancel</button><button type="button" disabled={emailSending || !emailRecipient.trim()} onClick={emailCampaignPackage} className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl bg-emerald-600 text-white text-xs font-semibold disabled:opacity-50"><Mail className="w-3.5 h-3.5" />{emailSending ? 'Sending…' : 'Send package'}</button></div>
            </div>
          </div>
        )}
        {scheduleModalOpen && activePost && (
          <div className="fixed inset-0 z-[100] flex items-center justify-center bg-slate-950/50 p-4" role="dialog" aria-modal="true" aria-label="Choose publishing platform">
            <div className="w-full max-w-lg rounded-2xl bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] p-5 shadow-2xl space-y-4">
              <div className="flex items-center justify-between">
                <div><h3 className="font-bold text-slate-900 dark:text-white">Choose where to schedule</h3><p className="text-xs text-slate-500 mt-1">Choose the app for this post.</p></div>
                <button type="button" onClick={() => setScheduleModalOpen(false)} className="p-2 rounded-lg hover:bg-slate-100 dark:hover:bg-[#182234]" aria-label="Close"><X className="w-4 h-4" /></button>
              </div>
              <div>
                <span className="text-xs font-semibold text-slate-600 dark:text-slate-300">Choose a platform</span>
                <div className="mt-1.5 grid grid-cols-2 gap-2">
                  {SCHEDULE_TARGET_OPTIONS.map(option => <button key={option.id} type="button" onClick={() => { setScheduleTarget(option.id); const format = formatsForPlatform(option.id)[0]; if (format) setPromoVideoFormat(format) }} className={`flex items-center gap-2 rounded-xl border px-3 py-2.5 text-left text-xs font-semibold transition-colors ${scheduleTarget === option.id ? 'border-blue-500 bg-blue-50 text-blue-700 ring-1 ring-blue-500/30 dark:bg-blue-950/40 dark:text-blue-300' : 'border-slate-200 bg-white text-slate-700 hover:border-blue-300 dark:border-[#233048] dark:bg-[#0b0f17] dark:text-slate-300'}`}><ToolLogo name={option.tool} className="h-5 w-5 shrink-0" />{option.label}</button>)}
                </div>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-[minmax(0,1fr)_minmax(0,1.15fr)] gap-3">
                <label className="text-xs font-semibold text-slate-600 dark:text-slate-300">Date<input type="date" min={getLocalDateValue()} value={scheduleDate} onChange={event => setScheduleDate(event.target.value)} className="mt-1 w-full rounded-xl border border-slate-200 dark:border-[#233048] bg-white dark:bg-[#0b0f17] p-2.5 text-sm" /></label>
                <div className="min-w-0 text-xs font-semibold text-slate-600 dark:text-slate-300">Time<div className="mt-1 flex items-center gap-1.5">
                  <select aria-label="Hour" value={scheduleClock.hour} onChange={event => setScheduleTime(to24Hour(event.target.value, scheduleClock.minute, scheduleClock.period))} className="w-[72px] shrink-0 rounded-xl border border-slate-200 dark:border-[#233048] bg-white dark:bg-[#0b0f17] p-2.5 text-sm">{Array.from({ length: 12 }, (_, i) => String(i + 1).padStart(2, '0')).map(hour => <option key={hour} value={hour}>{hour}</option>)}</select>
                  <span>:</span>
                  <select aria-label="Minute" value={scheduleClock.minute} onChange={event => setScheduleTime(to24Hour(scheduleClock.hour, event.target.value, scheduleClock.period))} className="w-[72px] shrink-0 rounded-xl border border-slate-200 dark:border-[#233048] bg-white dark:bg-[#0b0f17] p-2.5 text-sm">{Array.from({ length: 60 }, (_, i) => String(i).padStart(2, '0')).map(minute => <option key={minute} value={minute}>{minute}</option>)}</select>
                  <select aria-label="AM or PM" value={scheduleClock.period} onChange={event => setScheduleTime(to24Hour(scheduleClock.hour, scheduleClock.minute, event.target.value))} className="w-[74px] shrink-0 rounded-xl border border-slate-200 dark:border-[#233048] bg-white dark:bg-[#0b0f17] p-2.5 text-sm"><option>AM</option><option>PM</option></select>
                </div></div>
              </div>
              <p className="-mt-2 text-[10px] text-slate-500">Local time · {scheduleTimezone}. YouTube receives the converted time automatically.</p>
              {scheduleTarget.toLowerCase().includes('youtube') && submittingSchedule && <div className="rounded-xl border border-blue-200 dark:border-blue-900 bg-blue-50 dark:bg-blue-950/30 p-3"><div className="flex items-center justify-between gap-3 text-[11px] font-semibold text-blue-800 dark:text-blue-200"><span>{youtubeScheduleProgress?.message || 'Preparing YouTube upload'}</span><span>{youtubeScheduleProgress?.progress_percent || 0}%</span></div><div className="mt-2 h-1.5 overflow-hidden rounded-full bg-blue-100 dark:bg-blue-900"><div className="h-full rounded-full bg-blue-600 transition-all" style={{ width: `${youtubeScheduleProgress?.progress_percent || 3}%` }} /></div></div>}
              {['linkedin', 'instagram'].some(platform => scheduleTarget.toLowerCase().includes(platform)) ? (
                <div className="rounded-xl border border-amber-200 dark:border-amber-900 bg-amber-50 dark:bg-amber-950/30 p-3 text-[11px] text-amber-900 dark:text-amber-200">
                  Publishing is not connected for {scheduleTarget} yet. Continue copies the caption, downloads the campaign image, and opens {scheduleTarget}; download the MP4 from this card if you want to upload the video too.
                </div>
              ) : scheduleTarget === 'Google Calendar' ? (
                <div className="rounded-xl border border-blue-200 dark:border-blue-900 bg-blue-50 dark:bg-blue-950/30 p-3 text-[11px] text-blue-900 dark:text-blue-200">
                  Add this post to Google Calendar at the selected date and time. If direct Calendar access is unavailable, you’ll get a prefilled event to save there.
                </div>
              ) : (
                <div className="rounded-xl border border-slate-200 dark:border-[#233048] bg-slate-50 dark:bg-[#0b0f17] p-3 text-[11px] text-slate-600 dark:text-slate-300">
                  Continue copies the caption, downloads the campaign image, and opens {scheduleTarget} so you can finish publishing there.
                </div>
              )}
              {error && <p role="alert" className="text-xs text-rose-600 dark:text-rose-400">{error}</p>}
              <div className="flex justify-end gap-2">
                {scheduleTarget.toLowerCase().includes('youtube') && !connectionsLoading && !hasYouTubeConnection && <button type="button" onClick={() => navigate('/integrations')} className="mr-auto px-3 py-2 text-xs font-semibold text-blue-600 underline">Connect YouTube</button>}
                {scheduleTarget.toLowerCase().includes('youtube') && error.toLowerCase().includes('reconnect youtube') && <button type="button" onClick={() => navigate('/integrations')} className="mr-auto px-3 py-2 text-xs font-semibold text-blue-600 underline">Update YouTube access</button>}
                <button type="button" onClick={() => setScheduleModalOpen(false)} className="px-3 py-2 rounded-xl border border-slate-200 dark:border-[#233048] text-xs font-semibold">Cancel</button>
                <button type="button" disabled={submittingSchedule || (scheduleTarget.toLowerCase().includes('youtube') && (connectionsLoading || !hasYouTubeConnection))} onClick={() => scheduleTarget.toLowerCase().includes('youtube') ? scheduleYouTubePost(activePost, currentIndex) : preparePlatformPost({ ...activePost, platform: scheduleTarget })} className="px-3 py-2 rounded-xl bg-blue-600 text-white text-xs font-semibold disabled:opacity-50">
                  {submittingSchedule ? 'Scheduling…' : scheduleTarget.toLowerCase().includes('youtube') ? 'Upload & Schedule on YouTube' : scheduleTarget === 'Google Calendar' ? 'Add to Google Calendar' : `Prepare in ${scheduleTarget}`}
                </button>
              </div>
            </div>
          </div>
        )}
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
