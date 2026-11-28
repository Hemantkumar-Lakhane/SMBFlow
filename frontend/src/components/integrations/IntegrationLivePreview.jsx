/**
 * Native Read-Only Live Previews for Connected Integrations
 * Renders tool-authentic read views (Gmail Inbox, YouTube Studio Analytics,
 * Google Calendar Agenda, Google Sheets Grid, Drive Files, CRM, Stripe, etc.)
 * inside the Integration modal without altering any external account state.
 */
import React, { useState } from 'react'
import {
  Calendar, Video, ExternalLink, CheckCircle2,
  Eye, ThumbsUp, MessageCircle, FolderOpen, HardDrive, Cpu, BarChart3, Table2
} from 'lucide-react'
import ToolLogo from '../common/ToolLogo'

// Note: No external icon spam — keep only clean functional UI controls.

function MetricStrip({ metrics = [] }) {
  if (!metrics || metrics.length === 0) return null
  return (
    <div className="grid grid-cols-2 sm:grid-cols-3 gap-2.5">
      {metrics.map((m, idx) => (
        <div
          key={idx}
          className="px-3 py-2.5 rounded-xl bg-[#faf8f5] dark:bg-[#0f141f] border border-[#e6dfd5] dark:border-[#233048]"
        >
          <div className="text-[10px] font-medium uppercase tracking-wider text-stone-500 dark:text-slate-400">
            {m.label}
          </div>
          <div className="text-sm font-bold text-stone-900 dark:text-white mt-0.5 truncate">
            {m.value ?? '—'}
          </div>
        </div>
      ))}
    </div>
  )
}

