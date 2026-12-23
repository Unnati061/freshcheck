# Architecture and configuration

```mermaid
flowchart TD
  U[React dashboard] -->|POST /api/validate| D{Deployment}
  D --> L[Local FastAPI]
  D --> W[Public JavaScript Worker]
  L --> H[HTTP and redirect checks]
  H -->|Eligible and inconclusive| P[Opt-in Playwright]
  H -->|Matched identity| A[Public ATS or employer check]
  W -->|Allowlisted hosts| A
  H --> R[Evidence and decision]
  P --> R
  A --> R
  R --> F[Keep / Remove / Deprioritize]
```

## Start locally

Use Python 3.11+ and Node 22.12+ with npm. From the repository root, create a virtual environment with `python -m venv .venv`. Activate it with `.venv\Scripts\Activate.ps1` in PowerShell or `source .venv/bin/activate` on macOS/Linux.

```sh
python -m pip install -r requirements.txt
npm --prefix frontend ci
npm --prefix frontend run build
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Open [the dashboard](http://127.0.0.1:8000/) or [API docs](http://127.0.0.1:8000/docs). Run `python -m pytest -q` for regression tests. The optional browser suite uses simulated network responses. Install Chromium with `python -m playwright install chromium` and set `RUN_BROWSER_TESTS=1` to include it.

The public backend is a separate Worker. Run `npm --prefix hosted ci`, `npm --prefix hosted run build`, then `node hosted/test.mjs`. The module at `hosted/dist/server/index.js` embeds its own dashboard. Bring your own hosting configuration. No hosting account or API key is needed for local use.

## Scope and privacy

- Evaluated links come from Lever, Ashby and Greenhouse. A job classified as expired may have moved to a new URL. An open posting does not guarantee successful submission.
- Unstop can deny policy checks. Indeed, Naukri, Instahyre and Work at a Startup are unreliable or unsupported. An HTTP denial, timeout, CAPTCHA or unavailable alternate page alone cannot establish expiration.
- Use only public links you are allowed to check. Local browser rendering is off by default. Set `FRESHCHECK_BROWSER_HOSTS` only for authorized HTTPS hosts. For permission-gated HTTP adapters use `FRESHCHECK_SOURCE_HOSTS` with comma-separated allowed hosts. Unstop HTTP is enabled by default.
- Local public search can send board IDs and public identity fields to Exa or Purili. Set `FRESHCHECK_PUBLIC_SEARCH=0` to disable it and leave the optional Brave key unset. Keep credentials out of URLs and files. The Worker has no Playwright or external search. Keep the local server bound to loopback.
