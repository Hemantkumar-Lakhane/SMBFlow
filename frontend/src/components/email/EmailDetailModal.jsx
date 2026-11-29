import React from 'react'
import { X, Mail, Clock, ShieldCheck, Flame, ExternalLink, ArrowRight, CornerDownRight } from 'lucide-react'

export default function EmailDetailModal({ email, isOpen, onClose, onDraftReply }) {
  if (!isOpen || !email) return null

  const isHighPriority = email.priority === 'urgent' || email.priority === 'high'

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-950/60 backdrop-blur-xs animate-in fade-in">
      <div className="relative w-full max-w-2xl bg-white dark:bg-[#151c2a] border border-slate-200 dark:border-[#233048] rounded-3xl shadow-2xl overflow-hidden flex flex-col max-h-[90vh]">
        {/* Modal Header */}
        <div className="p-5 border-b border-slate-200 dark:border-[#233048] flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className={`w-10 h-10 rounded-2xl ${email.avatarBg || 'bg-blue-600'} text-white flex items-center justify-center font-bold text-sm shadow-xs shrink-0`}>
              {email.senderName?.split(' ').map(n => n[0]).join('').slice(0, 2).toUpperCase() || 'EM'}
            </div>
            <div>
              <h3 className="text-sm font-bold text-slate-900 dark:text-white leading-tight">
                {email.senderName || 'Sender'}
              </h3>
              <p className="text-[11px] text-slate-400 font-mono">
                {email.senderEmail} • {email.receivedAt}
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <span
              className={`inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-xs font-bold border ${
                isHighPriority
                  ? 'bg-rose-50 dark:bg-rose-950 text-rose-700 dark:text-rose-300 border-rose-200 dark:border-rose-800'
                  : 'bg-blue-50 dark:bg-blue-950 text-blue-700 dark:text-blue-300 border-blue-200 dark:border-blue-800'
              }`}
            >
              <Flame className="w-3 h-3 fill-current" />
              <span>{isHighPriority ? 'High Priority' : 'Normal'}</span>
            </span>

            <button
              type="button"
              onClick={onClose}
              className="w-8 h-8 rounded-full hover:bg-slate-100 dark:hover:bg-[#182234] text-slate-400 hover:text-slate-600 dark:hover:text-slate-200 flex items-center justify-center cursor-pointer transition-colors"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>

        {/* Modal Body */}
        <div className="p-6 overflow-y-auto space-y-4">
          <div>
            <h2 className="text-base sm:text-lg font-bold text-slate-900 dark:text-white leading-snug">
              {email.subject}
            </h2>
            <div className="flex items-center gap-2 mt-1 text-[11px] text-slate-400 font-mono">
              <span>Origin: {email.data_origin || 'Gmail API'}</span>
              <span>• Message ID: {email.id}</span>
            </div>
          </div>

          {/* AI Key Insight Banner */}
          {email.keyInsight && (
            <div className="p-3.5 rounded-2xl bg-indigo-50/70 dark:bg-[#192238] border border-indigo-100 dark:border-indigo-900/50 text-xs text-slate-700 dark:text-slate-300">
              <span className="font-bold text-indigo-700 dark:text-indigo-400 block mb-1">AI Summary & Action Insight:</span>
              <p>{email.keyInsight}</p>
            </div>
          )}

          {/* Full Original Email Body */}
          <div className="p-4 rounded-2xl bg-slate-50 dark:bg-[#0b0f17] border border-slate-200 dark:border-[#1e2a3f] text-xs text-slate-800 dark:text-slate-200 leading-relaxed font-sans whitespace-pre-line select-text">
            {email.body || '(Empty email message body)'}
          </div>
        </div>

        {/* Modal Footer */}
        <div className="p-4 border-t border-slate-200 dark:border-[#233048] flex items-center justify-between gap-3 bg-slate-50/50 dark:bg-[#131c2c]">
          <span className="text-[11px] text-slate-400">
            Press <kbd className="px-1.5 py-0.5 rounded bg-slate-200 dark:bg-slate-700 text-slate-700 dark:text-slate-300 font-mono text-[10px]">Esc</kbd> to close
          </span>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2 rounded-xl text-xs font-semibold text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-[#182234] cursor-pointer"
            >
              Close
            </button>
            <button
              type="button"
              onClick={() => {
                onClose()
                onDraftReply?.(email)
              }}
              className="px-4 py-2 rounded-xl bg-blue-600 hover:bg-blue-500 text-white text-xs font-bold shadow-xs flex items-center gap-1.5 cursor-pointer"
            >
              <CornerDownRight className="w-3.5 h-3.5" />
              <span>Reply with AI</span>
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}
