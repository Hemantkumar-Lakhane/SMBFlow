/**
 * Role-based Interactive Onboarding Tour Step Definitions
 * Targets existing persistent shell elements and Copilot prompt input via stable data-tour attributes.
 */

export const OWNER_TOUR_STEPS = [
  {
    id: 'copilot-input',
    target: '[data-tour="copilot-input"]',
    fallbackTarget: '[data-tour="nav-copilot"]',
    title: 'Ask AI Assistant',
    description:
      'Describe what you want to automate in plain English, attach documents, or use voice input to orchestrate multi-agent workflows.',
    placement: 'bottom',
    requiresSidebar: false,
  },
  {
    id: 'nav-dashboard',
    target: '[data-tour="nav-dashboard"]',
    title: 'Operations Dashboard',
    description:
      'Track active workflow runs, execution timelines, and estimated savings across your workspace in real time.',
    placement: 'right',
    requiresSidebar: true,
  },
  {
    id: 'nav-action-center',
    target: '[data-tour="nav-action-center"]',
    title: 'Action Center',
    description:
      'Human-in-the-loop review queue. Inspect, edit, or approve AI-drafted emails and actions before anything is sent.',
    placement: 'right',
    requiresSidebar: true,
  },
  {
    id: 'nav-workflows',
    target: '[data-tour="nav-workflows"]',
    title: 'Workflows',
    description:
      'View and manage your active multi-agent pipelines, inspect node steps, and monitor run history.',
    placement: 'right',
    requiresSidebar: true,
  },
  {
    id: 'nav-workflow-library',
    target: '[data-tour="nav-workflow-library"]',
    title: 'Workflow Library',
    description:
      'Browse ready-to-use automation templates for email triage, product launches, and CRM enrichment.',
    placement: 'right',
    requiresSidebar: true,
  },
  {
    id: 'nav-integrations',
    target: '[data-tour="nav-integrations"]',
    title: 'Integrations',
    description:
      'Connect Gmail, Slack, HubSpot, Google Workspace, and AI models securely with OAuth or API keys.',
    placement: 'right',
    requiresSidebar: true,
  },
  {
    id: 'nav-settings',
    target: '[data-tour="nav-settings"]',
    title: 'Profile & Settings',
    description:
      'Update your organization profile, notification preferences, or replay this guided tour whenever you need.',
    placement: 'right',
    requiresSidebar: true,
  },
  {
    id: 'header-controls',
    target: '[data-tour="header-controls"]',
    title: 'Alerts, Theme & Account',
    description:
      'Check live notifications, switch between warm light and dark themes, or jump directly to your profile.',
    placement: 'bottom',
    requiresSidebar: false,
  },
]

export const ADMIN_TOUR_STEPS = [
  {
    id: 'nav-admin-copilot',
    target: '[data-tour="nav-admin-copilot"]',
    title: 'Operations Copilot',
    description:
      'Diagnose failed runs, analyze fleet token spend, and check LLM provider health using natural language.',
    placement: 'right',
    requiresSidebar: true,
  },
  {
    id: 'nav-admin-overview',
    target: '[data-tour="nav-admin-overview"]',
    title: 'Platform Overview',
    description:
      'Monitor platform-wide telemetry, active customer organizations, and real-time operational health.',
    placement: 'right',
    requiresSidebar: true,
  },
  {
    id: 'nav-admin-orgs',
    target: '[data-tour="nav-admin-orgs"]',
    title: 'Organizations & Users',
    description:
      'Manage customer workspaces, user directory permissions, security audit logs, and error exceptions.',
    placement: 'right',
    requiresSidebar: true,
  },
  {
    id: 'nav-admin-workflows',
    target: '[data-tour="nav-admin-workflows"]',
    title: 'Workflow QA & Catalog',
    description:
      'Validate pipelines in QA Center, design multi-agent DAGs, and approve tenant workflow access requests.',
    placement: 'right',
    requiresSidebar: true,
  },
  {
    id: 'nav-admin-providers',
    target: '[data-tour="nav-admin-providers"]',
    title: 'AI Fleet & Providers',
    description:
      'Configure LLM provider connections, curate the model catalog, and manage dynamic failover routing.',
    placement: 'right',
    requiresSidebar: true,
  },
  {
    id: 'header-controls',
    target: '[data-tour="header-controls"]',
    title: 'Notifications, Theme & Profile',
    description:
      'Monitor system-wide alerts, toggle light or dark mode, and replay this admin tour from Settings.',
    placement: 'bottom',
    requiresSidebar: false,
  },
]

export function getTourStepsForRole(isAdmin) {
  return isAdmin ? ADMIN_TOUR_STEPS : OWNER_TOUR_STEPS
}
