import React, { useMemo, useEffect, useState } from 'react'
import { NavLink, useNavigate, useLocation } from 'react-router-dom'
import {
  Inbox, Workflow, Plug, CreditCard, FileSearch, LayoutDashboard, Users,
  Activity, LogOut, Building2, GitBranch, FileText, Cpu,
  ReceiptText, Layers, User, Cloud, Box, ChevronRight, Plus, Search,
  Terminal, AlertTriangle, DollarSign, Receipt, Compass, Settings, ShieldCheck,
  X, PanelLeftClose, Trash2
} from 'lucide-react'
import { useAuth } from '../../contexts/AuthContext'
import { getChatSessions, getActiveSessionId, deleteChatSession } from '../../utils/chatHistory'

function RobotNavIcon({ size = 16, className = "shrink-0" }) {
  return (
    <img
      src="/robot.png"
      alt="Bot"
      style={{ width: `${size + 1}px`, height: `${size + 1}px` }}
      className={`object-contain shrink-0 ${className}`}
    />
  )
}

// ── Primary Operations ────────────────────────────────────────────────────────
const ownerPrimaryNav = [
  { label: 'AI Assistant',  to: '/copilot',     icon: RobotNavIcon,    tourId: 'nav-copilot' },
  { label: 'Dashboard',     to: '/dashboard',   icon: LayoutDashboard, tourId: 'nav-dashboard' },
  { label: 'Action Center', to: '/escalations', icon: Inbox, badge: 'actions', tourId: 'nav-action-center' },
  { label: 'Workflows',     to: '/workflows',   icon: Workflow,        tourId: 'nav-workflows' },
]

// ── Secondary / Bottom Nav ───────────────────────────────────────────────────
const ownerSecondaryNav = [
  { label: 'Workflow Library', to: '/workflow-library', icon: Box,        tourId: 'nav-workflow-library' },
  { label: 'Integrations',     to: '/integrations',     icon: Plug,       tourId: 'nav-integrations' },
  { label: 'Budget & Billing', to: '/budget',           icon: CreditCard },
  { label: 'Evidence',         to: '/evidence',         icon: FileSearch },
  { label: 'Profile Settings', to: '/settings/general', icon: User, hasArrow: true, tourId: 'nav-settings' },
]

// ── Platform Admin navigation ─────────────────────────────────────────────────
const adminNav = [
  {
    title: 'Platform Hub',
    items: [
      { label: 'Platform Overview',   to: '/admin',         icon: LayoutDashboard, tourId: 'nav-admin-overview' },
      { label: 'Operations Copilot',  to: '/admin/copilot', icon: RobotNavIcon,    tourId: 'nav-admin-copilot' },
      { label: 'System Health & Ops', to: '/admin/health',  icon: Activity },
    ],
  },
  {
    title: 'Customers & Tenancy',
    items: [
      { label: 'Organizations',     to: '/admin/organizations', icon: Building2, tourId: 'nav-admin-orgs' },
      { label: 'User Directory',    to: '/admin/users',         icon: Users },
      { label: 'Security Audit Log',to: '/admin/audit',         icon: FileSearch },
      { label: 'Error Exceptions',  to: '/admin/exceptions',    icon: AlertTriangle },
    ],
  },
  {
    title: 'Multi-Agent Workflows',
    items: [
      { label: 'QA & Release Center',  to: '/admin/workflows/qa-center',     icon: ShieldCheck, tourId: 'nav-admin-workflows' },
      { label: 'Workflow DAG Builder', to: '/workflows/builder',            icon: Workflow },
      { label: 'Workflow Catalog',     to: '/admin/workflows/catalog',     icon: Layers },
      { label: 'Workflow Assignments', to: '/admin/workflows/assignments', icon: GitBranch, badgeKey: 'workflow_assignments' },
      { label: 'Execution Runs',        to: '/admin/runs',                  icon: Activity },
    ],
  },
  {
    title: 'Billing & Quotas',
    items: [
      { label: 'Plans & Pricing',      to: '/admin/plans',         icon: CreditCard },
      { label: 'Subscriptions',        to: '/admin/subscriptions', icon: ReceiptText },
      { label: 'Usage & Cost Meter',   to: '/admin/usage',         icon: DollarSign },
      { label: 'Customer Invoices',    to: '/admin/invoices',      icon: Receipt },
    ],
  },
  {
    title: 'AI Fleet & Infrastructure',
    items: [
      { label: 'AI Providers',        to: '/admin/providers', icon: Plug, tourId: 'nav-admin-providers' },
      { label: 'Model Catalog',       to: '/admin/models',    icon: Cpu },
      { label: 'Dynamic LLM Routing', to: '/admin/routing',   icon: Compass },
      { label: 'Platform Settings',   to: '/admin/settings',  icon: Settings },
    ],
  },
]

