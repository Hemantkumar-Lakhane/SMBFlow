import React from 'react'
import SenderAvatar from './SenderAvatar'
import {
  Mail,
  Flame,
  Check,
  X,
  Archive,
  Search,
  SlidersHorizontal,
  LayoutGrid,
  Star,
  Folder,
  Tag,
  Users,
  Calendar,
  ShoppingBag,
} from 'lucide-react'

function getCategoryPill(category, subject = '') {
  const text = `${category || ''} ${subject || ''}`.toLowerCase()
  if (text.includes('order') || text.includes('transaction') || text.includes('receipt') || text.includes('shoe')) {
    return { label: 'Order', icon: ShoppingBag, color: 'text-blue-600 dark:text-blue-400 bg-blue-50 dark:bg-blue-950/40' }
  }
  if (text.includes('community') || text.includes('reddit') || text.includes('forum')) {
    return { label: 'Community', icon: Users, color: 'text-orange-600 dark:text-orange-400 bg-orange-50 dark:bg-orange-950/40' }
  }
  if (text.includes('social') || text.includes('linkedin') || text.includes('instagram')) {
    return { label: 'Social', icon: Tag, color: 'text-sky-600 dark:text-sky-400 bg-sky-50 dark:bg-sky-950/40' }
  }
  if (text.includes('event') || text.includes('unstop') || text.includes('hackathon') || text.includes('webinar')) {
    return { label: 'Event', icon: Calendar, color: 'text-purple-600 dark:text-purple-400 bg-purple-50 dark:bg-purple-950/40' }
  }
  return { label: 'General', icon: Folder, color: 'text-slate-600 dark:text-slate-400 bg-slate-100 dark:bg-[#182234]' }
}

