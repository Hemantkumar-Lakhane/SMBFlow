import React from 'react'
import { HelpCircle, ExternalLink, Hash, CheckCircle2, AlertCircle } from 'lucide-react'

export function cleanEmailBody(rawText = '') {
  if (!rawText || typeof rawText !== 'string') return ''

  // 1. Clean long tracking query params from URLs
  let text = rawText.replace(/https?:\/\/[^\s]+/g, (url) => {
    if (
      url.includes('trkEmail') ||
      url.includes('textfooterglimmer') ||
      url.includes('lipi=') ||
      url.includes('midToken') ||
      url.includes('trk=') ||
      url.includes('utm_source')
    ) {
      try {
        const u = new URL(url)
        return `${u.origin}${u.pathname}`
      } catch {
        return url.split('?')[0]
      }
    }
    return url
  })

  // Strip zero-width and invisible unicode spacers
  text = text.replace(/[\u034f\u00a0\u200b\u200c\u200d\ufeff]+/g, ' ')

  // 2. Filter out raw tracking strings and footer junk lines
  const lines = text.split('\n')
  const filtered = []

  for (const line of lines) {
    const trimmed = line.trim()
    if (!trimmed) {
      filtered.push('')
      continue
    }

    const lower = trimmed.toLowerCase()
    // Skip tracking tokens or footer noise
    if (
      lower.includes('textfooterglimmer') ||
      lower.includes('trkemail=') ||
      lower.includes('to manage your email preferences') ||
      lower.includes('click here to unsubscribe') ||
      lower.includes('unsubscribe') ||
      lower.includes('preferences | help') ||
      lower.includes('© 2026 linkedin') ||
      lower.includes('© 2025 linkedin') ||
      lower.includes('reddit, inc. 548 market st') ||
      lower.includes('this email was sent to')
    ) {
      continue
    }

    filtered.push(trimmed)
  }

  // Join and collapse 3+ empty lines
  return filtered.join('\n').replace(/\n{3,}/g, '\n\n').trim()
}

export default function StructuredEmailMessage({
  body = '',
  expanded = false,
  className = '',
}) {
  const cleaned = cleanEmailBody(body)
  if (!cleaned) {
    return <span className="text-slate-400 italic text-xs">No email preview content available.</span>
  }

  const lines = cleaned.split('\n').filter(Boolean)

  // Identify distinct sections: questions, URLs, regular statements
  const questions = []
  const contentLines = []
  const links = []

  for (const line of lines) {
    const trimmed = line.trim()
    // URL line
    if (trimmed.startsWith('http://') || trimmed.startsWith('https://')) {
      links.push(trimmed)
    } else if (trimmed.includes('View messages:') || trimmed.includes('Read more:')) {
      const parts = trimmed.split(/(https?:\/\/[^\s]+)/)
      for (const p of parts) {
        if (p.startsWith('http')) links.push(p.trim())
        else if (p.trim()) contentLines.push(p.trim())
      }
    } else if (trimmed.endsWith('?') || (trimmed.includes('?') && trimmed.length < 60)) {
      questions.push(trimmed)
    } else {
      contentLines.push(trimmed)
    }
  }

  // Highlight keywords helper
  const renderHighlightedText = (text) => {
    // Highlight metrics, currency, batch numbers, key terms
    const regex = /(\b\d+k\b|\b\d{4}\s*batch\b|\b₹[\d,]+|\$[\d,]+|\b\d+\s*lakhs?\b|\b\d+(\.\d+)?\s*%\b|\bcgpa\b|\bstipend\b|\bboards\b|\bplaced\b|\bconfirmed\b|\bhigh\s*priority\b)/gi
    const parts = text.split(regex)

    return parts.map((part, i) => {
      if (!part) return null
      if (regex.test(part)) {
        return (
          <span
            key={i}
            className="px-1.5 py-0.5 rounded-md bg-blue-100/80 dark:bg-blue-900/40 text-blue-800 dark:text-blue-300 font-semibold text-[11px] mx-0.5 border border-blue-200/60 dark:border-blue-800/60"
          >
            {part}
          </span>
        )
      }
      return part
    })
  }

  return (
    <div className={`space-y-2.5 font-sans ${expanded ? 'max-h-72 overflow-y-auto pr-1' : ''} ${className}`}>
      {/* ── Main Message Content ── */}
      {contentLines.length > 0 && (
        <div className={`space-y-1.5 text-xs text-slate-800 dark:text-slate-200 leading-relaxed ${!expanded ? 'line-clamp-3' : ''}`}>
          {contentLines.map((line, idx) => (
            <p key={idx} className="leading-relaxed">
              {renderHighlightedText(line)}
            </p>
          ))}
        </div>
      )}

      {/* ── Key Questions / Queries Highlight Block ── */}
      {questions.length > 0 && (
        <div className="pt-1 space-y-1.5">
          <div className="flex items-center gap-1.5 text-[11px] font-bold text-slate-500 dark:text-slate-400 uppercase tracking-wider">
            <HelpCircle className="w-3.5 h-3.5 text-indigo-500" />
            <span>Key Questions Raised:</span>
          </div>
          <div className="flex flex-wrap gap-1.5">
            {questions.map((q, idx) => (
              <div
                key={idx}
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-xl bg-indigo-50 dark:bg-indigo-950/40 border border-indigo-200/80 dark:border-indigo-800/60 text-indigo-700 dark:text-indigo-300 text-xs font-semibold shadow-2xs"
              >
                <span className="w-1.5 h-1.5 rounded-full bg-indigo-500" />
                <span>{q}</span>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* ── Extracted Clean Links ── */}
      {links.length > 0 && (
        <div className="pt-1 flex flex-wrap gap-2">
          {links.map((link, idx) => {
            let label = 'Open Link'
            try {
              const u = new URL(link)
              label = `Open on ${u.hostname.replace('www.', '')}`
            } catch {
              label = 'Open Link'
            }
            return (
              <a
                key={idx}
                href={link}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-slate-100 hover:bg-slate-200 dark:bg-[#182234] dark:hover:bg-[#233048] border border-slate-200 dark:border-[#233048] text-[11px] font-semibold text-blue-600 dark:text-blue-400 transition-colors"
              >
                <span>{label}</span>
                <ExternalLink className="w-3 h-3" />
              </a>
            )
          })}
        </div>
      )}
    </div>
  )
}
