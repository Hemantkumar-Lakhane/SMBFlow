import React, { useCallback, useEffect, useMemo, useState } from 'react'
import { CalendarDays, Check, Copy, ExternalLink, Globe2, LoaderCircle, Plus, RefreshCw, Save, Send, Sparkles, Trash2, X } from 'lucide-react'
import { useServices } from '../../api/services/useServices'
import WorkflowStepTimeline from '../../components/workflow/WorkflowStepTimeline'
import ToolLogo from '../../components/common/ToolLogo'

const EMPTY_SETTINGS = { region: 'India', industry: '', timezone: 'Asia/Kolkata', calendar_id: 'primary', company_events: [] }
const PIPELINE_STEPS = [
  { id: 'organization', stepLabel: 'Step 1', title: 'Organization profile', tool: 'postgres', subtitle: 'Company name and saved organization details' },
  { id: 'calendar', stepLabel: 'Step 2', title: 'Event sources', tool: 'calendar', subtitle: 'Subscribed Google Calendars, public dates, and company milestones' },
  { id: 'drafts', stepLabel: 'Step 3', title: 'Event-fit & greeting', tool: 'claude', subtitle: 'Use the occasion and company profile to write one greeting' },
  { id: 'images', stepLabel: 'Step 4', title: 'Event greeting image', tool: 'imagerouter', subtitle: 'Create one colorful, event-specific greeting card' },
  { id: 'videos', stepLabel: 'Step 5', title: 'Greeting video', tool: 'ffmpeg', subtitle: 'Render an event-led video from the greeting visual' },
  { id: 'review', stepLabel: 'Step 6', title: 'Review & post', tool: 'webhook', subtitle: 'Review greetings and prepare them for social publishing' },
]

const DESTINATION_PLATFORMS = [
  { name: 'LinkedIn', logo: 'linkedin' },
  { name: 'Instagram', logo: 'instagram' },
  { name: 'X', logo: 'twitter' },
  { name: 'YouTube', logo: 'youtube' },
]

