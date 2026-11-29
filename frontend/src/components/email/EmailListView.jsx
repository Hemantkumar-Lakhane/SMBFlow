import React from 'react'
import {
  Mail,
  Flame,
  Sparkles,
  Check,
  X,
  Archive,
  CornerDownRight,
  ExternalLink,
  ChevronRight,
  Search,
} from 'lucide-react'

export default function EmailListView({
  emails = [],
  selectedEmailId,
  onSelectEmail,
  filterTab = 'all', // 'all' | 'priority' | 'unread'
  onFilterChange,
  searchQuery = '',
  onSearchChange,
  onArchive,
  onMarkRead,
}) {
  return (
    <div className="flex flex-col h-full bg-white dark:bg-[#121826] border-r border-slate-200 dark:border-[#233048]">
      {/* Header: Title & Total Count */}
      <div className="p-4 border-b border-slate-200 dark:border-[#233048]">
        <div className="flex items-center justify-between mb-3">
          <div>
            <h3 className="text-base font-bold text-slate-900 dark:text-white">Inbox</h3>
            <p className="text-[11px] text-slate-400 font-mono">
              {emails.length} email{emails.length === 1 ? '' : 's'}
            </p>
          </div>
        </div>

        {/* Quick Filter Tabs: All | Priority | Unread */}
        <div className="flex items-center gap-1 p-1 bg-slate-100 dark:bg-[#0b0f17] rounded-xl mb-3">
          {[
            { id: 'all', label: 'All' },
            { id: 'priority', label: 'Priority' },
            { id: 'unread', label: 'Unread' },
          ].map(tab => (
            <button
              key={tab.id}
              type="button"
              onClick={() => onFilterChange?.(tab.id)}
              className={`flex-1 py-1.5 rounded-lg text-xs font-semibold text-center transition-all cursor-pointer ${
                filterTab === tab.id
                  ? 'bg-blue-600 text-white shadow-2xs font-bold'
                  : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white'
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
            placeholder="Search sender, subject..."
            className="w-full pl-8 pr-3 py-1.5 rounded-xl bg-slate-50 dark:bg-[#182234] border border-slate-200 dark:border-[#233048] text-xs text-slate-900 dark:text-white placeholder:text-slate-400 focus:outline-hidden"
          />
        </div>
      </div>

      {/* Email Item Feed */}
      <div className="flex-1 overflow-y-auto divide-y divide-slate-100 dark:divide-[#1e2a3f]">
        {emails.length === 0 ? (
          <div className="p-8 text-center text-slate-400">
            <Mail className="w-8 h-8 mx-auto mb-2 opacity-40" />
            <p className="text-xs">No emails in this view</p>
          </div>
        ) : (
          emails.map((email) => {
            const isSelected = selectedEmailId === email.id
            const isHighPriority = email.priority === 'urgent' || email.priority === 'high'

            return (
              <div
                key={email.id}
                onClick={() => onSelectEmail?.(email)}
                className={`p-3.5 transition-colors cursor-pointer relative group flex items-start gap-3 ${
                  isSelected
                    ? 'bg-blue-50/60 dark:bg-[#182438] border-l-3 border-blue-600'
                    : 'hover:bg-slate-50 dark:hover:bg-[#151c2a]'
                }`}
              >
                {/* Avatar / Logo */}
                <div
                  className={`w-9 h-9 rounded-xl ${
                    email.avatarBg || 'bg-blue-600'
                  } text-white flex items-center justify-center font-bold text-xs shrink-0 shadow-2xs`}
                >
                  {email.senderName?.split(' ').map(n => n[0]).join('').slice(0, 2).toUpperCase() || 'EM'}
                </div>

                <div className="flex-1 min-w-0">
                  <div className="flex items-center justify-between gap-1 mb-0.5">
                    <span className="text-xs font-bold text-slate-900 dark:text-white truncate">
                      {email.senderName}
                    </span>
                    <span className="text-[10px] text-slate-400 font-mono shrink-0">
                      {email.receivedAt}
                    </span>
                  </div>

                  <div className="text-xs font-medium text-slate-700 dark:text-slate-300 truncate mb-1">
                    {email.subject}
                  </div>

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

                    <span className="inline-flex items-center gap-1 text-[10px] text-indigo-600 dark:text-indigo-400 font-semibold">
                      <Sparkles className="w-2.5 h-2.5" />
                      <span>AI Triaged</span>
                    </span>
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
