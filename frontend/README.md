# Frontend

React + Vite web application for Isolate.

## Development & Build

```powershell
cd frontend
npm install
npm run dev     # Start local dev server
npm run build   # Production bundle
```

## Structure

- `src/pages/`: Route views (`LandingPage.jsx`, `client/*`, `admin/*`, `auth/*`).
- `src/components/`: Reusable UI, shell layout (`AppShell`, `Sidebar`, `TopHeader`), onboarding tour (`onboarding/*`), and workflow deliverables views.
- `src/contexts/`: Global state providers (`AuthContext`, `ThemeContext`, `TourContext`, `WSContext`).
- `src/api/`: Axios client and service modules.