function SidebarContent({ isAdmin = false, getBadge, onNavClick, onClose, isMobile = false, onCollapse }) {
  const { user, logout } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const [recentChats, setRecentChats] = useState(() => getChatSessions(user?.id))
  const [activeChatId, setActiveChatId] = useState(() => getActiveSessionId(user?.id))

  useEffect(() => {
    const syncChats = () => {
      setRecentChats(getChatSessions(user?.id))
      setActiveChatId(getActiveSessionId(user?.id))
    }
    syncChats()
    window.addEventListener('smbflow_chat_sessions_updated', syncChats)
    window.addEventListener('storage', syncChats)
    return () => {
      window.removeEventListener('smbflow_chat_sessions_updated', syncChats)
      window.removeEventListener('storage', syncChats)
    }
  }, [user?.id, location.pathname, location.search])

  const enabledModules = user?.enabled_modules || []
  const hasMedicalTourism = enabledModules.includes('medical_tourism')

  const dynamicPrimaryNav = useMemo(() => {
    const nav = [...ownerPrimaryNav]
    if (hasMedicalTourism) {
      nav.push({ label: 'Patient Cases', to: '/medical/cases', icon: FileText })
    }
    return nav
  }, [hasMedicalTourism])

  function handleLogout() {
    logout()
    if (isMobile) onClose?.()
    navigate('/auth', { replace: true })
  }

  const handleItemClick = () => {
    onNavClick?.()
    if (isMobile) onClose?.()
  }

  const rawName = user?.full_name || user?.email || 'Account'
  const displayName = rawName.replace(/SMBFlow/gi, 'Isolate')
  const initials = displayName.split(' ').map(n => n[0]).join('').slice(0, 2).toUpperCase()
  const displayRole = isAdmin ? 'Platform Admin' : 'Workspace Owner'
  const avatarUrl = user?.avatar_url || (user?.id ? localStorage.getItem(`avatar_${user.id}`) : null) || localStorage.getItem('smbflow_avatar')

  return (
    <div className="flex flex-col h-full w-full select-none">
      {/* ── Brand / Logo Header ────────────────────────────────────────────── */}
      <div className="flex items-center justify-between px-4 py-3.5 border-b border-slate-100 dark:border-[#233048]">
        <div
          onClick={() => {
            navigate(isAdmin ? '/admin/copilot' : '/copilot')
            if (isMobile) onClose?.()
          }}
          className="flex items-center gap-2 cursor-pointer group"
        >
          {/* Clean enterprise logo mark */}
          <img
            src="/isolatelogo.svg"
            alt="Isolate"
            className="h-8 md:h-9 w-auto max-w-[155px] object-contain shrink-0 transition-transform group-hover:scale-102"
          />
          {isAdmin && (
            <span className="text-[9px] font-bold uppercase bg-blue-100 dark:bg-blue-950/80 text-blue-700 dark:text-blue-400 px-1.5 py-0.5 rounded border border-blue-200 dark:border-blue-800">
              Admin
            </span>
          )}
        </div>

        {/* Quick action icons */}
        <div className="flex items-center gap-1 text-slate-400 dark:text-slate-500">
          <button
            onClick={() => {
              navigate('/workflows')
              if (isMobile) onClose?.()
            }}
            className="w-6 h-6 rounded hover:bg-slate-100 dark:hover:bg-[#182234] flex items-center justify-center hover:text-slate-700 dark:hover:text-slate-200 transition-colors cursor-pointer"
            title="Create Workflow"
          >
            <Plus className="w-3.5 h-3.5" />
          </button>
          <button
            onClick={() => {
              navigate('/workflow-library')
              if (isMobile) onClose?.()
            }}
            className="w-6 h-6 rounded hover:bg-slate-100 dark:hover:bg-[#182234] flex items-center justify-center hover:text-slate-700 dark:hover:text-slate-200 transition-colors cursor-pointer"
            title="Search Templates"
          >
            <Search className="w-3.5 h-3.5" />
          </button>
          {!isMobile && (
            <button
              onClick={onCollapse}
              className="w-6 h-6 rounded hover:bg-slate-100 dark:hover:bg-[#182234] flex items-center justify-center text-slate-400 hover:text-slate-700 dark:hover:text-slate-200 transition-colors cursor-pointer hidden md:flex"
              title="Collapse Sidebar (Ctrl+B)"
              aria-label="Collapse Sidebar"
            >
              <PanelLeftClose className="w-3.5 h-3.5" />
            </button>
          )}
          {isMobile && (
            <button
              onClick={onClose}
              className="w-7 h-7 ml-1 rounded-lg hover:bg-slate-100 dark:hover:bg-[#182234] flex items-center justify-center text-slate-500 hover:text-slate-800 dark:text-slate-400 dark:hover:text-slate-200 transition-colors cursor-pointer"
              title="Close navigation"
              aria-label="Close navigation"
            >
              <X size={16} />
            </button>
          )}
        </div>
      </div>

      {/* ── Main Navigation Area ───────────────────────────────────────────── */}
      <nav className="flex-1 flex flex-col justify-between overflow-y-auto px-2.5 py-3 space-y-4" aria-label="Sidebar navigation">
        {isAdmin ? (
          /* Admin Structured Navigation */
          <div className="space-y-4">
            {adminNav.map(section => (
              <div key={section.title}>
                <p className="px-2.5 py-1 text-[10px] font-bold text-slate-400 dark:text-slate-500 uppercase tracking-wider mb-0.5">
                  {section.title}
                </p>
                <ul className="space-y-0.5">
                  {section.items.map(item => (
                    <li key={item.label}>
                      <NavLink
                        to={item.to}
                        end={item.to === '/admin'}
                        data-tour={item.tourId || undefined}
                        onClick={handleItemClick}
                        className={({ isActive }) =>
                          `flex items-center justify-between px-2.5 py-2 rounded-xl text-xs font-medium transition-all ${
                            isActive
                              ? 'bg-blue-50 dark:bg-[#182234] text-blue-600 dark:text-blue-400 font-semibold border border-blue-200 dark:border-[#233048]'
                              : 'text-slate-600 dark:text-slate-400 hover:bg-slate-100/70 dark:hover:bg-[#182234]/60 hover:text-slate-900 dark:hover:text-slate-200'
                          }`
                        }
                      >
                        <div className="flex items-center gap-2.5 min-w-0">
                          <item.icon size={15} className="shrink-0" />
                          <span className="truncate">{item.label}</span>
                        </div>
                        {item.badge === 'preview' && (
                          <span className="text-[9px] uppercase font-bold px-1.5 py-0.2 rounded bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 border border-slate-200 dark:border-slate-700">
                            Preview
                          </span>
                        )}
                        {item.badgeKey && getBadge && getBadge(item.badgeKey) > 0 && (
                          <span className="min-w-[18px] h-[18px] flex items-center justify-center px-1.5 bg-amber-500 text-white text-[10px] rounded-full font-bold animate-pulse">
                            {getBadge(item.badgeKey)}
                          </span>
                        )}
                        {item.hasArrow && <ChevronRight size={13} className="text-slate-400" />}
                      </NavLink>
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </div>
        ) : (
          /* SMB Owner Balanced Navigation */
          <>
            {/* Top Primary Operations */}
            <div className="space-y-1">
              {dynamicPrimaryNav.map(item => {
                const count = item.badge === 'actions' && getBadge ? getBadge('actions') : 0

                return (
                  <NavLink
                    key={item.label}
                    to={item.to}
                    data-tour={item.tourId || undefined}
                    end={item.to === '/dashboard'}
                    onClick={handleItemClick}
                    className={({ isActive }) =>
                      `flex items-center justify-between px-2.5 py-2 rounded-xl text-xs font-medium transition-all ${
                        isActive
                          ? 'bg-blue-50 dark:bg-[#182234] text-blue-600 dark:text-blue-400 font-semibold border border-blue-200 dark:border-[#233048]'
                          : 'text-slate-600 dark:text-slate-400 hover:bg-slate-100/70 dark:hover:bg-[#182234]/60 hover:text-slate-900 dark:hover:text-slate-200'
                      }`
                    }
                  >
                    <div className="flex items-center gap-2.5 min-w-0">
                      <item.icon size={15} className="shrink-0" />
                      <span className="truncate">{item.label}</span>
                    </div>

                    {item.badge === 'preview' && (
                      <span className="text-[9px] uppercase font-bold px-1.5 py-0.2 rounded bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 border border-slate-200 dark:border-slate-700">
                        Preview
                      </span>
                    )}

                    {count > 0 && (
                      <span className="min-w-[18px] h-[18px] flex items-center justify-center px-1.5 bg-blue-600 text-white text-[10px] rounded-full font-bold">
                        {count}
                      </span>
                    )}
                  </NavLink>
                )
              })}
            </div>

            {/* Recents AI Chat History */}
            <div className="pt-3 border-t border-slate-100 dark:border-[#233048] space-y-1">
              <div className="flex items-center justify-between px-2.5 py-1">
                <span className="text-[10px] font-bold text-slate-400 dark:text-slate-500 uppercase tracking-wider">
                  Recents
                </span>
                <button
                  type="button"
                  onClick={() => {
                    navigate(`/copilot?new=${Date.now()}`)
                    if (isMobile) onClose?.()
                  }}
                  className="p-0.5 rounded hover:bg-slate-100 dark:hover:bg-[#182234] text-slate-400 hover:text-slate-700 dark:hover:text-slate-200 transition-colors cursor-pointer"
                  title="New AI Chat"
                >
                  <Plus className="w-3.5 h-3.5" />
                </button>
              </div>

              {recentChats.length === 0 ? (
                <p className="px-2.5 py-1 text-[11px] text-slate-400 dark:text-slate-500">
                  No recent chats yet
                </p>
              ) : (
                <div className="space-y-0.5 max-h-[190px] overflow-y-auto pr-0.5">
                  {recentChats.slice(0, 12).map(chat => {
                    const isSelected = location.pathname === '/copilot' && activeChatId === chat.id
                    return (
                      <div
                        key={chat.id}
                        onClick={() => {
                          navigate(`/copilot?session=${encodeURIComponent(chat.id)}`)
                          if (isMobile) onClose?.()
                        }}
                        className={`group flex items-center justify-between gap-1.5 px-2.5 py-1.5 rounded-lg text-xs cursor-pointer transition-all ${
                          isSelected
                            ? 'bg-slate-100 dark:bg-[#182234] text-slate-900 dark:text-white font-medium'
                            : 'text-slate-600 dark:text-slate-400 hover:bg-slate-100/70 dark:hover:bg-[#182234]/60 hover:text-slate-900 dark:hover:text-slate-200'
                        }`}
                      >
                        <span className="truncate">{chat.title || 'Untitled Chat'}</span>
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation()
                            deleteChatSession(user?.id, chat.id)
                          }}
                          className="opacity-0 group-hover:opacity-100 p-0.5 rounded text-slate-400 hover:text-rose-500 transition-opacity cursor-pointer shrink-0"
                          title="Delete chat"
                        >
                          <Trash2 className="w-3 h-3" />
                        </button>
                      </div>
                    )
                  })}
                </div>
              )}
            </div>

            {/* Bottom Secondary Group */}
            <div className="pt-3 border-t border-slate-100 dark:border-[#233048] space-y-1">
              {isAdmin && (
                <NavLink
                  to="/admin"
                  onClick={handleItemClick}
                  className="flex items-center gap-2.5 px-2.5 py-2 rounded-xl text-xs font-medium text-slate-600 dark:text-slate-400 hover:bg-slate-100/70 dark:hover:bg-[#182234]/60 hover:text-slate-900 dark:hover:text-slate-200 transition-colors"
                >
                  <Cloud size={15} className="shrink-0 text-blue-500" />
                  <span>Admin Panel</span>
                </NavLink>
              )}

              {ownerSecondaryNav.map(item => (
                <NavLink
                  key={item.label}
                  to={item.to}
                  data-tour={item.tourId || undefined}
                  onClick={handleItemClick}
                  className={({ isActive }) =>
                    `flex items-center justify-between px-2.5 py-2 rounded-xl text-xs font-medium transition-all ${
                      isActive
                        ? 'bg-blue-50 dark:bg-[#182234] text-blue-600 dark:text-blue-400 font-semibold border border-blue-200 dark:border-[#233048]'
                        : 'text-slate-600 dark:text-slate-400 hover:bg-slate-100/70 dark:hover:bg-[#182234]/60 hover:text-slate-900 dark:hover:text-slate-200'
                    }`
                  }
                >
                  <div className="flex items-center gap-2.5 min-w-0">
                    <item.icon size={15} className="shrink-0" />
                    <span className="truncate">{item.label}</span>
                  </div>
                  {item.hasArrow && <ChevronRight size={13} className="text-slate-400 dark:text-slate-600" />}
                </NavLink>
              ))}
            </div>
          </>
        )}
      </nav>

      {/* ── User Profile Bottom Card ─────────────────────────────────────────── */}
      <div className="border-t border-slate-100 dark:border-[#233048] p-2.5">
        <div className="flex items-center gap-2 px-2 py-1.5 rounded-xl hover:bg-slate-100 dark:hover:bg-[#182234] transition-colors">
          <div
            onClick={() => {
              navigate('/settings/general')
              if (isMobile) onClose?.()
            }}
            className="flex items-center gap-2.5 flex-1 min-w-0 cursor-pointer group"
            title="Click to view and edit profile"
          >
            <div className="w-7 h-7 rounded-full bg-blue-600 overflow-hidden flex items-center justify-center shrink-0 group-hover:ring-2 group-hover:ring-blue-400 transition-all">
              {avatarUrl ? (
                <img src={avatarUrl} alt="Avatar" className="w-full h-full object-cover" />
              ) : (
                <span className="text-[10px] font-semibold text-white">{initials}</span>
              )}
            </div>
            <div className="flex-1 min-w-0">
              <p className="text-xs font-semibold text-slate-900 dark:text-slate-200 truncate group-hover:text-blue-400 transition-colors">
                {displayName}
              </p>
              <p className="text-[10px] text-slate-400 dark:text-slate-500 truncate">{displayRole}</p>
            </div>
          </div>

          <button
            onClick={handleLogout}
            title="Sign out"
            aria-label="Sign out"
            className="w-6 h-6 flex items-center justify-center text-slate-400 hover:text-red-500 transition-colors rounded cursor-pointer"
          >
            <LogOut size={13} />
          </button>
        </div>
      </div>
    </div>
  )
}

export function Sidebar({
  isAdmin = false,
  getBadge,
  onNavClick,
  mobileOpen = false,
  onCloseMobile,
  collapsed = false,
  onToggleCollapse,
}) {
  // Close drawer on Escape key press
  useEffect(() => {
    if (!mobileOpen) return
    const handleKeyDown = (e) => {
      if (e.key === 'Escape') onCloseMobile?.()
    }
    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [mobileOpen, onCloseMobile])

  return (
    <>
      {/* ── Desktop Sidebar: transitions smoothly between 230px and 0px ── */}
      <aside
        className={`hidden md:flex flex-col bg-white dark:bg-[#0b0f17] border-slate-200 dark:border-[#233048] h-full select-none transition-all duration-300 ease-in-out shrink-0 overflow-hidden ${
          collapsed
            ? 'w-0 border-r-0 opacity-0 -translate-x-full pointer-events-none'
            : 'w-[230px] border-r opacity-100 translate-x-0'
        }`}
      >
        <SidebarContent
          isAdmin={isAdmin}
          getBadge={getBadge}
          onNavClick={onNavClick}
          onCollapse={onToggleCollapse}
        />
      </aside>

      {/* ── Mobile Off-Canvas Drawer (visible only on mobile) ── */}
      <div className="md:hidden">
        {/* Dimmed Backdrop */}
        {mobileOpen && (
          <div
            className="fixed inset-0 z-40 bg-black/60 backdrop-blur-xs transition-opacity duration-300"
            onClick={onCloseMobile}
            aria-hidden="true"
          />
        )}

        {/* Slide-out Drawer */}
        <aside
          className={`fixed inset-y-0 left-0 z-50 w-[280px] max-w-[85vw] flex flex-col bg-white dark:bg-[#0b0f17] border-r border-slate-200 dark:border-[#233048] h-full shadow-2xl transition-transform duration-300 ease-in-out ${
            mobileOpen ? 'translate-x-0' : '-translate-x-full pointer-events-none'
          }`}
          aria-label="Mobile navigation drawer"
        >
          <SidebarContent
            isAdmin={isAdmin}
            getBadge={getBadge}
            onNavClick={onNavClick}
            onClose={onCloseMobile}
            isMobile={true}
          />
        </aside>
      </div>
    </>
  )
}