export default function EmailListView({
  emails = [],
  allEmailsCount = 0,
  priorityCount = 0,
  unreadCount = 0,
  selectedEmailId,
  onSelectEmail,
  filterTab = 'all', // 'all' | 'priority' | 'unread'
  onFilterChange,
  searchQuery = '',
  onSearchChange,
  onPrioritize,
}) {
  const totalCount = allEmailsCount || emails.length

  return (
    <div className="flex flex-col h-full min-h-0 overflow-hidden bg-white dark:bg-[#101726]">
      {/* Header: Title & Total Count + Action Icons */}
      <div className="p-3.5 border-b border-slate-200 dark:border-[#233048] shrink-0">
        <div className="flex items-center justify-between mb-2.5">
          <div>
            <h3 className="text-sm font-bold text-slate-900 dark:text-white">Inbox</h3>
            <p className="text-[11px] text-slate-400 font-mono">
              {totalCount} emails • {priorityCount} high priority
            </p>
          </div>
          <div className="flex items-center gap-1 text-slate-400">
            <button
              type="button"
              className="p-1.5 rounded-lg hover:bg-slate-100 dark:hover:bg-[#182234] transition-colors cursor-pointer"
              title="Filter"
            >
              <SlidersHorizontal className="w-3.5 h-3.5" />
            </button>
            <button
              type="button"
              className="p-1.5 rounded-lg hover:bg-slate-100 dark:hover:bg-[#182234] transition-colors cursor-pointer"
              title="Layout"
            >
              <LayoutGrid className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>

        {/* Quick Filter Pills: All (10) | Priority (1) | Unread (7) */}
        <div className="flex items-center gap-1.5 mb-2.5">
          {[
            { id: 'all', label: `All (${totalCount})` },
            { id: 'priority', label: `Priority (${priorityCount})` },
            { id: 'unread', label: `Unread (${unreadCount})` },
          ].map((tab) => (
            <button
              key={tab.id}
              type="button"
              onClick={() => onFilterChange?.(tab.id)}
              className={`px-2.5 py-1 rounded-xl text-xs font-semibold text-center transition-all cursor-pointer ${
                filterTab === tab.id
                  ? 'bg-blue-600 text-white shadow-2xs font-bold'
                  : 'bg-slate-100 dark:bg-[#182234] text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white'
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>

        {/* Search Input */}
        <div className="relative">
          <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
          <input
            type="text"
            value={searchQuery}
            onChange={(e) => onSearchChange?.(e.target.value)}
            placeholder="Search in inbox..."
            className="w-full pl-8 pr-3 py-1.5 rounded-xl bg-slate-50 dark:bg-[#182234] border border-slate-200 dark:border-[#233048] text-xs text-slate-900 dark:text-white placeholder:text-slate-400 focus:outline-hidden"
          />
        </div>
      </div>

      {/* Email Item Feed — Displays ~4-6 emails at a time with smooth internal scrollbar */}
      <div className="flex-1 min-h-0 overflow-y-auto divide-y divide-slate-100 dark:divide-[#1a2333] overscroll-contain">
        {emails.length === 0 ? (
          <div className="p-8 text-center text-slate-400">
            <Mail className="w-8 h-8 mx-auto mb-2 opacity-40" />
            <p className="text-xs">No emails in this view</p>
          </div>
        ) : (
          emails.map((email) => {
            const isSelected = selectedEmailId === email.id
            const isHighPriority = email.priority === 'urgent' || email.priority === 'high'
            const categoryPill = getCategoryPill(email.category, email.subject)

            return (
              <div
                key={email.id}
                onClick={() => onSelectEmail?.(email)}
                className={`p-3.5 transition-all cursor-pointer relative group flex items-start gap-3 ${
                  isSelected
                    ? 'bg-blue-50/70 dark:bg-[#162238] border-l-4 border-blue-600'
                    : 'hover:bg-slate-50 dark:hover:bg-[#141b2b]'
                }`}
              >
                {/* Avatar / Logo */}
                <SenderAvatar email={email} size="w-10 h-10" rounded="rounded-2xl" />

                <div className="flex-1 min-w-0">
                  <div className="flex items-center justify-between gap-1 mb-0.5">
                    <span className="text-xs font-bold text-slate-900 dark:text-white truncate">
                      {email.senderName || 'Sender'}
                    </span>
                    <span className="text-[10px] text-slate-400 font-mono shrink-0">
                      {email.receivedAt?.includes(',') ? email.receivedAt.split(',').pop()?.trim() : email.receivedAt || '10:51 AM'}
                    </span>
                  </div>

                  <div className="text-xs font-medium text-slate-700 dark:text-slate-300 truncate mb-1.5">
                    {email.subject}
                  </div>

                  <div className="flex items-center justify-between">
                    <div className="flex items-center gap-1.5 flex-wrap">
                      <span
                        className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-bold border ${
                          isHighPriority
                            ? 'bg-rose-50 dark:bg-rose-950/80 text-rose-700 dark:text-rose-300 border-rose-200 dark:border-rose-900'
                            : 'bg-amber-50 dark:bg-amber-950/80 text-amber-700 dark:text-amber-300 border-amber-200 dark:border-amber-900'
                        }`}
                      >
                        <Flame className="w-2.5 h-2.5 fill-current" />
                        <span>{isHighPriority ? 'High' : 'Medium'}</span>
                      </span>

                      <span className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-medium ${categoryPill.color}`}>
                        <categoryPill.icon className="w-2.5 h-2.5" />
                        <span>{categoryPill.label}</span>
                      </span>
                    </div>

                    {/* Star Icon Toggle */}
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation()
                        onPrioritize?.(email)
                      }}
                      className={`p-1 rounded-md transition-colors cursor-pointer ${
                        isHighPriority
                          ? 'text-amber-500 fill-amber-500'
                          : 'text-slate-300 dark:text-slate-600 hover:text-amber-500'
                      }`}
                      title={isHighPriority ? 'Unstar email' : 'Star as priority'}
                    >
                      <Star className={`w-3.5 h-3.5 ${isHighPriority ? 'fill-amber-500 text-amber-500' : ''}`} />
                    </button>
                  </div>
                </div>
              </div>
            )
          })
        )}
      </div>
    </div>
  )
}
