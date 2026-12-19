/**
 * Enterprise Application Shell Frame
 * Core layout component providing persistent responsive navigation sidebar,
 * top operational header, real-time WebSocket notifications, and tenant badge counts.
 */
import { useEffect, useCallback, useState } from 'react'
import { useLocation } from 'react-router-dom'
import { useAuth } from '../../contexts/AuthContext'
import { useWebSocket } from '../../contexts/WSContext'
import { useBadgeStore } from '../../utils/appStore'
import { Sidebar } from './Sidebar'
import { TopHeader } from './TopHeader'
import { TourProvider } from '../../contexts/TourContext'
import { TourWelcomeModal } from '../onboarding/TourWelcomeModal'
import { ProductTourOverlay } from '../onboarding/ProductTourOverlay'

export function AppShell({ children }) {
  const { user, isAdmin, api } = useAuth()
  const { subscribe } = useWebSocket()
  const [accessRequestsCount, setAccessRequestsCount] = useState(0)
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false)
  const [sidebarCollapsed, setSidebarCollapsed] = useState(() => {
    try {
      return localStorage.getItem('smbflow_sidebar_collapsed') === 'true'
    } catch (_) {
      return false
    }
  })
  const location = useLocation()

  // Auto-close mobile drawer when user navigates
  useEffect(() => {
    setMobileMenuOpen(false)
  }, [location.pathname])

  const handleToggleSidebar = useCallback(() => {
    if (window.innerWidth < 768) {
      setMobileMenuOpen(prev => !prev)
    } else {
      setSidebarCollapsed(prev => {
        const next = !prev
        try { localStorage.setItem('smbflow_sidebar_collapsed', String(next)) } catch (_) {}
        return next
      })
    }
  }, [])

  // Keyboard shortcut Ctrl+B / Cmd+B to toggle sidebar
  useEffect(() => {
    const handleKeyDown = (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'b') {
        e.preventDefault()
        handleToggleSidebar()
      }
    }
    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [handleToggleSidebar])

  const {
    escalations, a2a, emails, patterns,
    setEscalations, setA2A, setEmails, setPatterns,
    incEscalations, decEscalations, incA2A, decA2A,
  } = useBadgeStore()

  const getBadge = useCallback(
    (key) => {
      if (key === 'actions') return escalations + a2a
      if (key === 'email') return emails
      if (key === 'pattern') return patterns
      if (key === 'workflow_assignments') return accessRequestsCount
      return 0
    },
    [escalations, a2a, emails, patterns, accessRequestsCount]
  )

  // Poll the real pending queues — identical endpoints to the legacy Layout.
  const loadCounts = useCallback(async () => {
    try {
      const tid = user?.tenant_id
      const [escs, a2as, emls, pats] = await Promise.all([
        api.get('/escalations?status=pending').catch(() => []),
        api.get('/a2a/requests').catch(() => []),
        tid ? api.get(`/tenants/${tid}/email-queue?status=pending`).catch(() => []) : [],
        tid ? api.get(`/tenants/${tid}/patterns?status=pending_review`).catch(() => []) : [],
      ])
      const uniqueEscalationKeys = new Set()
      const escalationCount = Array.isArray(escs) ? escs.filter(item => {
        const payload = item?.payload || {}
        const isCampaign = item?.review_type === 'product_launch_post' ||
          payload?.workflow_key === 'product_launch_sprint' || payload?.workflow_key === 'product_launch'
        if (!isCampaign) return true
        const key = item?.instance_id || payload?.instance_id || item?.id
        if (uniqueEscalationKeys.has(`campaign:${key}`)) return false
        uniqueEscalationKeys.add(`campaign:${key}`)
        return true
      }).length : 0
      setEscalations(escalationCount)
      setA2A(Array.isArray(a2as) ? a2as.length : 0)
      setEmails(Array.isArray(emls) ? emls.length : 0)
      setPatterns(Array.isArray(pats) ? pats.length : 0)

      if (isAdmin) {
        const reqs = await api.get('/admin/workflows/access-requests').catch(() => [])
        const pending = Array.isArray(reqs) ? reqs.filter(r => r.status === 'pending').length : 0
        setAccessRequestsCount(pending)
      }
    } catch (_) {}
  }, [api, user?.tenant_id, isAdmin, setEscalations, setA2A, setEmails, setPatterns])

  useEffect(() => {
    loadCounts()
    const unsubs = [
      subscribe('escalation_created', () => { incEscalations(); loadCounts() }),
      subscribe('escalation_resolved', () => { decEscalations(); loadCounts() }),
      subscribe('a2a_permission_requested', () => { incA2A(); loadCounts() }),
      subscribe('a2a_decided', () => { decA2A(); loadCounts() }),
      subscribe('workflow_completed', loadCounts),
      subscribe('workflow_failed', loadCounts),
      subscribe('workflow.access_requested', loadCounts),
    ]
    return () => unsubs.forEach(fn => fn())
  }, [loadCounts, subscribe, incEscalations, decEscalations, incA2A, decA2A])

  return (
    <TourProvider
      user={user}
      api={api}
      isAdmin={isAdmin}
      sidebarCollapsed={sidebarCollapsed}
      setSidebarCollapsed={setSidebarCollapsed}
      mobileMenuOpen={mobileMenuOpen}
      setMobileMenuOpen={setMobileMenuOpen}
    >
      <div className="flex h-screen bg-[#faf8f5] dark:bg-[#0b0f17] text-stone-900 dark:text-slate-100 overflow-hidden transition-colors">
        <Sidebar
          isAdmin={isAdmin}
          getBadge={getBadge}
          mobileOpen={mobileMenuOpen}
          onCloseMobile={() => setMobileMenuOpen(false)}
          onNavClick={() => setMobileMenuOpen(false)}
          collapsed={sidebarCollapsed}
          onToggleCollapse={handleToggleSidebar}
        />
        <div className="flex flex-col flex-1 min-w-0">
          <TopHeader
            onMenuToggle={handleToggleSidebar}
            mobileMenuOpen={mobileMenuOpen}
            sidebarCollapsed={sidebarCollapsed}
          />
          <main className="flex-1 overflow-y-auto bg-[#faf8f5] dark:bg-[#0b0f17] bg-dot-pattern transition-colors">{children}</main>
        </div>
      </div>
      <TourWelcomeModal />
      <ProductTourOverlay />
    </TourProvider>
  )
}
