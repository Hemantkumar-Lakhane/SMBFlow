import React, { useState, useEffect } from 'react'
import { X, Send, Copy, CheckCheck, Mail, Bookmark, CheckCircle2, AlertTriangle, ArrowLeft, Sparkles, RefreshCw } from 'lucide-react'

export default function EmailDraftModal({
  email,
  isOpen = true,
  onClose,
  onSaveDraft,
  onSendEmail,
  onApproveAndStage,
  saving = false,
  sending = false,
}) {
  if (!isOpen || !email) return null

  const getFallbackDraft = (e) => {
    if (e.draftReply && e.draftReply.trim().length > 5) return e.draftReply
    const name = e.senderName?.split(' ')[0] || 'there'
    return `Hi ${name},\n\nThank you for reaching out regarding "${e.subject || 'your inquiry'}". I have reviewed the details and am following up on this thread.\n\nBest regards,\nTraffic`
  }

  const [draftText, setDraftText] = useState(() => getFallbackDraft(email))
  const [copied, setCopied] = useState(false)
  const [savedSuccess, setSavedSuccess] = useState(false)
  const [sentSuccess, setSentSuccess] = useState(false)
  const [confirmingSend, setConfirmingSend] = useState(false)
  const [errorMessage, setErrorMessage] = useState('')

  useEffect(() => {
    if (email) {
      setDraftText(getFallbackDraft(email))
    }
  }, [email])

  const handleRegenerate = () => {
    const name = email.senderName?.split(' ')[0] || 'there'
    setDraftText(`Hi ${name},\n\nThanks for reaching out regarding "${email.subject}". I've carefully reviewed your message and will proceed with the necessary next steps shortly.\n\nBest regards,\nTraffic`)
  }

  const handleCopy = () => {
    navigator.clipboard.writeText(draftText)
    setCopied(true)
    setTimeout(() => setCopied(false), 2000)
  }

  const handleSaveToGmail = async () => {
    if (onSaveDraft) {
      setErrorMessage('')
      const res = await onSaveDraft(email.id, draftText)
      if (res?.success) {
        setSavedSuccess(true)
        setTimeout(() => {
          setSavedSuccess(false)
          onClose()
        }, 1500)
      } else {
        setErrorMessage(res?.error || 'Failed to save draft to Gmail. Please ensure Gmail is connected.')
      }
    }
  }

  const handleConfirmSend = async () => {
    if (onSendEmail) {
      setErrorMessage('')
      const res = await onSendEmail(email.id, draftText)
      if (res?.success) {
        setSentSuccess(true)
        setTimeout(() => {
          setSentSuccess(false)
          setConfirmingSend(false)
          onClose()
        }, 1500)
      } else {
        setErrorMessage(res?.error || 'Failed to send email via Gmail.')
      }
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-950/60 backdrop-blur-xs animate-in fade-in">
      <div className="relative w-full max-w-2xl bg-white dark:bg-[#151c2a] border border-slate-200 dark:border-[#233048] rounded-3xl shadow-2xl overflow-hidden flex flex-col max-h-[90vh]">
        {/* Header */}
        <div className="p-5 border-b border-slate-200 dark:border-[#233048] flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-2xl bg-blue-50 dark:bg-blue-950/60 border border-blue-200 dark:border-blue-800 text-blue-600 dark:text-blue-400 flex items-center justify-center font-bold text-sm shadow-xs shrink-0">
              <Mail className="w-5 h-5 text-blue-600 dark:text-blue-400" />
            </div>
            <div>
              <h3 className="text-sm font-bold text-slate-900 dark:text-white leading-tight">
                Review & Edit Suggested Reply
              </h3>
              <p className="text-[11px] text-slate-400 font-mono">
                Replying to: {email.senderName} ({email.senderEmail})
              </p>
            </div>
          </div>

          <button
            type="button"
            onClick={onClose}
            className="w-8 h-8 rounded-full hover:bg-slate-100 dark:hover:bg-[#182234] text-slate-400 hover:text-slate-600 dark:hover:text-slate-200 flex items-center justify-center cursor-pointer transition-colors"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Content */}
        <div className="p-6 overflow-y-auto space-y-4">
          <div className="p-3 rounded-xl bg-slate-50 dark:bg-[#0b0f17] border border-slate-200/80 dark:border-[#1e2a3f] text-xs space-y-1">
            <div className="font-semibold text-slate-700 dark:text-slate-300">
              Subject: Re: {email.subject}
            </div>
            <div className="text-[11px] text-slate-400 font-mono">
              To: {email.senderEmail}
            </div>
          </div>

          {!confirmingSend ? (
            <div>
              <div className="flex items-center justify-between mb-1.5">
                <label className="text-xs font-bold text-slate-700 dark:text-slate-300">
                  Email Response Draft
                </label>
                <div className="flex items-center gap-3">
                  <button
                    type="button"
                    onClick={handleRegenerate}
                    className="text-xs text-indigo-600 dark:text-indigo-400 hover:underline flex items-center gap-1 font-semibold cursor-pointer"
                  >
                    <Sparkles className="w-3.5 h-3.5" />
                    <span>AI Rewrite</span>
                  </button>
                  <button
                    type="button"
                    onClick={handleCopy}
                    className="text-xs text-blue-600 dark:text-blue-400 hover:underline flex items-center gap-1 font-semibold cursor-pointer"
                  >
                    {copied ? <CheckCheck className="w-3.5 h-3.5 text-emerald-500" /> : <Copy className="w-3.5 h-3.5" />}
                    <span>{copied ? 'Copied' : 'Copy Text'}</span>
                  </button>
                </div>
              </div>

              <textarea
                rows={8}
                value={draftText}
                onChange={(e) => setDraftText(e.target.value)}
                placeholder="Compose your reply..."
                className="w-full p-3.5 rounded-2xl bg-white dark:bg-[#0f172a] border border-slate-200 dark:border-[#233048] focus:border-blue-500 dark:focus:border-blue-400 text-xs sm:text-sm text-slate-900 dark:text-white leading-relaxed resize-none focus:outline-none focus:ring-1 focus:ring-blue-500"
              />
            </div>
          ) : (
            <div className="p-5 rounded-2xl bg-amber-50 dark:bg-amber-950/30 border border-amber-200 dark:border-amber-800 space-y-3 animate-in fade-in">
              <div className="flex items-center gap-2.5 text-amber-800 dark:text-amber-200 font-bold text-sm">
                <AlertTriangle className="w-5 h-5 text-amber-600 shrink-0" />
                <span>Confirm Sending Email</span>
              </div>
              <p className="text-xs text-amber-700 dark:text-amber-300 leading-relaxed">
                You are about to send this email response directly to <strong className="font-semibold text-slate-900 dark:text-white">{email.senderEmail}</strong> via your connected Gmail inbox.
              </p>
              <div className="p-3 rounded-xl bg-white dark:bg-[#0f172a] border border-amber-200 dark:border-amber-900/60 text-xs text-slate-800 dark:text-slate-200 max-h-36 overflow-y-auto whitespace-pre-line leading-relaxed font-sans">
                {draftText}
              </div>
              <p className="text-[11px] text-amber-600 dark:text-amber-400 font-medium">
                Please verify the message. Once confirmed, this action cannot be undone.
              </p>
            </div>
          )}

          {savedSuccess && (
            <div className="p-3 bg-emerald-50 dark:bg-emerald-950/40 border border-emerald-200 dark:border-emerald-800 text-xs font-semibold text-emerald-700 dark:text-emerald-300 rounded-xl flex items-center gap-2">
              <CheckCircle2 className="w-4 h-4 text-emerald-500 shrink-0" />
              <span>Draft saved successfully to your Gmail drafts folder!</span>
            </div>
          )}

          {sentSuccess && (
            <div className="p-3 bg-emerald-50 dark:bg-emerald-950/40 border border-emerald-200 dark:border-emerald-800 text-xs font-semibold text-emerald-700 dark:text-emerald-300 rounded-xl flex items-center gap-2">
              <CheckCircle2 className="w-4 h-4 text-emerald-500 shrink-0" />
              <span>Email successfully sent to {email.senderEmail}!</span>
            </div>
          )}

          {errorMessage && (
            <div className="p-3 bg-rose-50 dark:bg-rose-950/40 border border-rose-200 dark:border-rose-800 text-xs font-semibold text-rose-700 dark:text-rose-300 rounded-xl flex items-center gap-2">
              <AlertTriangle className="w-4 h-4 text-rose-500 shrink-0" />
              <span>{errorMessage}</span>
            </div>
          )}
        </div>

        {/* Footer */}
        <div className="p-4 border-t border-slate-200 dark:border-[#233048] flex items-center justify-between gap-3 bg-slate-50/50 dark:bg-[#131c2c] flex-wrap">
          <span className="text-[11px] text-slate-400">
            Strict human approval: No email is sent without your explicit confirmation.
          </span>

          <div className="flex items-center gap-2">
            {!confirmingSend ? (
              <>
                <button
                  type="button"
                  onClick={onClose}
                  className="px-4 py-2 rounded-xl text-xs font-semibold text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-[#182234] cursor-pointer"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  disabled={saving}
                  onClick={handleSaveToGmail}
                  className="px-4 py-2 rounded-xl bg-slate-100 hover:bg-slate-200 dark:bg-[#182234] dark:hover:bg-[#233048] border border-slate-200 dark:border-[#233048] text-xs font-semibold text-slate-700 dark:text-slate-200 flex items-center gap-1.5 cursor-pointer transition-all"
                >
                  <Bookmark className="w-3.5 h-3.5 text-blue-500" />
                  <span>{saving ? 'Saving...' : 'Save to Gmail Drafts'}</span>
                </button>
                <button
                  type="button"
                  onClick={() => setConfirmingSend(true)}
                  className="px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-bold shadow-xs flex items-center gap-1.5 cursor-pointer transition-all"
                >
                  <Send className="w-3.5 h-3.5" />
                  <span>Send Email</span>
                </button>
                <button
                  type="button"
                  onClick={() => {
                    onApproveAndStage?.(email.id, draftText)
                    onClose()
                  }}
                  className="px-4 py-2 rounded-xl bg-blue-600 hover:bg-blue-500 text-white text-xs font-bold shadow-xs flex items-center gap-1.5 cursor-pointer transition-all"
                >
                  <CheckCircle2 className="w-3.5 h-3.5" />
                  <span>Approve & Stage</span>
                </button>
              </>
            ) : (
              <>
                <button
                  type="button"
                  onClick={() => setConfirmingSend(false)}
                  className="px-4 py-2 rounded-xl text-xs font-semibold text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-[#182234] cursor-pointer flex items-center gap-1"
                >
                  <ArrowLeft className="w-3.5 h-3.5" />
                  <span>Back to Edit</span>
                </button>
                <button
                  type="button"
                  disabled={sending}
                  onClick={handleConfirmSend}
                  className="px-4 py-2 rounded-xl bg-red-600 hover:bg-red-500 text-white text-xs font-bold shadow-xs flex items-center gap-1.5 cursor-pointer transition-all"
                >
                  <Send className="w-3.5 h-3.5" />
                  <span>{sending ? 'Sending...' : 'Confirm & Send Email Now'}</span>
                </button>
              </>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
