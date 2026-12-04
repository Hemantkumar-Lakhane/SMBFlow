// frontend/src/pages/client/meeting-intelligence/AddMeetingPanel.jsx
// Clean 3-mode Add Meeting view: Google Meet, Audio Upload, or Paste Notes.

import React, { useState, useRef, useEffect } from 'react'
import {
  Video, Mic, FileText, ChevronDown, AlertCircle, X,
  Loader2, CheckCircle2, RefreshCw, ArrowLeft, Radio, Check
} from 'lucide-react'
import { SAMPLE_MEETINGS, formatFileSize } from './meetingUtils'

const ALLOWED_EXTENSIONS = ['.mp3', '.wav', '.m4a', '.webm', '.mpeg', '.mpg', '.mpga']
const MAX_SIZE_BYTES = 50 * 1024 * 1024

export default function AddMeetingPanel({
  formData,
  onChange,
  onReset,
  onCancel,
  onSubmit,
  onOpenCaptureHub,
  onMeetingCompleted,
  synthesizing,
  progressSteps = [],
  api,
  hasExistingMeetings = false,
}) {
  const activeMode = formData.input_mode || 'paste_transcript'
  const [isUploading, setIsUploading] = useState(false)
  const [dragOver, setDragOver] = useState(false)
  const [showDetails, setShowDetails] = useState(false)
  const [showSamples, setShowSamples] = useState(false)
  const [errorMsg, setErrorMsg] = useState('')
  const fileInputRef = useRef(null)

  const [botState, setBotState] = useState({
    isDispatching: false,
    botId: null,
    status: null,
    message: null,
  })

  // Poll live Google Meet capture status until completed or failed
  useEffect(() => {
    if (!botState.botId || botState.status === 'completed' || botState.status === 'failed') return
    let isMounted = true
    const interval = setInterval(async () => {
      try {
        const res = await api.get(`/workflows/meeting-intelligence/google-meet/status/${botState.botId}`)
        if (!isMounted || !res) return
        if (res.status === 'completed') {
          setBotState(prev => ({
            ...prev,
            status: 'completed',
            message: 'Meeting finished and analyzed. Opening meeting summary...',
          }))
          if (res.instance_id && onMeetingCompleted) {
            onMeetingCompleted(res.instance_id)
          }
        } else if (res.status === 'in_call' || res.status === 'bot_joined') {
          setBotState(prev => ({
            ...prev,
            status: 'in_call',
            message: 'SMBFlow Notetaker is in the call recording. Results generate automatically after you leave.',
          }))
        } else if (
          res.status === 'recording_processing' ||
          res.status === 'processing_transcript' ||
          res.status === 'processing'
        ) {
          setBotState(prev => ({
            ...prev,
            status: 'recording_processing',
            message: 'Call ended. Transcribing audio and preparing summary, commitments, and follow-up draft...',
          }))
        } else if (res.status === 'failed') {
          setBotState(prev => ({
            ...prev,
            status: 'failed',
            message: res.error_message || 'The notetaker could not join or capture this meeting.',
          }))
        }
      } catch (_) {}
    }, 4000)

    return () => {
      isMounted = false
      clearInterval(interval)
    }
  }, [botState.botId, botState.status, api, onMeetingCompleted])

  const handleModeChange = (mode) => {
    onChange('input_mode', mode)
    setErrorMsg('')
  }

  const handleSelectSample = (sample) => {
    onChange('transcript', sample.text)
    onChange('conversation_title', sample.convTitle)
    onChange('contact_name', sample.contactName)
    if (!formData.conversation_date) {
      onChange('conversation_date', new Date().toISOString().split('T')[0])
    }
    setShowSamples(false)
    setErrorMsg('')
  }

  async function handleFileProcess(file) {
    if (!file) return
    setErrorMsg('')

    const ext = '.' + file.name.split('.').pop().toLowerCase()
    if (!ALLOWED_EXTENSIONS.includes(ext)) {
      setErrorMsg(`Unsupported file format "${ext}". Please upload an MP3, WAV, M4A, WebM, or MPEG file.`)
      return
    }

    if (file.size > MAX_SIZE_BYTES) {
      setErrorMsg(`File exceeds the 50 MB limit (${(file.size / (1024 * 1024)).toFixed(1)} MB).`)
      return
    }

    setIsUploading(true)
    try {
      const uploadData = new FormData()
      uploadData.append('file', file)
      const res = await api.upload('/workflows/meeting-intelligence/upload-audio', uploadData)
      if (res && (res.stored_path || res.file_id)) {
        onChange('recording', {
          file_id: res.file_id,
          filename: res.filename || file.name,
          size_bytes: res.size_bytes || file.size,
          content_type: res.content_type || file.type,
          stored_path: res.stored_path,
        })
        if (!formData.conversation_title) {
          onChange('conversation_title', file.name.replace(/\.[^/.]+$/, ''))
        }
      } else {
        throw new Error('Upload response missing file reference.')
      }
    } catch (err) {
      setErrorMsg(err?.message || 'Failed to upload audio file.')
    } finally {
      setIsUploading(false)
    }
  }

  async function handleDispatchBot() {
    const rawUrl = (formData.meet_url || '').trim()
    if (!rawUrl || rawUrl.length < 5) {
      setErrorMsg('Please enter a valid Google Meet link (for example, https://meet.google.com/abc-defg-hij).')
      return
    }
    setErrorMsg('')
    setBotState({
      isDispatching: true,
      botId: null,
      status: 'dispatching',
      message: 'Connecting notetaker to Google Meet...',
    })
    try {
      const res = await api.post('/workflows/meeting-intelligence/google-meet/capture', {
        meeting_url: rawUrl,
        conversation_title: formData.conversation_title || 'Google Meet Session',
        contact_name: formData.contact_name || 'Meeting Attendees',
      })
      if (res && (res.bot_id || res.ingestion_id || res.instance_id)) {
        const bId = res.bot_id || res.ingestion_id || ''
        setBotState({
          isDispatching: false,
          botId: bId,
          status: res.status || 'waiting_for_bot',
          message:
            res.status === 'completed'
              ? 'Meeting already processed. Opening summary...'
              : res.message || 'Notetaker requested to join. Click "Admit" in your Google Meet window.',
        })
        if (res.status === 'completed' && res.instance_id && onMeetingCompleted) {
          onMeetingCompleted(res.instance_id)
        }
      }
    } catch (err) {
      setBotState({ isDispatching: false, botId: null, status: 'failed', message: null })
      setErrorMsg(err?.response?.data?.detail || err.message || 'Could not send the notetaker to this Google Meet.')
    }
  }

  async function handleRefreshBotStatus() {
    if (!botState.botId) return
    try {
      const res = await api.get(`/workflows/meeting-intelligence/google-meet/status/${botState.botId}`)
      if (res) {
        setBotState(prev => ({
          ...prev,
          status: res.status,
          message:
            res.status === 'completed'
              ? 'Meeting finished and analyzed. Opening meeting summary...'
              : res.status === 'in_call' || res.status === 'bot_joined'
              ? 'SMBFlow Notetaker is in the call recording. Results generate automatically after you leave.'
              : res.status === 'recording_processing' || res.status === 'processing_transcript'
              ? 'Call ended. Transcribing audio and preparing summary, commitments, and follow-up draft...'
              : res.error_message || prev.message,
        }))
        if (res.status === 'completed' && res.instance_id && onMeetingCompleted) {
          onMeetingCompleted(res.instance_id)
        }
      }
    } catch (_) {}
  }

  const transcriptText = formData.transcript || ''
  const wordCount = transcriptText.trim() ? transcriptText.trim().split(/\s+/).length : 0
  const audioRec = formData.recording
  const hasAudio = Boolean(audioRec && (audioRec.stored_path || audioRec.filename))
  const meetUrlVal = (formData.meet_url || '').trim()

  const isFormValid =
    activeMode === 'paste_transcript'
      ? transcriptText.trim().length >= 10
      : activeMode === 'audio_upload'
      ? hasAudio
      : meetUrlVal.length >= 3

  // Processing view (calm, linear progress list)
  if (synthesizing) {
    return (
      <div className="max-w-2xl mx-auto py-8">
        <div className="bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] rounded-xl p-6 sm:p-8 shadow-2xs space-y-6">
          <div className="flex items-start gap-3.5">
            <div className="w-9 h-9 rounded-lg bg-blue-50 dark:bg-blue-950/60 border border-blue-200 dark:border-blue-800 flex items-center justify-center text-blue-600 dark:text-blue-400 shrink-0">
              <Loader2 className="w-4 h-4 animate-spin" />
            </div>
            <div>
              <h2 className="text-base font-semibold text-slate-900 dark:text-white">
                Preparing your meeting brief
              </h2>
              <p className="text-sm text-slate-500 dark:text-slate-400 mt-0.5">
                Transcribing notes, organizing key commitments, and drafting your follow-up email.
              </p>
            </div>
          </div>

          <div className="divide-y divide-slate-100 dark:divide-[#1e293b] border border-slate-200 dark:border-[#233048] rounded-lg overflow-hidden">
            {progressSteps.map((step, idx) => {
              const isDone = step.status === 'completed'
              const isActive = step.status === 'active' || step.status === 'running'
              const isFailed = step.status === 'failed'
              return (
                <div key={step.id || idx} className="px-4 py-3 flex items-center justify-between gap-3 bg-white dark:bg-[#121826]">
                  <div className="flex items-center gap-3 min-w-0">
                    {isDone ? (
                      <CheckCircle2 className="w-4 h-4 text-emerald-600 dark:text-emerald-400 shrink-0" />
                    ) : isActive ? (
                      <Loader2 className="w-4 h-4 text-blue-600 dark:text-blue-400 animate-spin shrink-0" />
                    ) : isFailed ? (
                      <AlertCircle className="w-4 h-4 text-rose-600 dark:text-rose-400 shrink-0" />
                    ) : (
                      <span className="w-4 h-4 rounded-full border border-slate-300 dark:border-slate-700 shrink-0" />
                    )}
                    <div className="min-w-0">
                      <div className={`text-sm font-medium ${isActive || isDone ? 'text-slate-900 dark:text-white' : 'text-slate-500 dark:text-slate-400'}`}>
                        {step.label}
                      </div>
                      {step.detail && (
                        <div className="text-xs text-slate-500 dark:text-slate-400 truncate">
                          {step.detail}
                        </div>
                      )}
                    </div>
                  </div>
                  <span className="text-xs text-slate-400 dark:text-slate-500 shrink-0">
                    {isDone ? 'Done' : isActive ? 'In progress' : isFailed ? 'Issue' : 'Queued'}
                  </span>
                </div>
              )
            })}
          </div>
        </div>
      </div>
    )
  }

  return (
    <div className="max-w-3xl mx-auto space-y-5">
      {/* Top Bar */}
      <div className="flex items-center justify-between gap-3 flex-wrap">
        <div className="flex items-center gap-3">
          {hasExistingMeetings && onCancel && (
            <button
              type="button"
              onClick={onCancel}
              className="inline-flex items-center gap-1.5 text-sm font-medium text-slate-600 dark:text-slate-300 hover:text-slate-900 dark:hover:text-white transition-colors cursor-pointer"
            >
              <ArrowLeft className="w-4 h-4" />
              <span>All meetings</span>
            </button>
          )}
          {hasExistingMeetings && <span className="text-slate-300 dark:text-slate-700">/</span>}
          <h2 className="text-lg font-semibold text-slate-900 dark:text-white tracking-tight">
            Add a meeting
          </h2>
        </div>

        {onOpenCaptureHub && (
          <button
            type="button"
            onClick={onOpenCaptureHub}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-200 dark:border-[#233048] bg-white dark:bg-[#121826] hover:bg-slate-50 dark:hover:bg-[#182234] text-xs font-medium text-slate-700 dark:text-slate-200 transition-colors cursor-pointer"
          >
            <Radio className="w-3.5 h-3.5 text-slate-500" />
            <span>Automated capture & webhooks</span>
          </button>
        )}
      </div>

      {/* Main Capture Card */}
      <div className="bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] rounded-xl shadow-2xs overflow-hidden">
        {/* Input Method Tabs */}
        <div className="grid grid-cols-1 sm:grid-cols-3 border-b border-slate-200 dark:border-[#233048] bg-slate-50/70 dark:bg-[#0e1420]">
          {[
            {
              id: 'paste_transcript',
              label: 'Paste notes',
              sub: 'Transcript or meeting notes',
              icon: FileText,
            },
            {
              id: 'audio_upload',
              label: 'Upload recording',
              sub: 'MP3, WAV, M4A, or MPEG',
              icon: Mic,
            },
            {
              id: 'google_meet',
              label: 'Google Meet',
              sub: 'Send notetaker to live call',
              icon: Video,
            },
          ].map((tab) => {
            const Icon = tab.icon
            const isActive = activeMode === tab.id
            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => handleModeChange(tab.id)}
                className={`px-4 py-3.5 text-left transition-colors cursor-pointer flex items-center gap-3 border-b-2 sm:border-b-2 ${
                  isActive
                    ? 'bg-white dark:bg-[#121826] border-blue-600 text-slate-900 dark:text-white'
                    : 'border-transparent text-slate-500 dark:text-slate-400 hover:text-slate-800 dark:hover:text-slate-200 hover:bg-white/50 dark:hover:bg-[#121826]/40'
                }`}
              >
                <div className={`w-8 h-8 rounded-lg flex items-center justify-center shrink-0 ${
                  isActive
                    ? 'bg-blue-50 dark:bg-blue-950/60 text-blue-600 dark:text-blue-400'
                    : 'bg-slate-100 dark:bg-[#182234] text-slate-500 dark:text-slate-400'
                }`}>
                  <Icon className="w-4 h-4" />
                </div>
                <div className="min-w-0">
                  <div className="text-sm font-medium truncate">{tab.label}</div>
                  <div className="text-xs text-slate-500 dark:text-slate-400 truncate">{tab.sub}</div>
                </div>
              </button>
            )
          })}
        </div>

        {/* Mode Content Body */}
        <div className="p-5 sm:p-6 space-y-5">
          {/* ── MODE 1: Paste Notes / Transcript ── */}
          {activeMode === 'paste_transcript' && (
            <div className="space-y-3">
              <div className="flex items-center justify-between gap-2 flex-wrap">
                <label className="text-sm font-medium text-slate-800 dark:text-slate-200">
                  Meeting transcript or notes
                </label>
                <div className="flex items-center gap-3">
                  <button
                    type="button"
                    onClick={() => setShowSamples(prev => !prev)}
                    className="text-xs font-medium text-blue-600 dark:text-blue-400 hover:underline cursor-pointer"
                  >
                    {showSamples ? 'Hide sample meetings' : 'Try a sample meeting'}
                  </button>
                  {transcriptText.length > 0 && (
                    <button
                      type="button"
                      onClick={() => {
                        onChange('transcript', '')
                        onChange('conversation_title', '')
                        onChange('contact_name', '')
                      }}
                      className="text-xs text-slate-500 hover:text-slate-800 dark:hover:text-slate-200 cursor-pointer"
                    >
                      Clear
                    </button>
                  )}
                </div>
              </div>

              {showSamples && (
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5 p-3 rounded-lg bg-slate-50 dark:bg-[#0e1420] border border-slate-200 dark:border-[#233048]">
                  {SAMPLE_MEETINGS.map((sc) => (
                    <button
                      key={sc.id}
                      type="button"
                      onClick={() => handleSelectSample(sc)}
                      className="p-2.5 rounded-lg bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] hover:border-blue-400 dark:hover:border-blue-600 text-left transition-colors cursor-pointer"
                    >
                      <div className="text-xs font-semibold text-slate-900 dark:text-white">{sc.title}</div>
                      <div className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5 line-clamp-2">{sc.desc}</div>
                    </button>
                  ))}
                </div>
              )}

              <textarea
                rows={9}
                value={transcriptText}
                onChange={(e) => onChange('transcript', e.target.value)}
                placeholder="Paste your meeting transcript or rough notes here..."
                className="w-full bg-slate-50/70 dark:bg-[#0b0f17] border border-slate-200 dark:border-[#233048] focus:border-blue-500 focus:ring-2 focus:ring-blue-500/15 rounded-lg p-3.5 text-sm text-slate-900 dark:text-slate-100 placeholder-slate-400 focus:outline-none leading-relaxed resize-y"
              />

              <div className="flex items-center justify-between text-xs text-slate-500 dark:text-slate-400">
                <span>Paste speaker notes or dialogue to generate a summary, commitments, and follow-up email.</span>
                <span className="tabular-nums shrink-0 ml-2">{wordCount.toLocaleString()} words</span>
              </div>
            </div>
          )}

          {/* ── MODE 2: Audio Upload ── */}
          {activeMode === 'audio_upload' && (
            <div className="space-y-3">
              <input
                ref={fileInputRef}
                type="file"
                accept=".mp3,.wav,.m4a,.webm,.mpeg,.mpg,.mpga,audio/*,video/mpeg"
                className="hidden"
                onChange={(e) => {
                  if (e.target.files && e.target.files[0]) {
                    handleFileProcess(e.target.files[0])
                  }
                  e.target.value = ''
                }}
              />

              <div className="flex items-center justify-between">
                <label className="text-sm font-medium text-slate-800 dark:text-slate-200">
                  Audio or video recording
                </label>
                <span className="text-xs text-slate-500 dark:text-slate-400">
                  MP3, WAV, M4A, WebM, MPEG up to 50 MB
                </span>
              </div>

              {hasAudio ? (
                <div className="flex items-center justify-between p-4 rounded-lg bg-slate-50 dark:bg-[#0e1420] border border-slate-200 dark:border-[#233048]">
                  <div className="flex items-center gap-3 min-w-0">
                    <div className="w-9 h-9 rounded-lg bg-blue-50 dark:bg-blue-950/60 border border-blue-200 dark:border-blue-800 text-blue-600 dark:text-blue-400 flex items-center justify-center shrink-0">
                      <Mic className="w-4 h-4" />
                    </div>
                    <div className="min-w-0">
                      <div className="text-sm font-medium text-slate-900 dark:text-white truncate">
                        {audioRec.filename}
                      </div>
                      <div className="text-xs text-slate-500 dark:text-slate-400 flex items-center gap-2 mt-0.5">
                        {audioRec.size_bytes && <span>{formatFileSize(audioRec.size_bytes)}</span>}
                        <span className="inline-flex items-center gap-1 text-emerald-600 dark:text-emerald-400 font-medium">
                          <Check className="w-3 h-3" /> Ready to transcribe
                        </span>
                      </div>
                    </div>
                  </div>
                  <div className="flex items-center gap-2 shrink-0">
                    <button
                      type="button"
                      onClick={() => fileInputRef.current?.click()}
                      className="px-2.5 py-1.5 text-xs font-medium text-slate-700 dark:text-slate-200 hover:bg-slate-200/70 dark:hover:bg-[#182234] rounded-md transition-colors cursor-pointer"
                    >
                      Replace
                    </button>
                    <button
                      type="button"
                      onClick={() => onChange('recording', null)}
                      className="p-1.5 text-slate-400 hover:text-rose-600 rounded-md cursor-pointer transition-colors"
                      title="Remove file"
                    >
                      <X className="w-4 h-4" />
                    </button>
                  </div>
                </div>
              ) : (
                <div
                  onDragOver={(e) => { e.preventDefault(); setDragOver(true) }}
                  onDragLeave={() => setDragOver(false)}
                  onDrop={(e) => {
                    e.preventDefault()
                    setDragOver(false)
                    if (e.dataTransfer.files && e.dataTransfer.files[0]) {
                      handleFileProcess(e.dataTransfer.files[0])
                    }
                  }}
                  onClick={() => !isUploading && fileInputRef.current?.click()}
                  className={`p-8 border border-dashed rounded-lg text-center cursor-pointer transition-colors ${
                    dragOver
                      ? 'border-blue-500 bg-blue-50/40 dark:bg-blue-950/20'
                      : 'border-slate-300 dark:border-[#233048] hover:border-slate-400 bg-slate-50/60 dark:bg-[#0e1420]'
                  }`}
                >
                  {isUploading ? (
                    <div className="flex flex-col items-center justify-center gap-2 py-2">
                      <Loader2 className="w-5 h-5 animate-spin text-blue-600" />
                      <span className="text-sm font-medium text-slate-700 dark:text-slate-200">
                        Uploading recording...
                      </span>
                    </div>
                  ) : (
                    <div className="flex flex-col items-center justify-center gap-2 py-2">
                      <div className="w-10 h-10 rounded-lg bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] text-slate-600 dark:text-slate-300 flex items-center justify-center">
                        <Mic className="w-5 h-5" />
                      </div>
                      <div className="text-sm text-slate-700 dark:text-slate-200">
                        <span className="font-semibold text-blue-600 dark:text-blue-400">Choose an audio file</span> or drag and drop it here
                      </div>
                      <div className="text-xs text-slate-500 dark:text-slate-400">
                        Automatic speech transcription and speaker-aware summary
                      </div>
                    </div>
                  )}
                </div>
              )}
            </div>
          )}

          {/* ── MODE 3: Google Meet Notetaker ── */}
          {activeMode === 'google_meet' && (
            <div className="space-y-4">
              <div className="space-y-1.5">
                <label className="text-sm font-medium text-slate-800 dark:text-slate-200 block">
                  Google Meet link
                </label>
                <div className="flex flex-col sm:flex-row items-stretch sm:items-center gap-2.5">
                  <input
                    type="url"
                    value={formData.meet_url || ''}
                    onChange={(e) => onChange('meet_url', e.target.value)}
                    placeholder="https://meet.google.com/abc-defg-hij"
                    className="flex-1 bg-slate-50/70 dark:bg-[#0b0f17] border border-slate-200 dark:border-[#233048] focus:border-blue-500 focus:ring-2 focus:ring-blue-500/15 rounded-lg px-3.5 py-2.5 text-sm text-slate-900 dark:text-white placeholder-slate-400 focus:outline-none"
                  />
                  <button
                    type="button"
                    onClick={handleDispatchBot}
                    disabled={botState.isDispatching || !meetUrlVal}
                    className="px-4 py-2.5 bg-blue-600 hover:bg-blue-700 disabled:opacity-40 text-white font-medium rounded-lg text-sm inline-flex items-center justify-center gap-2 shrink-0 cursor-pointer transition-colors"
                  >
                    {botState.isDispatching ? (
                      <>
                        <Loader2 className="w-4 h-4 animate-spin" />
                        <span>Sending...</span>
                      </>
                    ) : (
                      <>
                        <Video className="w-4 h-4" />
                        <span>Send notetaker</span>
                      </>
                    )}
                  </button>
                </div>
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  SMBFlow Notetaker will join your Google Meet call, record the discussion, and build your summary once you hang up.
                </p>
              </div>

              {/* Active Notetaker Status */}
              {botState.botId && (
                <div className={`p-4 rounded-lg border text-sm space-y-2.5 ${
                  botState.status === 'completed'
                    ? 'bg-emerald-50/60 dark:bg-emerald-950/30 border-emerald-200 dark:border-emerald-800'
                    : botState.status === 'failed'
                    ? 'bg-rose-50/60 dark:bg-rose-950/30 border-rose-200 dark:border-rose-800'
                    : 'bg-blue-50/50 dark:bg-blue-950/30 border-blue-200 dark:border-blue-800'
                }`}>
                  <div className="flex items-center justify-between gap-2 flex-wrap">
                    <div className="flex items-center gap-2 font-medium text-slate-900 dark:text-white">
                      {botState.status === 'completed' ? (
                        <CheckCircle2 className="w-4 h-4 text-emerald-600" />
                      ) : botState.status === 'failed' ? (
                        <AlertCircle className="w-4 h-4 text-rose-600" />
                      ) : (
                        <Loader2 className="w-4 h-4 text-blue-600 animate-spin" />
                      )}
                      <span>
                        {botState.status === 'completed'
                          ? 'Meeting captured and ready'
                          : botState.status === 'in_call' || botState.status === 'bot_joined'
                          ? 'Notetaker is in your meeting'
                          : botState.status === 'recording_processing' || botState.status === 'processing_transcript'
                          ? 'Processing recording'
                          : botState.status === 'failed'
                          ? 'Capture unsuccessful'
                          : 'Waiting to be admitted'}
                      </span>
                    </div>

                    {botState.status !== 'completed' && botState.status !== 'failed' && (
                      <button
                        type="button"
                        onClick={handleRefreshBotStatus}
                        className="inline-flex items-center gap-1.5 px-2.5 py-1 text-xs font-medium bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] rounded-md text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-[#182234] cursor-pointer"
                      >
                        <RefreshCw className="w-3 h-3" />
                        <span>Refresh status</span>
                      </button>
                    )}
                  </div>

                  <p className="text-xs text-slate-600 dark:text-slate-300 leading-relaxed">
                    {botState.message}
                  </p>
                </div>
              )}

              {/* Simple 3-step explanation */}
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 pt-1">
                <div className="p-3 rounded-lg bg-slate-50 dark:bg-[#0e1420] border border-slate-200/80 dark:border-[#1e293b]">
                  <div className="text-xs font-semibold text-slate-800 dark:text-slate-200">1. Send notetaker</div>
                  <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">Paste your meeting link and click Send notetaker.</p>
                </div>
                <div className="p-3 rounded-lg bg-slate-50 dark:bg-[#0e1420] border border-slate-200/80 dark:border-[#1e293b]">
                  <div className="text-xs font-semibold text-slate-800 dark:text-slate-200">2. Admit in Google Meet</div>
                  <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">Click Admit when SMBFlow Notetaker asks to join.</p>
                </div>
                <div className="p-3 rounded-lg bg-slate-50 dark:bg-[#0e1420] border border-slate-200/80 dark:border-[#1e293b]">
                  <div className="text-xs font-semibold text-slate-800 dark:text-slate-200">3. Review outcomes</div>
                  <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">Summary, tasks, and email draft appear after you leave.</p>
                </div>
              </div>
            </div>
          )}

          {/* Optional Meeting Details Accordion */}
          <div className="border border-slate-200 dark:border-[#233048] rounded-lg overflow-hidden">
            <button
              type="button"
              onClick={() => setShowDetails(prev => !prev)}
              className="w-full flex items-center justify-between px-3.5 py-2.5 text-xs font-medium text-slate-700 dark:text-slate-300 bg-slate-50/70 dark:bg-[#0e1420] hover:bg-slate-100/80 dark:hover:bg-[#151d2e] transition-colors cursor-pointer"
            >
              <span>Meeting details (optional title, participants, date)</span>
              <ChevronDown className={`w-4 h-4 text-slate-400 transition-transform ${showDetails ? 'rotate-180' : ''}`} />
            </button>

            {showDetails && (
              <div className="p-4 grid grid-cols-1 sm:grid-cols-2 gap-3.5 border-t border-slate-200 dark:border-[#233048] bg-white dark:bg-[#121826]">
                <div>
                  <label className="text-xs font-medium text-slate-700 dark:text-slate-300 block mb-1">
                    Meeting title
                  </label>
                  <input
                    type="text"
                    value={formData.conversation_title || ''}
                    onChange={(e) => onChange('conversation_title', e.target.value)}
                    placeholder="e.g. Q4 Roadmap & Pricing Sync"
                    className="w-full bg-slate-50/70 dark:bg-[#0b0f17] border border-slate-200 dark:border-[#233048] rounded-lg px-3 py-2 text-xs text-slate-900 dark:text-white focus:outline-none focus:border-blue-500"
                  />
                </div>

                <div>
                  <label className="text-xs font-medium text-slate-700 dark:text-slate-300 block mb-1">
                    Primary participant or contact
                  </label>
                  <input
                    type="text"
                    value={formData.contact_name || ''}
                    onChange={(e) => onChange('contact_name', e.target.value)}
                    placeholder="e.g. Sarah Jenkins"
                    className="w-full bg-slate-50/70 dark:bg-[#0b0f17] border border-slate-200 dark:border-[#233048] rounded-lg px-3 py-2 text-xs text-slate-900 dark:text-white focus:outline-none focus:border-blue-500"
                  />
                </div>

                <div>
                  <label className="text-xs font-medium text-slate-700 dark:text-slate-300 block mb-1">
                    Meeting date
                  </label>
                  <input
                    type="date"
                    value={formData.conversation_date || new Date().toISOString().split('T')[0]}
                    onChange={(e) => onChange('conversation_date', e.target.value)}
                    className="w-full bg-slate-50/70 dark:bg-[#0b0f17] border border-slate-200 dark:border-[#233048] rounded-lg px-3 py-2 text-xs text-slate-900 dark:text-white focus:outline-none focus:border-blue-500"
                  />
                </div>

                <div>
                  <label className="text-xs font-medium text-slate-700 dark:text-slate-300 block mb-1">
                    Meeting format
                  </label>
                  <select
                    value={formData.conversation_type || 'Online Meeting'}
                    onChange={(e) => onChange('conversation_type', e.target.value)}
                    className="w-full bg-slate-50/70 dark:bg-[#0b0f17] border border-slate-200 dark:border-[#233048] rounded-lg px-3 py-2 text-xs text-slate-900 dark:text-white focus:outline-none focus:border-blue-500 cursor-pointer"
                  >
                    <option value="Online Meeting">Online Meeting</option>
                    <option value="Phone Call">Phone Call</option>
                    <option value="In-Person Meeting">In-Person Meeting</option>
                  </select>
                </div>

                {activeMode === 'audio_upload' && (
                  <div className="sm:col-span-2">
                    <label className="text-xs font-medium text-slate-700 dark:text-slate-300 block mb-1">
                      Spoken language
                    </label>
                    <select
                      value={formData.language || 'Auto Detect'}
                      onChange={(e) => onChange('language', e.target.value)}
                      className="w-full sm:w-1/2 bg-slate-50/70 dark:bg-[#0b0f17] border border-slate-200 dark:border-[#233048] rounded-lg px-3 py-2 text-xs text-slate-900 dark:text-white focus:outline-none focus:border-blue-500 cursor-pointer"
                    >
                      <option value="Auto Detect">Auto Detect</option>
                      <option value="English">English</option>
                      <option value="Spanish">Spanish</option>
                    </select>
                  </div>
                )}
              </div>
            )}
          </div>

          {/* Inline Error */}
          {errorMsg && (
            <div className="flex items-center justify-between gap-2 p-3 rounded-lg bg-rose-50 dark:bg-rose-950/40 border border-rose-200 dark:border-rose-900 text-xs text-rose-700 dark:text-rose-300">
              <div className="flex items-center gap-2 min-w-0">
                <AlertCircle className="w-4 h-4 shrink-0" />
                <span>{errorMsg}</span>
              </div>
              <button
                type="button"
                onClick={() => setErrorMsg('')}
                className="p-1 hover:bg-rose-100 dark:hover:bg-rose-900/40 rounded cursor-pointer shrink-0"
                title="Dismiss"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            </div>
          )}

          {/* Footer Action Bar */}
          <div className="pt-3 border-t border-slate-100 dark:border-[#1e293b] flex items-center justify-between gap-3 flex-wrap">
            <div className="text-xs text-slate-500 dark:text-slate-400">
              {isFormValid
                ? activeMode === 'google_meet'
                  ? 'Ready to send notetaker to your call'
                  : 'Ready to generate summary, commitments, and follow-up draft'
                : activeMode === 'google_meet'
                ? 'Enter a Google Meet link above'
                : activeMode === 'audio_upload'
                ? 'Upload an audio file to continue'
                : 'Paste at least a few lines of meeting notes'}
            </div>

            <div className="flex items-center gap-2">
              {onReset && (transcriptText || hasAudio || meetUrlVal) && (
                <button
                  type="button"
                  onClick={onReset}
                  className="px-3 py-2 text-xs font-medium text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-[#182234] rounded-lg transition-colors cursor-pointer"
                >
                  Reset
                </button>
              )}
              <button
                type="button"
                onClick={() => (activeMode === 'google_meet' ? handleDispatchBot() : onSubmit())}
                disabled={!isFormValid || synthesizing || botState.isDispatching}
                className="px-4 py-2 bg-blue-600 hover:bg-blue-700 disabled:opacity-40 disabled:cursor-not-allowed text-white rounded-lg text-sm font-medium transition-colors cursor-pointer inline-flex items-center gap-2"
              >
                <span>
                  {activeMode === 'google_meet' ? 'Send notetaker' : 'Summarize meeting'}
                </span>
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}
