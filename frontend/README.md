# FinGuard AML · analyst console

Next.js 16 front for the FinGuard alert API (FastAPI).

```bash
cp .env.example .env.local   # FINGUARD_API_URL, optional FINGUARD_API_KEY
npm install
npm run dev                  # http://localhost:3000
```

| Route | Content |
|---|---|
| `/` | Monitoring dashboard: KPIs, score drift (tail rate) by day, alert precision, daily status |
| `/alerts?date=YYYY-MM-DD` | Alert queue ranked by risk score, open / decided |
| `/alerts/[id]` | Investigation: SHAP reasons, sender history, analyst decision, SAR copilot |
| `/simulator` | What-if scoring of a described payment, with presets |
| `/explorer` | Metric × breakdown × filters, bar / line / table |
| `/accounts`, `/accounts/[id]` | Account search, money-flow network, alerts, recent payments |
| `/upload` | CSV validation against the data contract, then ingestion into Bronze |

Design notes
- **Server-side API access only** (`src/lib/api.ts`, `server-only`): the API key stays on the
  server. Mutations are Server Actions (`src/app/actions.ts`) that validate their inputs.
- **Cache Components / Partial Prerendering**: every request-time read (API data,
  `usePathname`) sits behind `<Suspense>`, so the static shell renders instantly.
- Forms that must keep their values (simulator, upload) dispatch their Server Action
  manually, because React resets forms submitted through `action`.
- Charts: Recharts (client components); network graph: plain SVG. Styling: Tailwind CSS v4.
- Behind an HTTPS-inspecting proxy or antivirus, start with `NODE_OPTIONS=--use-system-ca`.

Checks: `npm run lint`, `npx tsc --noEmit`, `npm run build` (run in CI).
