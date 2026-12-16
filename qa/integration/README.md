# Frontend/backend integration verification

The production entrypoint is `frontend/index.html` → `src/index.jsx` → `App.jsx`. The older `App.js` is not loaded. Layout, JSX presentation and CSS were preserved.

The active frontend uses the existing same-origin backend endpoints through `backendClient.js`. Mission planning, flight controls, indoor-mode requests, navigation tools and response tasks retain their existing backend validation. State subscriptions now recover missed updates using read-only polling, reject older snapshots and disable connected controls when the link is unavailable. Commands are never retried automatically.

Validation: 301 backend tests, 5 client transport regressions, Docker production build, existing direct-upload browser scenario, and nine-page navigation/offline/reconnect browser scenario passed. Tests used an isolated three-drone simulation with physical control disabled. No physical aircraft commands were sent. The temporary test container was stopped.

Client tests: `node --test frontend/src/backendClient.test.mjs`.
Browser scenario: `qa/integration/frontend-browser.cjs` against the existing isolated `fleet-fixture.py` on localhost:5056. Set `PLAYWRIGHT_MODULE` to the installed Playwright module path.

## Latest HUD integration

The supplied Fly/HUD interface, drawer placement and CSS were preserved. New Docker log requests use the common API client. Confirmation keyboard dispatch runs outside React state updaters, triggers once, and cancels when the GCS connection, selected target or page changes. Live camera preview and signed-agent attitude telemetry use their existing backend endpoints and fields.

Validation: 304 backend tests, 5 transport regressions, production build and `hud-browser.cjs` passed. The isolated simulation checks GeoJSON import/upload, nine pages, log API filters, single command dispatch and offline cancellation. No physical flight commands were sent. See `latest-hud-results.json`.
