import React, { useState } from 'react'

export function getDomainFromEmail(email = '') {
  if (!email || typeof email !== 'string') return ''
  const clean = email.toLowerCase().trim()
  const atIdx = clean.lastIndexOf('@')
  if (atIdx === -1) return ''
  let domain = clean.slice(atIdx + 1).replace(/[>\])]/g, '').trim()
  
  if (domain.includes('redditmail') || domain.includes('reddit')) return 'reddit.com'
  if (domain.includes('google')) return 'google.com'
  if (domain.includes('linkedin')) return 'linkedin.com'
  if (domain.includes('github')) return 'github.com'
  if (domain.includes('supabase')) return 'supabase.com'
  if (domain.includes('flipkart')) return 'flipkart.com'
  if (domain.includes('amazon')) return 'amazon.com'
  if (domain.includes('grammarly')) return 'grammarly.com'
  if (domain.includes('tcs')) return 'tcs.com'
  if (domain.includes('unstop')) return 'unstop.com'
  if (domain.includes('instagram')) return 'instagram.com'
  return domain
}

export function getSenderInitials(name = '', fallback = 'EM') {
  if (!name || typeof name !== 'string') return fallback
  const cleaned = name.replace(/[<>"']/g, '').trim()
  const parts = cleaned.split(/\s+/).filter(Boolean)
  if (parts.length === 0) return fallback
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase()
  return (parts[0][0] + parts[1][0]).toUpperCase()
}

export default function SenderAvatar({
  email,
  size = 'w-11 h-11',
  rounded = 'rounded-2xl',
  className = '',
}) {
  const [imgError, setImgError] = useState(false)

  const senderName = email?.senderName || email?.from || 'Sender'
  const senderEmail = email?.senderEmail || email?.from || ''
  const domain = email?.senderDomain || getDomainFromEmail(senderEmail)
  
  const avatarUrl = !imgError && domain
    ? `https://www.google.com/s2/favicons?domain=${domain}&sz=128`
    : null

  const initials = getSenderInitials(senderName, (email?.company || 'EM').slice(0, 2))
  const bgClass = email?.avatarBg || 'bg-blue-600'

  if (avatarUrl && !imgError) {
    return (
      <div
        className={`${size} ${rounded} bg-white dark:bg-[#182234] border border-slate-200/90 dark:border-slate-700/80 p-1.5 flex items-center justify-center shrink-0 shadow-2xs overflow-hidden transition-transform ${className}`}
        title={`${senderName} (${domain})`}
      >
        <img
          src={avatarUrl}
          alt={senderName}
          className="w-full h-full object-contain"
          onError={() => setImgError(true)}
          loading="lazy"
        />
      </div>
    )
  }

  return (
    <div
      className={`${size} ${rounded} ${bgClass} text-white flex items-center justify-center font-bold text-xs shrink-0 shadow-2xs border border-white/20 select-none ${className}`}
      title={senderName}
    >
      {initials}
    </div>
  )
}
