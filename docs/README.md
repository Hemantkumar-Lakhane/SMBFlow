# SMBFlow Documentation

Welcome to the central technical documentation for **SMBFlow**, the enterprise-grade AI workflow orchestration and integration platform.

---

## Documentation Map

| Document | Purpose |
| :--- | :--- |
| [**Architecture**](./ARCHITECTURE.md) | Complete system architecture: Frontend, Backend, Database, Auth, Execution Runtime, Realtime. |
| [**Automated Execution Reporting (AER)**](./AER_ARCHITECTURE.md) | Execution report generation, multi-format rendering (HTML/PDF/DOCX/TXT), storage, and SMTP outbox delivery. |
| [**Interactive Onboarding Tour**](./ONBOARDING_TOUR.md) | Role-based spotlight tour, DB persistence (`/api/v1/auth/tour-status`), and replay flow. |
| [**Event-to-Social Campaign**](./EVENT_TO_SOCIAL_CAMPAIGN_PLAN.md) | Event-to-Social Campaign workflow pipeline, copy generation, and visual asset synthesis. |
| [**Theme & UI Design System**](./THEME.md) | Single authoritative source of truth for SMBFlow UI tokens, colors, typography, components, and states. |
| [**Integrations & Tool Connections**](./INTEGRATIONS.md) | Provider registry, capability model, OAuth 2.0 lifecycle, MultiFernet vault, and scope isolation. |
| [**Workflows**](./WORKFLOWS.md) | Workflow DAG execution engine, capability resolution, nodes, human-in-the-loop (HITL), and scheduling. |
| [**Security**](./SECURITY.md) | Credential encryption, MultiFernet key rotation, multi-tenant isolation, RBAC authorization, and audit logs. |
| [**Development Guide**](./DEVELOPMENT.md) | Local environment setup, PowerShell scripts (`start.ps1`, `setup.ps1`), testing with pytest, and frontend builds. |
| [**Runbook**](./RUNBOOK.md) | Operational runbook, health checks, and deployment troubleshooting. |

---

## Integration Providers

- [**Google Workspace Integration**](./integrations/google.md): 16 capabilities across Gmail, Calendar, Meet REST API v2, Drive, Docs, Sheets, Slides.
- [**LinkedIn Integration**](./integrations/linkedin.md): OpenID userinfo, Profile resolution, and Posts REST API v2 publishing.
- [**Slack Integration**](./integrations/slack.md): Bot Token / Webhook alerts, channel messaging, and HITL approval links.
- [**HubSpot Integration**](./integrations/hubspot.md): CRM contact sync, lead triage, and deal pipeline management.
