# Shorts Studio web client

Production-oriented React + TypeScript/Vite frontend for the existing local Creator Studio backend. It preserves the dark workspace, same-origin API paths, `shorts-token`/`X-Shorts-Token` CSRF contract, four-second queue/library polling, review approval, and feedback/upload states.

## Requirements

- Node.js 22 or newer
- npm
- The existing `web_app.py` backend running on `127.0.0.1:8765`

## Commands

```powershell
cd web-client
npm install
npm run dev
npm test
npm run lint
npm run build
npm run preview
```

The Vite development server proxies `/api/*` to `http://127.0.0.1:8765`. While the backend is running, Vite reads the server-generated `shorts-token` from its root response and injects it only into the development HTML; its local proxy also preserves the backend's accepted Host/Origin values. Production builds retain the `__CSRF_TOKEN__` placeholder for backend-time replacement.

## Backend integration

`index.html` intentionally contains `__CSRF_TOKEN__` in the `shorts-token` meta tag. Before serving a production build through `web_app.py`, replace that placeholder with the server's per-session token exactly as the current page does. Integration work still required outside `web-client`:

1. Point `web_app.py` or a separate static-serving step at `web-client/dist`.
2. Replace `__CSRF_TOKEN__` in the generated `index.html` for each request.
3. Serve Vite's hashed assets with CSP-compatible JavaScript and CSS MIME types, while retaining the existing backend host, Origin, and CSRF checks.
4. Confirm the backend remains the authority for all audited `/api/*` routes.

No backend or legacy `web/` files are modified by this package.

## API contract

The client uses only same-origin requests:

- GET `/api/settings`, `/api/jobs`, `/api/videos`
- GET `/api/taste-model`, `/api/analytics-model`, `/api/analytics-learning`
- GET `/api/jobs/{id}/log`, `/api/jobs/{id}/review`, `/api/jobs/{id}/review-source`
- GET `/api/videos/{id}/file`, `/api/feedback/export`
- POST `/api/settings`, `/api/jobs`, `/api/montage`, `/api/montage/suggest`, `/api/game-recommendations`
- POST `/api/jobs/{id}/cancel`, `/api/jobs/{id}/resolve`, `/api/jobs/{id}/review`
- POST `/api/feedback`, `/api/analytics-learning`, `/api/upload`, `/api/upload/resolve`

All POST requests include JSON and `X-Shorts-Token`; uploads use JSON metadata and start only after explicit confirmation.