function GmailPreview({ preview, externalUrl }) {
  const emails = preview.items || []
  const [selectedIdx, setSelectedIdx] = useState(0)
  const active = emails[selectedIdx]

  return (
    <div className="rounded-xl border border-[#e6dfd5] dark:border-[#233048] bg-white dark:bg-[#11151d] overflow-hidden">
      {/* Gmail Inbox Top Bar */}
      <div className="px-3.5 py-2.5 bg-[#faf8f5] dark:bg-[#161b26] border-b border-[#e6dfd5] dark:border-[#233048] flex items-center justify-between gap-2">
        <div className="flex items-center gap-2 min-w-0">
          <ToolLogo name="gmail" className="w-4 h-4 shrink-0" />
          <span className="text-xs font-semibold text-stone-900 dark:text-white">Inbox</span>
          {preview.account?.email && (
            <span className="text-[11px] text-stone-500 dark:text-slate-400 truncate">
              · {preview.account.email}
            </span>
          )}
        </div>
        <span className="text-[10px] font-medium px-2 py-0.5 rounded-full bg-red-500/10 text-red-700 dark:text-red-300 border border-red-200/70 dark:border-red-900/40 shrink-0">
          {emails.length} recent emails
        </span>
      </div>

      {emails.length === 0 ? (
        <div className="p-6 text-center text-xs text-stone-500 dark:text-slate-400">
          Inbox is reachable and verified — no recent inbox threads found.
        </div>
      ) : (
        <div className="divide-y divide-stone-100 dark:divide-white/5">
          {emails.map((mail, idx) => {
            const isSelected = selectedIdx === idx
            const initials = (mail.from_name || mail.from_email || '?')
              .replace(/[^a-zA-Z0-9 ]/g, '')
              .trim()
              .slice(0, 2)
              .toUpperCase() || '?'

            return (
              <div
                key={mail.id || idx}
                onClick={() => setSelectedIdx(idx)}
                className={`px-3.5 py-2.5 cursor-pointer transition-colors ${
                  isSelected
                    ? 'bg-amber-50/70 dark:bg-amber-950/20'
                    : 'hover:bg-stone-50 dark:hover:bg-white/5'
                }`}
              >
                <div className="flex items-start justify-between gap-3">
                  <div className="flex items-start gap-2.5 min-w-0">
                    <div className="w-7 h-7 rounded-full bg-stone-200 dark:bg-[#233048] text-stone-700 dark:text-slate-200 text-[10px] font-bold flex items-center justify-center shrink-0 mt-0.5">
                      {initials}
                    </div>
                    <div className="min-w-0">
                      <div className="flex items-center gap-1.5">
                        {mail.unread && (
                          <span className="w-1.5 h-1.5 rounded-full bg-blue-600 shrink-0" title="Unread" />
                        )}
                        <span className={`text-xs truncate ${mail.unread ? 'font-bold text-stone-950 dark:text-white' : 'font-semibold text-stone-800 dark:text-slate-200'}`}>
                          {mail.from_name || mail.from_email}
                        </span>
                      </div>
                      <div className={`text-xs truncate ${mail.unread ? 'font-semibold text-stone-900 dark:text-white' : 'text-stone-700 dark:text-slate-300'}`}>
                        {mail.subject}
                      </div>
                      <div className="text-[11px] text-stone-500 dark:text-slate-400 truncate mt-0.5">
                        {mail.snippet}
                      </div>
                    </div>
                  </div>
                  <span className="text-[10px] text-stone-400 dark:text-slate-500 shrink-0 whitespace-nowrap">
                    {mail.date}
                  </span>
                </div>
              </div>
            )
          })}
        </div>
      )}

      {/* Selected Email Reader Pane */}
      {active && (
        <div className="p-3.5 bg-[#faf8f5] dark:bg-[#0b0f17] border-t border-[#e6dfd5] dark:border-[#233048] space-y-2">
          <div className="flex items-start justify-between gap-3">
            <div className="min-w-0">
              <div className="text-xs font-bold text-stone-900 dark:text-white">
                {active.subject}
              </div>
              <div className="text-[11px] text-stone-500 dark:text-slate-400 mt-0.5">
                From: <span className="font-medium text-stone-700 dark:text-slate-200">{active.from_name}</span>
                {active.from_email ? ` <${active.from_email}>` : ''} · {active.date}
              </div>
            </div>
            <a
              href={active.url || externalUrl || 'https://mail.google.com'}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-white dark:bg-[#161b26] border border-[#e6dfd5] dark:border-[#233048] text-[11px] font-medium text-stone-700 dark:text-slate-200 hover:border-amber-400 shrink-0"
            >
              <span>Open in Gmail</span>
              <ExternalLink className="w-3 h-3" />
            </a>
          </div>
          <div className="p-3 rounded-lg bg-white dark:bg-[#121826] border border-[#e6dfd5] dark:border-[#233048] text-[11px] text-stone-700 dark:text-slate-300 leading-relaxed whitespace-pre-wrap max-h-36 overflow-y-auto">
            {active.body || active.snippet || 'Empty body preview.'}
          </div>
        </div>
      )}
    </div>
  )
}

function YouTubePreview({ preview }) {
  const ch = preview.account || {}
  const analytics = preview.analytics || {}
  const videos = preview.items || []
  const daily = analytics.daily || []
  const maxViews = Math.max(1, ...daily.map((d) => d.views || 0))

  return (
    <div className="space-y-3">
      {!ch.id && (
        <div className="p-3 rounded-xl border border-amber-200 dark:border-amber-800/50 bg-amber-50/70 dark:bg-amber-950/25 text-xs text-amber-900 dark:text-amber-200">
          YouTube OAuth is active, but this Google account has no YouTube channel created yet. Create a channel in YouTube Studio or sign in with the Google account that owns your channel to see live channel analytics and uploads.
        </div>
      )}

      {/* YouTube Channel Card */}
      <div className="p-3.5 rounded-xl border border-[#e6dfd5] dark:border-[#233048] bg-[#faf8f5] dark:bg-[#0f141f] flex items-center justify-between gap-3">
        <div className="flex items-center gap-3 min-w-0">
          {ch.avatar ? (
            <img src={ch.avatar} alt={ch.title} className="w-11 h-11 rounded-full object-cover border border-[#e6dfd5] dark:border-[#233048] shrink-0" />
          ) : (
            <div className="w-11 h-11 rounded-full bg-red-500/10 flex items-center justify-center shrink-0">
              <ToolLogo name="youtube" className="w-6 h-6" />
            </div>
          )}
          <div className="min-w-0">
            <div className="text-sm font-bold text-stone-900 dark:text-white truncate">
              {ch.title || 'YouTube Channel'}
            </div>
            <div className="text-[11px] text-stone-500 dark:text-slate-400 truncate">
              {ch.handle ? `${ch.handle} · ` : ''}{ch.subscribers || '0'} subscribers · {ch.video_count || '0'} videos
            </div>
          </div>
        </div>
        <a
          href="https://studio.youtube.com"
          target="_blank"
          rel="noopener noreferrer"
          className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-white dark:bg-[#161b26] border border-[#e6dfd5] dark:border-[#233048] text-[11px] font-medium text-stone-700 dark:text-slate-200 hover:border-red-400 shrink-0"
        >
          <span>YouTube Studio</span>
          <ExternalLink className="w-3 h-3" />
        </a>
      </div>

      {/* KPI Metrics */}
      <MetricStrip metrics={preview.metrics} />

      {/* 14-day Daily Analytics Bars (when yt-analytics.readonly granted) */}
      {analytics.available && daily.length > 0 && (
        <div className="p-3.5 rounded-xl border border-[#e6dfd5] dark:border-[#233048] bg-white dark:bg-[#11151d] space-y-2">
          <div className="flex items-center justify-between text-[11px]">
            <span className="font-semibold text-stone-800 dark:text-slate-200 flex items-center gap-1.5">
              <BarChart3 className="w-3.5 h-3.5 text-red-500" />
              <span>Daily Channel Views (Last {daily.length}d)</span>
            </span>
            <span className="text-stone-400 dark:text-slate-500">Avg view duration: {analytics.avg_view_sec}</span>
          </div>
          <div className="flex items-end gap-1.5 h-16 pt-2">
            {daily.map((d, idx) => (
              <div key={idx} className="flex-1 flex flex-col items-center gap-1 group" title={`${d.day}: ${d.views} views`}>
                <div className="w-full flex items-end justify-center h-11">
                  <div
                    className="w-full rounded-t bg-red-500/80 dark:bg-red-500/70 transition-all"
                    style={{ height: `${Math.max(8, Math.round(((d.views || 0) / maxViews) * 100))}%` }}
                  />
                </div>
                <span className="text-[9px] text-stone-400 truncate">{d.day.slice(3)}</span>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Recent Videos */}
      <div className="rounded-xl border border-[#e6dfd5] dark:border-[#233048] bg-white dark:bg-[#11151d] overflow-hidden">
        <div className="px-3.5 py-2 bg-[#faf8f5] dark:bg-[#161b26] border-b border-[#e6dfd5] dark:border-[#233048] text-[11px] font-semibold text-stone-700 dark:text-slate-300">
          Latest Channel Uploads ({videos.length})
        </div>
        {videos.length === 0 ? (
          <div className="p-4 text-xs text-stone-500 dark:text-slate-400">
            No uploaded videos found on this channel yet.
          </div>
        ) : (
          <div className="divide-y divide-stone-100 dark:divide-white/5">
            {videos.map((v) => (
              <a
                key={v.id}
                href={v.url}
                target="_blank"
                rel="noopener noreferrer"
                className="flex items-center gap-3 p-3 hover:bg-stone-50 dark:hover:bg-white/5 transition-colors"
              >
                {v.thumbnail && (
                  <img src={v.thumbnail} alt={v.title} className="w-20 h-11 rounded-md object-cover border border-stone-200 dark:border-white/10 shrink-0" />
                )}
                <div className="min-w-0 flex-1">
                  <div className="text-xs font-semibold text-stone-900 dark:text-white truncate">{v.title}</div>
                  <div className="flex items-center gap-3 text-[11px] text-stone-500 dark:text-slate-400 mt-1">
                    <span className="inline-flex items-center gap-1"><Eye className="w-3 h-3" /> {v.views}</span>
                    <span className="inline-flex items-center gap-1"><ThumbsUp className="w-3 h-3" /> {v.likes}</span>
                    <span className="inline-flex items-center gap-1"><MessageCircle className="w-3 h-3" /> {v.comments}</span>
                    <span className="ml-auto text-[10px] text-stone-400">{v.published}</span>
                  </div>
                </div>
              </a>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}

function AnalyticsPreview({ preview }) {
  const metrics = preview.metrics || []
  const items = preview.items || []

  return (
    <div className="space-y-3">
      {items.length === 0 && (
        <div className="p-3.5 rounded-xl border border-amber-200 dark:border-amber-800/50 bg-amber-50/70 dark:bg-amber-950/25 text-xs text-amber-900 dark:text-amber-200 space-y-1.5">
          <div className="font-semibold flex items-center gap-1.5">
            <BarChart3 className="w-3.5 h-3.5 text-amber-600 dark:text-amber-400" />
            <span>Google Analytics 4 Authorized</span>
          </div>
          <p className="text-[11px] leading-relaxed text-amber-800 dark:text-amber-300">
            OAuth is connected and verified. No GA4 properties were found under this Google account. Create a property in Google Analytics or add this account to an existing property to view live traffic metrics.
          </p>
          <div className="pt-0.5">
            <a
              href="https://analytics.google.com"
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1 text-[11px] font-semibold text-amber-700 dark:text-amber-300 hover:underline"
            >
              <span>Open Google Analytics</span>
              <ExternalLink className="w-3 h-3" />
            </a>
          </div>
        </div>
      )}

      <MetricStrip metrics={metrics} />

      {items.length > 0 && (
        <div className="rounded-xl border border-[#e6dfd5] dark:border-[#233048] bg-white dark:bg-[#11151d] overflow-hidden">
          <div className="px-3.5 py-2 bg-[#faf8f5] dark:bg-[#161b26] border-b border-[#e6dfd5] dark:border-[#233048] flex items-center justify-between">
            <span className="text-xs font-semibold text-stone-900 dark:text-white flex items-center gap-1.5">
              <BarChart3 className="w-3.5 h-3.5 text-amber-600 dark:text-amber-400" />
              <span>GA4 Properties ({items.length})</span>
            </span>
            <span className="text-[10px] text-stone-400">Google Analytics 4</span>
          </div>
          <div className="divide-y divide-stone-100 dark:divide-white/5">
            {items.map((prop, idx) => (
              <div key={idx} className="px-3.5 py-2.5 flex items-center justify-between gap-2 text-xs">
                <div className="min-w-0">
                  <div className="font-semibold text-stone-900 dark:text-white truncate">
                    {prop.name || prop.title || 'GA4 Property'}
                  </div>
                  <div className="text-[11px] text-stone-500 dark:text-slate-400 truncate">
                    {prop.account ? `Account: ${prop.account}` : 'Google Analytics'}
                  </div>
                </div>
                <div className="flex items-center gap-2 shrink-0">
                  {prop.property_id && (
                    <span className="px-2 py-0.5 rounded-md font-mono text-[10px] bg-stone-100 dark:bg-[#182234] text-stone-600 dark:text-slate-300">
                      {prop.property_id.replace('properties/', 'ID: ')}
                    </span>
                  )}
                  <a
                    href="https://analytics.google.com"
                    target="_blank"
                    rel="noopener noreferrer"
                    className="p-1 rounded text-stone-400 hover:text-stone-700 dark:hover:text-white"
                  >
                    <ExternalLink className="w-3.5 h-3.5" />
                  </a>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}

function CalendarPreview({ preview }) {
  const events = preview.items || []
  return (
    <div className="space-y-3">
      <MetricStrip metrics={preview.metrics} />
      <div className="rounded-xl border border-[#e6dfd5] dark:border-[#233048] bg-white dark:bg-[#11151d] overflow-hidden">
        <div className="px-3.5 py-2.5 bg-[#faf8f5] dark:bg-[#161b26] border-b border-[#e6dfd5] dark:border-[#233048] flex items-center justify-between">
          <span className="text-xs font-semibold text-stone-900 dark:text-white flex items-center gap-2">
            <Calendar className="w-3.5 h-3.5 text-blue-600 dark:text-blue-400" />
            <span>Upcoming Agenda</span>
          </span>
          <a href="https://calendar.google.com" target="_blank" rel="noopener noreferrer" className="text-[11px] font-medium text-blue-600 dark:text-blue-400 hover:underline flex items-center gap-1">
            <span>Open Calendar</span>
            <ExternalLink className="w-3 h-3" />
          </a>
        </div>
        {events.length === 0 ? (
          <div className="p-5 text-center text-xs text-stone-500 dark:text-slate-400">
            No upcoming events scheduled on Primary Calendar.
          </div>
        ) : (
          <div className="divide-y divide-stone-100 dark:divide-white/5">
            {events.map((ev, idx) => (
              <div key={ev.id || idx} className="p-3 flex items-center justify-between gap-3">
                <div className="flex items-center gap-3 min-w-0">
                  <div className="w-10 h-10 rounded-xl bg-blue-50 dark:bg-blue-950/50 border border-blue-200/70 dark:border-blue-800/50 flex flex-col items-center justify-center shrink-0">
                    <span className="text-[9px] font-bold text-blue-600 dark:text-blue-400 leading-none">{ev.month || 'CAL'}</span>
                    <span className="text-sm font-extrabold text-stone-900 dark:text-white leading-tight">{ev.day}</span>
                  </div>
                  <div className="min-w-0">
                    <div className="text-xs font-semibold text-stone-900 dark:text-white truncate">{ev.title}</div>
                    <div className="text-[11px] text-stone-500 dark:text-slate-400 flex items-center gap-2 mt-0.5 truncate">
                      <span>{ev.time_range}</span>
                      {ev.attendees_count > 0 && <span>· {ev.attendees_count} guest(s)</span>}
                      {ev.location && <span className="truncate">· {ev.location}</span>}
                    </div>
                  </div>
                </div>
                <div className="flex items-center gap-1.5 shrink-0">
                  {ev.meet_link && (
                    <a
                      href={ev.meet_link}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="px-2.5 py-1 rounded-lg bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 border border-emerald-200 dark:border-emerald-800/50 text-[11px] font-semibold hover:bg-emerald-500/20"
                    >
                      Join Meet
                    </a>
                  )}
                  <a href={ev.url} target="_blank" rel="noopener noreferrer" className="p-1.5 text-stone-400 hover:text-stone-700 dark:hover:text-white">
                    <ExternalLink className="w-3.5 h-3.5" />
                  </a>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}

function DriveFamilyPreview({ preview, viewType }) {
  const files = preview.items || []
  const table = preview.table
  const excerpt = preview.excerpt
  const acct = preview.account || {}

  return (
    <div className="space-y-3">
      <MetricStrip metrics={preview.metrics} />

      {/* Google Drive Storage Bar */}
      {acct.storage_pct != null && (
        <div className="p-3 rounded-xl bg-[#faf8f5] dark:bg-[#0f141f] border border-[#e6dfd5] dark:border-[#233048] space-y-1.5">
          <div className="flex items-center justify-between text-[11px]">
            <span className="font-medium text-stone-700 dark:text-slate-300 flex items-center gap-1.5">
              <HardDrive className="w-3.5 h-3.5 text-amber-600 dark:text-amber-400" />
              <span>Google Drive Storage</span>
            </span>
            <span className="text-stone-500 dark:text-slate-400 font-mono">
              {acct.storage_used} of {acct.storage_limit} ({acct.storage_pct}%)
            </span>
          </div>
          <div className="h-1.5 rounded-full bg-stone-200 dark:bg-[#1c2538] overflow-hidden">
            <div className="h-full bg-amber-500 rounded-full" style={{ width: `${Math.min(100, Math.max(2, acct.storage_pct))}%` }} />
          </div>
        </div>
      )}

      {/* Live Google Sheets Grid */}
      {viewType === 'sheets' && table && table.rows && table.rows.length > 0 && (
        <div className="rounded-xl border border-[#e6dfd5] dark:border-[#233048] bg-white dark:bg-[#11151d] overflow-hidden">
          <div className="px-3.5 py-2 bg-[#faf8f5] dark:bg-[#161b26] border-b border-[#e6dfd5] dark:border-[#233048] flex items-center justify-between gap-2">
            <span className="text-xs font-semibold text-stone-900 dark:text-white truncate flex items-center gap-1.5">
              <Table2 className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-400" />
              <span>{table.title}</span>
            </span>
            <div className="flex items-center gap-1 overflow-x-auto">
              {(table.tabs || []).map((t) => (
                <span
                  key={t}
                  className={`px-2 py-0.5 rounded text-[10px] font-medium ${
                    t === table.active_tab
                      ? 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 border border-emerald-200 dark:border-emerald-800/50'
                      : 'text-stone-500 dark:text-slate-400'
                  }`}
                >
                  {t}
                </span>
              ))}
            </div>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-[11px] border-collapse">
              <tbody>
                {table.rows.map((row, rIdx) => (
                  <tr
                    key={rIdx}
                    className={
                      rIdx === 0
                        ? 'bg-stone-100/80 dark:bg-[#182234] font-semibold text-stone-800 dark:text-slate-100'
                        : 'border-t border-stone-100 dark:border-white/5 text-stone-700 dark:text-slate-300'
                    }
                  >
                    <td className="px-2 py-1.5 w-7 text-center text-[10px] text-stone-400 border-r border-stone-200/70 dark:border-white/10 font-mono">
                      {rIdx + 1}
                    </td>
                    {row.map((cell, cIdx) => (
                      <td key={cIdx} className="px-2.5 py-1.5 border-r border-stone-100 dark:border-white/5 truncate max-w-[140px]">
                        {cell || '—'}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Google Docs Excerpt */}
      {excerpt && (
        <div className="p-3 rounded-xl border border-[#e6dfd5] dark:border-[#233048] bg-[#faf8f5] dark:bg-[#0f141f] space-y-1">
          <div className="text-[10px] font-semibold uppercase tracking-wider text-stone-500 dark:text-slate-400">
            {viewType === 'forms' ? 'Latest Form Description' : 'Latest Document Excerpt'}
          </div>
          <p className="text-xs text-stone-700 dark:text-slate-300 leading-relaxed">{excerpt}</p>
        </div>
      )}

      {/* Recent Files List */}
      <div className="rounded-xl border border-[#e6dfd5] dark:border-[#233048] bg-white dark:bg-[#11151d] overflow-hidden">
        <div className="px-3.5 py-2 bg-[#faf8f5] dark:bg-[#161b26] border-b border-[#e6dfd5] dark:border-[#233048] text-[11px] font-semibold text-stone-700 dark:text-slate-300">
          Recent Files ({files.length})
        </div>
        {files.length === 0 ? (
          <div className="p-4 text-xs text-stone-500 dark:text-slate-400">No files returned for this view.</div>
        ) : (
          <div className="divide-y divide-stone-100 dark:divide-white/5">
            {files.map((f, idx) => (
              <a
                key={f.id || idx}
                href={f.url}
                target="_blank"
                rel="noopener noreferrer"
                className="px-3.5 py-2.5 flex items-center justify-between gap-3 hover:bg-stone-50 dark:hover:bg-white/5 transition-colors"
              >
                <div className="flex items-center gap-2.5 min-w-0">
                  <FolderOpen className="w-4 h-4 text-amber-600 dark:text-amber-400 shrink-0" />
                  <div className="min-w-0">
                    <div className="text-xs font-medium text-stone-900 dark:text-white truncate">{f.name}</div>
                    <div className="text-[10px] text-stone-500 dark:text-slate-400 flex items-center gap-2">
                      <span>{f.kind}</span>
                      {f.meta_badge && <span className="text-amber-700 dark:text-amber-300 font-medium">· {f.meta_badge}</span>}
                      {f.size && <span>· {f.size}</span>}
                      {f.owner && <span>· {f.owner}</span>}
                    </div>
                  </div>
                </div>
                <div className="flex items-center gap-2 shrink-0">
                  <span className="text-[10px] text-stone-400 font-mono">{f.modified}</span>
                  <ExternalLink className="w-3 h-3 text-stone-400" />
                </div>
              </a>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}

function WorkspacePreview({ preview }) {
  const apps = preview.items || []
  return (
    <div className="space-y-3">
      <MetricStrip metrics={preview.metrics} />
      <div className="rounded-xl border border-[#e6dfd5] dark:border-[#233048] bg-white dark:bg-[#11151d] overflow-hidden">
        <div className="px-3.5 py-2.5 bg-[#faf8f5] dark:bg-[#161b26] border-b border-[#e6dfd5] dark:border-[#233048] flex items-center justify-between">
          <span className="text-xs font-semibold text-stone-900 dark:text-white">
            Authorized Workspace Apps
          </span>
          {preview.account?.email && (
            <span className="text-[11px] text-stone-500 dark:text-slate-400">{preview.account.email}</span>
          )}
        </div>
        <div className="p-3 grid grid-cols-2 sm:grid-cols-5 gap-2">
          {apps.map((a) => (
            <div
              key={a.tool_name}
              className={`p-2.5 rounded-xl border flex flex-col items-center text-center gap-1.5 ${
                a.connected
                  ? 'bg-emerald-50/50 dark:bg-emerald-950/20 border-emerald-200/70 dark:border-emerald-800/40'
                  : 'bg-stone-50 dark:bg-[#161b26] border-[#e6dfd5] dark:border-[#233048] opacity-60'
              }`}
            >
              <ToolLogo name={a.tool_name} className="w-5 h-5" />
              <span className="text-[10px] font-semibold text-stone-800 dark:text-slate-200 leading-tight truncate w-full">
                {a.display_name.replace('Google ', '')}
              </span>
              <span className={`text-[9px] font-semibold ${a.connected ? 'text-emerald-600 dark:text-emerald-400' : 'text-stone-400'}`}>
                {a.connected ? 'Active' : 'Missing'}
              </span>
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}

function TasksContactsMeetPreview({ preview, viewType }) {
  const items = preview.items || []
  return (
    <div className="space-y-3">
      <MetricStrip metrics={preview.metrics} />
      <div className="rounded-xl border border-[#e6dfd5] dark:border-[#233048] bg-white dark:bg-[#11151d] overflow-hidden divide-y divide-stone-100 dark:divide-white/5">
        {items.length === 0 ? (
          <div className="p-5 text-center text-xs text-stone-500 dark:text-slate-400">
            Connected and verified — no recent items found.
          </div>
        ) : items.map((item, idx) => (
          <div key={idx} className="px-3.5 py-2.5 flex items-center justify-between gap-3">
            {viewType === 'tasks' && (
              <>
                <div className="flex items-start gap-2.5 min-w-0">
                  <CheckCircle2 className={`w-4 h-4 mt-0.5 shrink-0 ${item.completed ? 'text-emerald-500' : 'text-stone-300 dark:text-slate-600'}`} />
                  <div className="min-w-0">
                    <div className={`text-xs font-medium ${item.completed ? 'line-through text-stone-400' : 'text-stone-900 dark:text-white'}`}>
                      {item.title}
                    </div>
                    {item.notes && <div className="text-[11px] text-stone-500 dark:text-slate-400 truncate">{item.notes}</div>}
                  </div>
                </div>
                {item.due && <span className="text-[10px] font-mono text-stone-400 shrink-0">{item.due}</span>}
              </>
            )}
            {viewType === 'contacts' && (
              <>
                <div className="flex items-center gap-2.5 min-w-0">
                  <div className="w-7 h-7 rounded-full bg-blue-500/10 text-blue-600 dark:text-blue-400 text-[10px] font-bold flex items-center justify-center shrink-0">
                    {(item.name || '?').slice(0, 2).toUpperCase()}
                  </div>
                  <div className="min-w-0">
                    <div className="text-xs font-semibold text-stone-900 dark:text-white truncate">{item.name}</div>
                    <div className="text-[11px] text-stone-500 dark:text-slate-400 truncate">
                      {[item.email, item.organization, item.phone].filter(Boolean).join(' · ') || 'Contact'}
                    </div>
                  </div>
                </div>
              </>
            )}
            {viewType === 'meet' && (
              <>
                <div className="flex items-center gap-2.5 min-w-0">
                  <Video className="w-4 h-4 text-emerald-500 shrink-0" />
                  <div className="min-w-0">
                    <div className="text-xs font-semibold text-stone-900 dark:text-white truncate">{item.title}</div>
                    <div className="text-[11px] text-stone-500 dark:text-slate-400 truncate">{item.meta || 'Google Meet'}</div>
                  </div>
                </div>
                {item.url && (
                  <a href={item.url} target="_blank" rel="noopener noreferrer" className="px-2.5 py-1 rounded-lg bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 text-[11px] font-semibold shrink-0">
                    Join Meet
                  </a>
                )}
              </>
            )}
          </div>
        ))}
      </div>
    </div>
  )
}

function BusinessAndModelPreview({ preview, viewType }) {
  const items = preview.items || []
  const extraItems = preview.secondary_items || []
  const [hubspotTab, setHubspotTab] = useState('contacts')

  if (viewType === 'models') {
    return (
      <div className="space-y-3">
        <MetricStrip metrics={preview.metrics} />
        <div className="p-3 rounded-xl border border-[#e6dfd5] dark:border-[#233048] bg-white dark:bg-[#11151d] space-y-2">
          <div className="text-[11px] font-semibold text-stone-700 dark:text-slate-300 flex items-center gap-1.5">
            <Cpu className="w-3.5 h-3.5 text-amber-600 dark:text-amber-400" />
            <span>Unlocked Live Models</span>
          </div>
          <div className="flex flex-wrap gap-1.5">
            {items.map((m, idx) => (
              <span key={idx} className="px-2.5 py-1 rounded-lg bg-[#faf8f5] dark:bg-[#182234] border border-[#e6dfd5] dark:border-[#233048] text-[11px] font-mono text-stone-800 dark:text-slate-200">
                {m.id || m.name || m}
              </span>
            ))}
          </div>
        </div>
      </div>
    )
  }

  if (viewType === 'hubspot') {
    const activeRows = hubspotTab === 'contacts' ? items : extraItems
    return (
      <div className="space-y-3">
        <MetricStrip metrics={preview.metrics} />
        <div className="rounded-xl border border-[#e6dfd5] dark:border-[#233048] bg-white dark:bg-[#11151d] overflow-hidden">
          <div className="px-3.5 py-2 bg-[#faf8f5] dark:bg-[#161b26] border-b border-[#e6dfd5] dark:border-[#233048] flex items-center gap-2">
            {['contacts', 'deals'].map((t) => (
              <button
                key={t}
                type="button"
                onClick={() => setHubspotTab(t)}
                className={`px-2.5 py-1 rounded-md text-[11px] font-semibold capitalize cursor-pointer ${
                  hubspotTab === t
                    ? 'bg-orange-500/15 text-orange-700 dark:text-orange-300'
                    : 'text-stone-500 dark:text-slate-400'
                }`}
              >
                {t} ({t === 'contacts' ? items.length : extraItems.length})
              </button>
            ))}
          </div>
          <div className="divide-y divide-stone-100 dark:divide-white/5">
            {activeRows.length === 0 ? (
              <div className="p-4 text-xs text-stone-500 dark:text-slate-400">No {hubspotTab} records returned.</div>
            ) : activeRows.map((r, i) => (
              <div key={i} className="px-3.5 py-2.5 flex items-center justify-between gap-2 text-xs">
                <div className="min-w-0">
                  <div className="font-semibold text-stone-900 dark:text-white truncate">{r.title}</div>
                  <div className="text-[11px] text-stone-500 dark:text-slate-400 truncate">{r.subtitle}</div>
                </div>
                {r.meta && <span className="text-[11px] font-mono text-stone-500 dark:text-slate-300 shrink-0">{r.meta}</span>}
              </div>
            ))}
          </div>
        </div>
      </div>
    )
  }

  return (
    <div className="space-y-3">
      <MetricStrip metrics={preview.metrics} />
      {preview.excerpt && (
        <pre className="p-3 rounded-xl border border-[#e6dfd5] dark:border-[#233048] bg-[#faf8f5] dark:bg-[#0b0f17] text-[10px] font-mono text-stone-700 dark:text-slate-300 overflow-x-auto max-h-40">
          {preview.excerpt}
        </pre>
      )}
      {items.length > 0 && (
        <div className="rounded-xl border border-[#e6dfd5] dark:border-[#233048] bg-white dark:bg-[#11151d] divide-y divide-stone-100 dark:divide-white/5 overflow-hidden">
          {items.map((item, idx) => (
            <div key={idx} className="px-3.5 py-2.5 flex items-center justify-between gap-3 text-xs">
              <div className="min-w-0">
                <div className="font-semibold text-stone-900 dark:text-white truncate">{item.title || item.name}</div>
                {item.subtitle && <div className="text-[11px] text-stone-500 dark:text-slate-400 truncate">{item.subtitle}</div>}
              </div>
              {item.meta && (
                <span className="px-2 py-0.5 rounded-full text-[10px] font-medium bg-stone-100 dark:bg-[#182234] text-stone-700 dark:text-slate-300 shrink-0">
                  {item.meta}
                </span>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

export default function IntegrationLivePreview({ feedback }) {
  if (!feedback || feedback.type !== 'success') return null
  const preview = feedback.preview
  if (!preview || !preview.view_type) {
    // Graceful fallback if an endpoint returned legacy rows only
    return null
  }

  const vt = preview.view_type
  if (vt === 'gmail') return <GmailPreview preview={preview} externalUrl={feedback.externalUrl} />
  if (vt === 'youtube') return <YouTubePreview preview={preview} />
  if (vt === 'analytics') return <AnalyticsPreview preview={preview} />
  if (vt === 'calendar') return <CalendarPreview preview={preview} />
  if (['drive', 'docs', 'sheets', 'slides', 'forms'].includes(vt)) {
    return <DriveFamilyPreview preview={preview} viewType={vt} />
  }
  if (vt === 'workspace') return <WorkspacePreview preview={preview} />
  if (['tasks', 'contacts', 'meet'].includes(vt)) {
    return <TasksContactsMeetPreview preview={preview} viewType={vt} />
  }
  return <BusinessAndModelPreview preview={preview} viewType={vt} />
}
