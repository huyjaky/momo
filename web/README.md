# MiniRed web

A polished Next.js frontend for the MiniRed **purple-team console**. It consumes the existing
FastAPI backend (the Python app stays the API); this app only reads and renders what the engine
returns. Findings are never faked here.

- **Overview** (`/`) — system health, headline metrics (AD oracle F1, best detector, RCA best Avg@5),
  and the nine-playbook roster.
- **Loop** (`/loop`) — the closed loop: trigger a playbook, watch the live anomaly feed (SSE), read
  the raised finding with its status badge, and retest to certify `fixed` / `chưa`.
- **Chain** (`/chain`) — propagate one assumed compromise across trust boundaries as a departures
  board; each hop is verified by the oracle and only a verified hop grants scopes to the next. Shows
  observed vs modeled financial impact and a cascade-aware what-if remediation ranking. A planner
  toggle lets an LLM propose the hop order (AI generates) while the oracle still verifies each hop;
  AI-chosen hops carry an "AI pick" badge and the planner's hypothesis.
- **What-if** (`/whatif`) — enable each control alone, re-execute the scenario, and rank controls by
  the verified exposure they remove.
- **Campaigns** (`/campaigns`) — run any of the nine campaigns and see the confirmed finding
  (verdict, invariant, observed financial impact in VND, PoC cURL).
- **Benchmark** (`/benchmark`) — AD + RCA comparison tables and charts from `/api/benchmark.json`.

## Stack

Next.js 16 (App Router, TypeScript), Tailwind v4, Recharts, Phosphor icons, self-hosted Geist fonts.
Design direction and rationale: see [DESIGN.md](./DESIGN.md).

## Run it

**1. Start the backend API** (from the repo root, in the `minired` conda env), on port 8050:

```bash
conda run -n minired python -m dashboard
# or:  conda run -n minired uvicorn dashboard.app:app --host 127.0.0.1 --port 8050
```

**2. Start the frontend** (from `web/`):

```bash
npm install
npm run dev          # http://localhost:3000
```

By default the console calls the backend **same-origin** at `/api/*`, and Next proxies that to the
engine (see the `rewrites` in `next.config.ts`). That means no CORS is needed and the browser never
makes a cross-origin request. Point the proxy at a different backend with `MINIRED_API_PROXY`
(default `http://127.0.0.1:8050`). To bypass the proxy and call a backend origin directly, set
`NEXT_PUBLIC_API_BASE` — then the backend must allow that origin via `MINIRED_CORS_ORIGINS`
(the backend still ships CORS for the dev origins for this case). The rewrite applies in both
`npm run dev` and `npm run start`.

## Build & lint

```bash
npm run build        # production build
npm run lint         # eslint (next core-web-vitals)
```

## API it consumes

`GET /api/campaigns`, `POST /api/run`, `POST /api/sentinel/run`, `POST /api/sentinel/retest`,
`GET /api/sentinel/findings`, `GET /api/sentinel/playbooks`, `GET /api/sentinel/events` (SSE),
`GET /api/benchmark.json`. All are served by `src/dashboard/app.py`.

Populate the benchmark charts by running the eval first:

```bash
conda run -n minired python -m minired.eval          # full
conda run -n minired python -m minired.eval --quick  # fast
```

## Layout

```
web/
  app/
    layout.tsx            root layout, fonts, <Shell> chrome
    globals.css           Tailwind v4 theme: violet shell + signal palette
    page.tsx              /          overview + playbook roster
    loop/page.tsx         /loop      trigger, findings, live feed
    campaigns/page.tsx    /campaigns run + confirmed finding
    benchmark/page.tsx    /benchmark AD + RCA tables + charts
  components/
    Shell.tsx             nav rail + top bar + API health
    StatusBadge.tsx       status / verdict / severity badges (split-flap)
    LiveFeed.tsx          SSE anomaly feed + activity strip
    charts.tsx            Recharts dark bar charts
    AsyncState.tsx        loading / error / empty
    CodeBlock.tsx, PageHeader.tsx, ui.tsx
  lib/
    api.ts                typed client against NEXT_PUBLIC_API_BASE
```
