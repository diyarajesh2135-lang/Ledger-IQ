# Phase 8 Frontend Foundation

The Phase 8 foundation uses the managed Vite + React 19 + TypeScript + Tailwind CSS scaffold with shadcn/ui primitives. The requested feature pages are intentionally not implemented yet.

## Design system

LedgerIQ uses a light ledger-studio direction: warm paper backgrounds, deep ink navigation, teal control accents, serif display type via Fraunces, and DM Sans for product UI. The shell is responsive and has no 3D intro, Spline, Three.js, landing page, or animation layer.

## Application structure

- `client/src/components/AppShell.tsx` — responsive sidebar, mobile navigation, top navigation, user affordance, and route framing.
- `client/src/components/FoundationStates.tsx` — loading, connection-status, and intentionally empty foundation states.
- `client/src/contexts/AuthContext.tsx` — session restoration, login, logout, and authentication status handling.
- `client/src/lib/api.ts` — typed REST boundary for the FastAPI `/api/v1` surface. It uses `VITE_API_BASE_URL` when provided and defaults to `/api/v1`.
- `client/src/pages/AuthPage.tsx` — real login form wired to `POST /auth/login`; it does not fabricate credentials or user data.
- `client/src/pages/WorkspacePage.tsx` — shell overview and explicit route placeholders for backend domains.

## Route structure

The current shell reserves routes for `/`, `/datasets`, `/analysis`, `/knowledge`, `/invoices`, `/audit`, `/reports`, and `/security`. Only the overview shell and authentication foundation are implemented. All feature routes show a clear foundation state rather than fake API data.

## Backend integration contract

The frontend expects the Phase 7 FastAPI security endpoints at:

- `POST /api/v1/auth/login`
- `POST /api/v1/auth/register`
- `GET /api/v1/auth/me`

The access token is held in `sessionStorage` under `ai-finance-copilot.access-token` for the foundation step and attached as a Bearer token to subsequent API requests. Feature-specific clients can extend `client/src/lib/api.ts` when their pages are implemented.

## Verification

Run `pnpm check` for TypeScript verification and `pnpm build` for the production build. The managed dev server should be used for responsive visual inspection.