export default function EventSocialCampaignPage() {
  const services = useServices()
  const api = services?.eventCampaign
  const [settings, setSettings] = useState(EMPTY_SETTINGS)
  const [calendarConnected, setCalendarConnected] = useState(false)
  const [calendarConnectionError, setCalendarConnectionError] = useState('')
  const [runHistory, setRunHistory] = useState([])
  const [horizon, setHorizon] = useState(7)
  const [run, setRun] = useState(null)
  const [eventCandidates, setEventCandidates] = useState([])
  const [selectedEventIds, setSelectedEventIds] = useState([])
  const [eventsFetched, setEventsFetched] = useState(false)
  const [calendarEventCount, setCalendarEventCount] = useState(0)
  const [drafts, setDrafts] = useState({})
  const [loading, setLoading] = useState(true)
  const [running, setRunning] = useState(false)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [videoUrls, setVideoUrls] = useState({})
  const [postTarget, setPostTarget] = useState(null)
  const [targetPlatform, setTargetPlatform] = useState('LinkedIn')

  const loadSettings = useCallback(async () => {
    if (!api) return
    setLoading(true)
    try {
      const response = await api.getSettings()
      setSettings({ ...EMPTY_SETTINGS, ...(response?.settings || {}) })
      setCalendarConnected(Boolean(response?.calendar_connected))
      setCalendarConnectionError(response?.calendar_error || '')
      setRunHistory(await api.listRuns())
    } catch (e) {
      setError(e.message || 'Could not load campaign settings.')
    } finally { setLoading(false) }
  }, [api])

  useEffect(() => { loadSettings() }, [loadSettings])

  useEffect(() => {
    if (!run?.instance_id || !run.posts?.some(post => (!post.generated_asset_url && !['failed', 'ready'].includes(post.image_status)) || ['queued', 'generating'].includes(post.video_status) || post.generated_video?.status === 'generating')) return
    const timer = setInterval(async () => {
      try {
        const latest = await api.getRun(run.instance_id)
        setRun(latest)
      } catch { /* Keep the current draft visible if a poll briefly fails. */ }
    }, 4000)
    return () => clearInterval(timer)
  }, [api, run?.instance_id, run?.posts])

  useEffect(() => {
    if (!run?.instance_id) return
    let disposed = false
    const created = []
    Promise.all((run.posts || []).filter(post => post.generated_video?.status === 'ready').map(async post => {
      try {
        const blob = await api.getVideo(run.instance_id, post.generated_video.video_id)
        const url = URL.createObjectURL(blob)
        created.push(url)
        if (!disposed) setVideoUrls(prev => ({ ...prev, [post.id]: url }))
      } catch { /* Download remains available through the authenticated service retry. */ }
    }))
    return () => { disposed = true; created.forEach(URL.revokeObjectURL) }
  }, [api, run?.instance_id, run?.posts])

  const update = (key, value) => setSettings(prev => ({ ...prev, [key]: value }))
  async function saveSettings() {
    if ((settings.company_events || []).some(event => !event.name?.trim() || !event.date?.trim())) {
      setError('Complete or remove each company date before saving settings.')
      return
    }
    setSaving(true); setError(''); setNotice('')
    try {
      const response = await api.saveSettings(settings)
      setSettings({ ...EMPTY_SETTINGS, ...(response?.settings || settings) })
      setNotice('Organization campaign settings saved.')
    } catch (e) { setError(e.message || 'Could not save settings.') }
    finally { setSaving(false) }
  }

  async function findEvents() {
    setRunning(true); setError(''); setNotice(''); setRun(null); setEventsFetched(false)
    try {
      const result = await api.findEvents({ horizon_days: Number(horizon) })
      setEventCandidates(result.events || [])
      setSelectedEventIds((result.events || []).map(event => event.id))
      setCalendarEventCount(result.calendar_event_count || 0)
      setCalendarConnected(Boolean(result.calendar_connected))
      setEventsFetched(true)
      if (result.calendar_read_error) setError('Google Calendar could not be read. Check its connection and access, then retry event discovery.')
      else if (!result.events?.length) setNotice('No events were found in this date range. Try a longer window or add a company milestone.')
    } catch (e) { setError(e.message || 'Could not fetch events.') }
    finally { setRunning(false) }
  }

  async function generate() {
    if (!selectedEventIds.length) { setError('Select at least one event to create a campaign.'); return }
    setRunning(true); setError(''); setNotice(''); setRun(null); setDrafts({})
    try {
      const result = await api.run({ horizon_days: Number(horizon), platforms: ['LinkedIn'], selected_event_ids: selectedEventIds })
      setRun(result)
      setDrafts(Object.fromEntries((result.posts || []).map(post => [post.id, post.caption])))
      if (result.instance_id) setRunHistory(prev => [{ instance_id: result.instance_id, started_at: new Date().toISOString(), status: result.status, post_count: result.posts?.length || 0, event_count: new Set((result.posts || []).map(post => post.event_id)).size }, ...prev.filter(item => item.instance_id !== result.instance_id)].slice(0, 20))
      if (result.status === 'no_relevant_events') setNotice(result.message)
    } catch (e) { setError(e.message || 'Campaign generation failed.') }
    finally { setRunning(false) }
  }

  async function decide(post, decision) {
    setError('')
    try {
      const result = await api.reviewPost(run.instance_id, post.id, { decision, caption: drafts[post.id] ?? post.caption })
      setRun(prev => ({ ...prev, posts: prev.posts.map(item => item.id === post.id ? { ...item, caption: result.caption, status: result.status } : item) }))
      setNotice(decision === 'approved' ? 'Draft approved and ready for platform handoff.' : 'Draft rejected.')
    } catch (e) { setError(e.message || 'Could not save review decision.') }
  }

  async function copyCaption(post) {
    try { await navigator.clipboard.writeText(drafts[post.id] ?? post.caption); setNotice('Caption copied.') }
    catch { setError('Clipboard access is unavailable in this browser.') }
  }

  async function preparePost(post) {
    try {
      const destinations = { LinkedIn: 'https://www.linkedin.com/feed/', Instagram: 'https://www.instagram.com/', X: 'https://x.com/compose/post', YouTube: 'https://studio.youtube.com/' }
      window.open(destinations[targetPlatform], '_blank', 'noopener,noreferrer')
      await navigator.clipboard.writeText(drafts[post.id] ?? post.caption)
      let mediaUrl = post.generated_asset_url
      let filename = `event-greeting-${post.event_name.toLowerCase().replace(/[^a-z0-9]+/g, '-')}.png`
      if (post.generated_video?.status === 'ready') {
        const blob = await api.getVideo(run.instance_id, post.generated_video.video_id)
        mediaUrl = URL.createObjectURL(blob)
        filename = `event-greeting-${post.event_name.toLowerCase().replace(/[^a-z0-9]+/g, '-')}.mp4`
      }
      if (mediaUrl) {
        const link = document.createElement('a')
        link.href = mediaUrl
        link.download = filename
        document.body.appendChild(link); link.click(); link.remove()
        if (mediaUrl.startsWith('blob:')) setTimeout(() => URL.revokeObjectURL(mediaUrl), 60000)
      }
      setNotice(`Caption copied${mediaUrl ? ' and campaign media downloaded' : ''}. Finish the post on ${targetPlatform}.`)
      setPostTarget(null)
    } catch (e) { setError(e.message || 'Could not prepare this post.') }
  }

  async function openRun(instanceId) {
    setError('')
    try {
      const result = await api.getRun(instanceId)
      setRun(result)
      setDrafts(Object.fromEntries((result.posts || []).map(post => [post.id, post.caption])))
    } catch (e) { setError(e.message || 'Could not load this campaign run.') }
  }

  async function retryMedia(post) {
    setError('')
    try {
      await api.generateMedia(run.instance_id, post.id)
      setRun(prev => ({ ...prev, posts: prev.posts.map(item => item.id === post.id ? { ...item, image_status: 'queued', video_status: 'queued', generated_asset_url: null, generated_video: null, image_error: null, video_error: null } : item) }))
      setNotice(`Generating a new event image and greeting video for ${post.event_name}.`)
    } catch (e) { setError(e.message || 'Could not restart media generation.') }
  }

  const eventCount = useMemo(() => new Set((run?.posts || []).map(post => post.event_id)).size, [run])

  if (loading) return <div className="min-h-full grid place-items-center text-slate-500"><LoaderCircle className="animate-spin mr-2" size={18} /> Loading campaign settings…</div>

  return (
    <div className="min-h-full bg-slate-50 dark:bg-[#0b0f17] text-slate-900 dark:text-slate-100 px-4 py-7 md:px-8">
      <div className="max-w-6xl mx-auto space-y-6">
        <header className="flex flex-col md:flex-row md:items-end md:justify-between gap-4">
          <div>
            <div className="flex items-center gap-2 text-blue-600 text-sm font-semibold"><Sparkles size={16} /> MARKETING WORKFLOW</div>
            <h1 className="mt-2 text-2xl md:text-3xl font-bold">Event-to-Social Campaign</h1>
            <p className="mt-2 text-sm text-slate-500 max-w-2xl">Find relevant moments coming up and turn them into tailored social drafts for your company.</p>
          </div>
        </header>

        {(error || notice) && <div role="status" className={`rounded-xl border px-4 py-3 text-sm ${error ? 'border-rose-200 bg-rose-50 text-rose-700 dark:bg-rose-950/30 dark:border-rose-900 dark:text-rose-300' : 'border-blue-200 bg-blue-50 text-blue-700 dark:bg-blue-950/30 dark:border-blue-900 dark:text-blue-300'}`}>{error || notice}</div>}

        <div className="grid xl:grid-cols-[minmax(0,1fr)_minmax(300px,0.8fr)] gap-5 items-start">
          <section className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-[#121826] shadow-sm overflow-hidden">
            <div className="p-5 border-b border-slate-100 dark:border-slate-800">
              <h2 className="font-bold flex items-center gap-2"><Globe2 size={18} className="text-blue-600" /> Organization context</h2>
              <p className="text-xs text-slate-500 mt-1">These details help filter events and shape relevant copy.</p>
            </div>
            <div className="p-5 grid md:grid-cols-2 gap-4">
              <label className="text-sm font-medium">Region
                <input value={settings.region} onChange={e => update('region', e.target.value)} placeholder="India" className="mt-1.5 w-full rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2.5 text-sm" />
              </label>
              <label className="text-sm font-medium">Industry
                <input value={settings.industry} onChange={e => update('industry', e.target.value)} placeholder="Technology, retail, healthcare…" className="mt-1.5 w-full rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2.5 text-sm" />
              </label>
              <label className="text-sm font-medium">Timezone
                <input value={settings.timezone} onChange={e => update('timezone', e.target.value)} placeholder="Asia/Kolkata" className="mt-1.5 w-full rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2.5 text-sm" />
              </label>
            </div>

            <div className="px-5 pb-5">
              <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
                <div><h3 className="text-sm font-semibold">Company dates</h3><p className="text-xs text-slate-500 mt-0.5">Add founding days, launches, and annual milestones. Use MM-DD for annual dates.</p></div>
                <button type="button" onClick={() => update('company_events', [...(settings.company_events || []), { name: '', date: '', description: '' }])} className="inline-flex items-center gap-1.5 text-xs font-semibold text-blue-600"><Plus size={14} /> Add date</button>
              </div>
              <div className="space-y-2">
                {(settings.company_events || []).map((event, index) => <div key={index} className="grid sm:grid-cols-[1fr_150px_1fr_auto] gap-2 items-center">
                  <input aria-label="Company event name" value={event.name || ''} onChange={e => update('company_events', settings.company_events.map((row, i) => i === index ? { ...row, name: e.target.value } : row))} placeholder="Company founding day" className="rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 text-sm" />
                  <input aria-label="Company event date" value={event.date || ''} onChange={e => update('company_events', settings.company_events.map((row, i) => i === index ? { ...row, date: e.target.value } : row))} placeholder="MM-DD or YYYY-MM-DD" className="rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 text-sm" />
                  <input aria-label="Company event description" value={event.description || ''} onChange={e => update('company_events', settings.company_events.map((row, i) => i === index ? { ...row, description: e.target.value } : row))} placeholder="Optional context" className="rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 text-sm" />
                  <button type="button" aria-label="Remove company date" onClick={() => update('company_events', settings.company_events.filter((_, i) => i !== index))} className="p-2 text-slate-400 hover:text-rose-600"><Trash2 size={16} /></button>
                </div>)}
                {!settings.company_events?.length && <p className="rounded-lg bg-slate-50 dark:bg-slate-900/60 px-3 py-3 text-xs text-slate-500">No company dates added yet.</p>}
              </div>
            </div>
            <div className="px-5 py-4 bg-slate-50 dark:bg-slate-900/60 border-t border-slate-100 dark:border-slate-800 flex justify-end">
              <button onClick={saveSettings} disabled={saving} className="inline-flex items-center gap-2 rounded-xl bg-slate-900 text-white dark:bg-blue-600 px-4 py-2.5 text-sm font-semibold disabled:opacity-60"><Save size={16} /> {saving ? 'Saving…' : 'Save settings'}</button>
            </div>
          </section>

          <section className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-[#121826] shadow-sm p-5 space-y-5">
            <div><h2 className="font-bold flex items-center gap-2"><CalendarDays size={18} className="text-blue-600" /> Build a campaign</h2><p className="text-xs text-slate-500 mt-1">On demand, for the next 7, 15, or 30 days.</p></div>
            <div>
              <label className="text-sm font-semibold">Look ahead</label>
              <div className="mt-2 grid grid-cols-4 gap-2">{[7, 15, 30, 90].map(days => <button key={days} onClick={() => { setHorizon(days); setEventsFetched(false); setEventCandidates([]) }} className={`rounded-xl border px-3 py-2.5 text-sm font-semibold ${horizon === days ? 'border-blue-500 bg-blue-50 text-blue-700 dark:bg-blue-950/40 dark:text-blue-300' : 'border-slate-200 dark:border-slate-700'}`}>{days === 90 ? '3 months' : `${days} days`}</button>)}</div>
            </div>
            <div>
            </div>
            <div className={`rounded-xl border p-3 text-xs leading-5 ${calendarConnected ? 'border-emerald-200 bg-emerald-50/70 text-emerald-800 dark:bg-emerald-950/20 dark:border-emerald-900 dark:text-emerald-300' : 'border-amber-200 bg-amber-50/70 text-amber-800 dark:bg-amber-950/20 dark:border-amber-900 dark:text-amber-300'}`}>
              <div className="font-semibold flex items-center gap-2"><CalendarDays size={14} /> {calendarConnected ? 'Google Calendar connected' : 'Google Calendar not connected'}</div>
              <div className="mt-1">{calendarConnected ? 'Google Calendar access verified. Reads events from calendars on your account, plus regional public observances and saved company dates.' : `${calendarConnectionError || 'Google Calendar is not connected.'} Public observances and saved company dates can still be used.`}</div>
            </div>
            <button onClick={findEvents} disabled={running} className="w-full inline-flex justify-center items-center gap-2 rounded-xl bg-blue-600 text-white px-4 py-3 font-bold shadow-sm hover:bg-blue-700 disabled:opacity-60"><CalendarDays size={17} /> {running ? 'Fetching calendar events…' : 'Fetch events'}</button>
            {running && <div className="text-center text-xs text-slate-500 flex items-center justify-center gap-2"><LoaderCircle className="animate-spin" size={14} /> Reading the selected date range.</div>}
          </section>
        </div>

        {eventsFetched && <section className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-[#121826] p-5 shadow-sm space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3"><div><p className="text-xs font-semibold uppercase tracking-wide text-blue-600">Choose occasions</p><h2 className="mt-1 text-lg font-bold">{eventCandidates.length} events found · {selectedEventIds.length} selected</h2><p className="mt-1 text-xs text-slate-500">Choose the occasions for your greeting campaign. Product Launch reminder events are excluded.</p></div><div className="flex gap-2"><button type="button" onClick={() => setSelectedEventIds(eventCandidates.map(event => event.id))} className="rounded-lg border border-slate-200 dark:border-slate-700 px-3 py-2 text-xs font-semibold">Select all</button><button type="button" onClick={() => setSelectedEventIds([])} className="rounded-lg border border-slate-200 dark:border-slate-700 px-3 py-2 text-xs font-semibold">Clear</button></div></div>
          {eventCandidates.length > 0 ? <div className="grid md:grid-cols-2 xl:grid-cols-3 gap-3">{eventCandidates.map(event => { const checked = selectedEventIds.includes(event.id); return <label key={event.id} className={`flex gap-3 rounded-xl border p-3 cursor-pointer ${checked ? 'border-blue-400 bg-blue-50/60 dark:bg-blue-950/20' : 'border-slate-200 dark:border-slate-700'}`}><input type="checkbox" checked={checked} onChange={() => setSelectedEventIds(current => checked ? current.filter(id => id !== event.id) : [...current, event.id])} className="mt-1 accent-blue-600" /><span><span className="block text-sm font-semibold">{event.name}</span><span className="mt-1 block text-xs text-slate-500">{event.date} · {event.source === 'google_calendar' ? 'Google Calendar' : event.source === 'company_date' ? 'Company date' : 'Public observance'}</span></span></label> })}</div> : <p className="rounded-lg bg-slate-50 dark:bg-slate-900 p-4 text-sm text-slate-500">No selectable events in this range.</p>}
          <button onClick={generate} disabled={running || !selectedEventIds.length} className="w-full inline-flex justify-center items-center gap-2 rounded-xl bg-blue-600 text-white px-4 py-3 font-bold shadow-sm hover:bg-blue-700 disabled:opacity-60"><Sparkles size={17} /> {running ? 'Creating one greeting per event…' : `Create campaign for ${selectedEventIds.length} selected`}</button>
        </section>}

        <section aria-label="Campaign pipeline" className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-[#121826] p-4 md:p-5 shadow-sm">
          <div className="flex items-start justify-between gap-4"><div><p className="text-xs font-semibold uppercase tracking-wide text-blue-600">Workflow pipeline</p><h2 className="mt-1 font-bold">Event to campaign deliverables</h2></div><span className="shrink-0 rounded-full bg-slate-100 dark:bg-slate-800 px-3 py-1 text-xs text-slate-600 dark:text-slate-300">{run ? `${run.calendar_event_count ?? 0} calendar events scanned` : eventsFetched ? `${calendarEventCount} calendar events found` : 'Choose a date range to begin'}</span></div>
          {run?.calendar_read_error && <div className="mt-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-200">Google Calendar could not be read. This run used public dates and saved company events; check the Google Calendar connection and its read access.</div>}
          <WorkflowStepTimeline steps={run?.pipeline || PIPELINE_STEPS.map((step, index) => ({ ...step, status: running && index === 1 ? 'running' : 'idle' }))} showOutcome={false} compact={false} className="mt-3" />
        </section>

        {run && <section className="space-y-4">
          <div className="flex flex-col sm:flex-row sm:items-end sm:justify-between gap-2"><div><p className="text-xs font-semibold text-blue-600 uppercase tracking-wide">Campaign review</p><h2 className="text-xl font-bold mt-1">{eventCount} relevant {eventCount === 1 ? 'event' : 'events'} · {run.posts?.length || 0} {run.posts?.length === 1 ? 'post' : 'posts'}</h2></div><div className="flex items-center gap-3">{runHistory.length > 1 && <select aria-label="Previous campaign runs" value={run.instance_id} onChange={e => openRun(e.target.value)} className="rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 text-xs"><option value={run.instance_id}>Current campaign</option>{runHistory.filter(item => item.instance_id !== run.instance_id).map(item => <option key={item.instance_id} value={item.instance_id}>{new Date(item.started_at).toLocaleString()} · {item.post_count} posts</option>)}</select>}<button onClick={generate} disabled={running} className="inline-flex items-center gap-2 text-sm font-semibold text-slate-600 dark:text-slate-300"><RefreshCw size={15} /> Run again</button></div></div>
          {!run.posts?.length ? <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-[#121826] p-5 text-sm text-slate-600 dark:text-slate-300"><p className="font-semibold">{run.events?.length ? `Found ${run.events.length} dates, but none were selected as relevant for social posts.` : 'No events or observances were found in this date window.'}</p><p className="mt-1 text-xs text-slate-500">Google Calendar meetings and private events are not automatically turned into marketing posts. Check the dates below, connect the right calendar, or add a company milestone.</p>{run.events?.length > 0 && <div className="mt-4 grid sm:grid-cols-2 lg:grid-cols-3 gap-2">{run.events.slice(0, 12).map(event => <div key={event.id} className="rounded-lg border border-slate-200 dark:border-slate-700 px-3 py-2"><p className="text-xs font-semibold">{event.name}</p><p className="mt-0.5 text-[11px] text-slate-500">{event.date} · {event.source === 'google_calendar' ? 'Google Calendar' : event.source === 'company_date' ? 'Company date' : 'Public observance'}</p></div>)}</div>}</div> : <div className="grid lg:grid-cols-2 gap-4">{run.posts.map(post => <article key={post.id} className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-[#121826] p-5 shadow-sm">
            <div className="flex items-start justify-between gap-3"><div><div className="text-xs text-slate-500 flex items-center gap-1.5"><CalendarDays size={13} /> {post.event_date} · {post.event_source === 'google_calendar' ? 'Google Calendar' : post.event_source === 'company_date' ? 'Company date' : post.event_source === 'public_holiday_api' ? 'Public holiday calendar' : 'Observance'}</div><h3 className="font-bold mt-1">{post.event_name}</h3></div><span className={`shrink-0 rounded-full px-2.5 py-1 text-xs font-semibold ${post.status === 'approved' ? 'bg-emerald-100 text-emerald-700' : post.status === 'rejected' ? 'bg-slate-100 text-slate-500' : 'bg-amber-100 text-amber-800'}`}>{post.status === 'pending_review' ? 'Needs review' : post.status}</span></div>
            <div className="mt-4 flex items-center justify-between"><span className="inline-flex items-center gap-2 text-sm font-semibold text-blue-700 dark:text-blue-300"><span className="grid place-items-center w-6 h-6 rounded-md bg-blue-50 dark:bg-blue-950/40"><CalendarDays size={14} /></span>Event greeting</span><button onClick={() => copyCaption(post)} className="inline-flex items-center gap-1.5 text-xs font-semibold text-slate-500 hover:text-blue-600"><Copy size={14} /> Copy caption</button></div>
            {post.rationale && <p className="mt-3 text-xs text-slate-500">{post.rationale}</p>}
            <textarea aria-label={`${post.event_name} greeting caption`} value={drafts[post.id] ?? post.caption} onChange={e => setDrafts(prev => ({ ...prev, [post.id]: e.target.value }))} disabled={post.status === 'approved' || post.status === 'rejected'} rows={5} className="mt-3 w-full rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-900/70 px-3 py-3 text-sm leading-6 resize-y" />
            {post.hashtags?.length > 0 && <div className="mt-2 flex flex-wrap gap-1.5">{post.hashtags.map(tag => <span key={tag} className="rounded-full bg-blue-50 dark:bg-blue-950/40 px-2 py-1 text-xs text-blue-700 dark:text-blue-300">{tag.startsWith('#') ? tag : `#${tag}`}</span>)}</div>}
            {post.generated_asset_url ? <img src={post.generated_asset_url} alt={`Event greeting visual for ${post.event_name}`} className="mt-3 w-full max-h-96 object-contain rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50" /> : <div className="mt-3 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-900/60 p-4"><p className="text-[11px] font-semibold uppercase text-slate-400">Event greeting visual</p><p className="mt-1 text-xs text-slate-600 dark:text-slate-300">{post.image_status === 'failed' ? `Image unavailable: ${post.image_error || post.media_error || 'This older run has no saved image. Run the campaign again to generate it.'}` : `${post.image_status === 'queued' ? 'Image queued' : 'Creating an event-specific greeting visual'}${post.image_progress?.progress_percent ? ` · ${post.image_progress.progress_percent}%` : ''}`}</p>{!['failed', 'ready'].includes(post.image_status) && <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800"><div className="h-full rounded-full bg-blue-600 transition-all" style={{ width: `${post.image_progress?.progress_percent || 8}%` }} /></div>}</div>}
            {post.generated_video?.status === 'ready' ? <div className="mt-3"><video controls className="w-full rounded-xl bg-black" src={videoUrls[post.id]} /><a className="mt-2 inline-block text-xs font-semibold text-blue-600 underline" href={videoUrls[post.id]} download={`event-greeting-${post.generated_video.video_id}.mp4`}>Download greeting video</a></div> : <div className="mt-3 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-900/60 p-3 text-xs text-slate-600 dark:text-slate-300">{post.video_status === 'failed' ? `Video unavailable: ${post.video_error || 'FFmpeg rendering failed.'}` : post.video_status === 'blocked' ? 'Video waits for the greeting image.' : `${post.video_status === 'generating' ? `Rendering event greeting video` : 'Greeting video queued'}${post.video_progress?.progress_percent ? ` · ${post.video_progress.progress_percent}%` : ''}`}{post.video_status !== 'failed' && post.video_status !== 'blocked' && <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800"><div className="h-full rounded-full bg-violet-600 transition-all" style={{ width: `${post.video_progress?.progress_percent || (post.video_status === 'queued' ? 5 : 12)}%` }} /></div>}</div>}
            {(post.image_status === 'failed' || post.video_status === 'failed' || post.video_status === 'blocked') && <button onClick={() => retryMedia(post)} className="mt-3 rounded-lg border border-blue-200 px-3 py-2 text-xs font-semibold text-blue-700 hover:bg-blue-50 dark:border-blue-900 dark:text-blue-300">Retry image and video</button>}

            {post.status === 'pending_review' && <div className="mt-4 flex justify-end gap-2"><button onClick={() => decide(post, 'rejected')} className="rounded-lg border border-slate-200 dark:border-slate-700 px-3 py-2 text-xs font-semibold">Reject</button><button onClick={() => decide(post, 'approved')} className="inline-flex items-center gap-1.5 rounded-lg bg-blue-600 px-3 py-2 text-xs font-semibold text-white"><Check size={14} /> Approve draft</button></div>}
            {post.status === 'approved' && <p className="mt-4 text-xs text-emerald-700 dark:text-emerald-300">Approved and ready to prepare for your chosen platform.</p>}
            {post.status !== 'rejected' && <div className="mt-4 flex justify-end"><button onClick={() => { setPostTarget(post); setTargetPlatform('LinkedIn') }} className="inline-flex items-center gap-2 rounded-xl bg-blue-600 px-4 py-2.5 text-sm font-semibold text-white shadow-sm hover:bg-blue-700"><Send size={15} /> Post <ExternalLink size={14} /></button></div>}
          </article>)}</div>}
        </section>}
        {postTarget && <div className="fixed inset-0 z-[100] grid place-items-center bg-slate-950/50 p-4" onMouseDown={event => { if (event.target === event.currentTarget) setPostTarget(null) }}>
          <section role="dialog" aria-modal="true" aria-labelledby="post-destination-title" className="w-full max-w-lg rounded-2xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-[#121826] p-5 shadow-2xl">
            <div className="flex items-start justify-between gap-4"><div><h2 id="post-destination-title" className="text-lg font-bold">Choose where to post</h2><p className="mt-1 text-sm text-slate-500">{postTarget.event_name} - {postTarget.event_date}</p></div><button aria-label="Close" onClick={() => setPostTarget(null)} className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800"><X size={18} /></button></div>
            <div className="mt-5 grid grid-cols-2 gap-2">{DESTINATION_PLATFORMS.map(platform => <button key={platform.name} type="button" onClick={() => setTargetPlatform(platform.name)} className={`flex items-center gap-3 rounded-xl border px-3 py-3 text-sm font-semibold ${targetPlatform === platform.name ? 'border-blue-500 bg-blue-50 text-blue-700 dark:bg-blue-950/40 dark:text-blue-300' : 'border-slate-200 dark:border-slate-700'}`}><ToolLogo name={platform.logo} className="h-5 w-5" />{platform.name}{targetPlatform === platform.name && <Check size={15} className="ml-auto" />}</button>)}</div>
            <p className="mt-4 rounded-xl bg-slate-50 dark:bg-slate-900 px-3 py-3 text-xs leading-5 text-slate-600 dark:text-slate-300">We will copy the caption, download the generated greeting image or video when ready, and open {targetPlatform}. Finish publishing there.</p>
            <div className="mt-5 flex justify-end gap-2"><button onClick={() => setPostTarget(null)} className="rounded-xl border border-slate-200 dark:border-slate-700 px-4 py-2.5 text-sm font-semibold">Cancel</button><button onClick={() => preparePost(postTarget)} className="inline-flex items-center gap-2 rounded-xl bg-blue-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-blue-700"><Send size={15} /> Prepare post</button></div>
          </section>
        </div>}
      </div>
    </div>
  )
}
