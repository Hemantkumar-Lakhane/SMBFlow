# Interactive First-Time User Onboarding & Guided Tour

## Overview
SMBFlow (Isolate) provides a role-aware, interactive onboarding tour built with React, Framer Motion, Tailwind CSS, and Lucide icons. It guides newly authenticated users through key workspace features using a dimmed spotlight cutout, directional tooltips, and keyboard-accessible controls without interfering with mandatory workspace provisioning (`requires_onboarding`).

## Architecture
- **Configuration:** `frontend/src/config/tourSteps.js`
  - `OWNER_TOUR_STEPS`: AI Assistant prompt box, Dashboard, Action Center, Workflows, Workflow Library, Integrations, Profile & Settings, and Header Controls.
  - `ADMIN_TOUR_STEPS`: Operations Copilot, Platform Overview, Organizations & Users, Workflow QA & Catalog, AI Fleet & Providers, and Header Controls.
- **Persistence:** `frontend/src/utils/tourStorage.js`
  - Uses per-user `localStorage` key `smbflow_tour_v1:<user.id>` storing `'completed'` or `'skipped'`, with an in-memory fallback when browser storage is restricted.
- **State Management:** `frontend/src/contexts/TourContext.jsx`
  - Mounted inside `AppShell` (`frontend/src/components/shell/AppShell.jsx`).
  - Auto-triggers `welcome` once per `user.id` when `user && !user.requires_onboarding` and not on `/auth/*` or `/landing` (guarded for React `StrictMode`).
  - Temporarily expands a collapsed desktop sidebar or opens the mobile drawer for sidebar targets, and restores the prior sidebar state when finished or skipped.
- **UI Components:**
  - `frontend/src/components/onboarding/TourWelcomeModal.jsx`: Welcome modal (`Welcome to Isolate!`) and completion modal (`You're all set!`).
  - `frontend/src/components/onboarding/ProductTourOverlay.jsx`: Portal-rendered SVG spotlight mask, `ResizeObserver` / scroll tracking, automatic `scrollIntoView`, viewport-clamped tooltip with directional arrow, and keyboard navigation (`Escape`, `ArrowLeft`, `ArrowRight`).
- **Replay:** Available in `frontend/src/pages/client/GeneralSettings.jsx` via **Replay Product Tour**.

## Testing & Verification
Run unit/regression tests:
```bash
node --test frontend/tests/onboarding.test.mjs
```

Run production build:
```bash
npm --prefix frontend run build
```
