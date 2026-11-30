# RootTrace UI rules

Read before changing anything in `frontend/`. Stack: Vite + React 19 + TypeScript, Tailwind v4,
shadcn/ui (radix, nova), react-router 7, TanStack Query. Node 20 (`.nvmrc`). Dark theme only.

## Tokens (`src/index.css`)
| Token | Hex | Tailwind | Use |
|---|---|---|---|
| background | `#0B0F14` | `bg-background` | page |
| surface | `#111827` | `bg-surface`, `bg-card` | cards, nav |
| surface-raised | `#1F2937` | `bg-surface-raised`, `bg-muted`, `bg-accent`* | popovers, hover |
| border | `#2A3441` | `border` (default) | all borders, inputs |
| text | `#E5E7EB` | `text-foreground` | body text |
| text-muted | `#9CA3AF` | `text-muted-foreground` | secondary text |
| accent | `#38BDF8` | `bg-primary`, `text-primary` | primary buttons, links |
| ai | `#A78BFA` | `text-ai`, `border-ai` | hypothesis card edge, Gemini badges |
| critical | `#F87171` | `text-critical`, `destructive` | firing alerts, origin outline, contradicted |
| warning | `#FBBF24` | `text-warning` | degraded, unverified |
| healthy | `#34D399` | `text-healthy` | recovered signals, verified citations |

\* shadcn's `accent` is its hover surface, **not** our brand accent; the brand accent is `primary`.
Never hard-code hex in components; add a token instead.

## Type and spacing
- Inter (`font-sans`) for interface text. JetBrains Mono (`font-mono`) for log lines, queries, IDs.
- 8 px grid: use even Tailwind steps (`2`=8px, `4`=16px, `6`=24px, `8`=32px). Odd steps only inside shadcn primitives.

## UX rules
- Every AI-written block shows the model name and a status badge. Nothing AI-written is ever coloured "resolved" green.
- Every claim is a chip with an evidence ID; clicking it opens the raw item (EvidenceDrawer).
  Unverified chips are grey with a warning icon. Hallucinated citations never reach the UI; they are only counted in the Gemini call log.
- "What we don't know" is a visible panel, never a tooltip.
- Approve stays disabled until the dry-run has returned AND the user has typed the target name.
- Degraded mode shows a full-width amber banner: "Gemini unavailable — ranking below is rule-based only."
- No business logic in the browser: confidence, statuses and verification results come from the backend.

## Hypothesis status → colour
| Status | Colour |
|---|---|
| Proposed | ai purple |
| Evidence-verified | accent (outline) |
| Unsupported | warning |
| Human-confirmed | accent (solid) |
| Human-rejected | muted |
| Human-corrected | muted + note |
| Confirmed-by-remediation | healthy green — the ONLY green status: a human approved and telemetry recovered |
| Remediation-inconclusive | warning |

## Routes
`/` Inbox · `/incidents/:id?tab=diagnosis|signals|timeline|actions` (tab in URL, default diagnosis) ·
`/evaluation` · `/audit` · `*` 404.

## Data
`src/lib/config.ts`: `VITE_API_BASE_URL` (default "" → same-origin `/api`, dev proxy to :8000),
`VITE_USE_MOCKS` (default true → `src/mocks`). All fetching goes through `src/lib/api.ts` + TanStack Query.
Types in `src/types/` follow `contracts/schemas/`; never invent fields the backend doesn't send.

## Component tree
```
AppShell (TopNav, ModelBadge, UserMenu)
InboxPage: StatsStrip, IncidentList → IncidentRow, AlertFeed → AlertRow, SubmitAlertDialog
IncidentWorkspacePage
  IncidentHeader [StatusBadge, StepTracker, RerunButton]
  ServiceMap
  Tabs
    DiagnosisTab: HypothesisCard, UncertaintyPanel, ConsideredChangesList, ReviewBar, GeminiCallLog
    SignalsTab · TimelineTab
    ActionsTab: ActionCard, DryRunDiff, ApprovalDialog, VerificationStatus
  EvidenceDrawer
EvaluationPage: SummaryTable, RunTable, FailureList
AuditPage: AuditTable
```
Folders: `components/layout` (shell), `components/incident`, `components/evidence`, `components/ui` (shadcn: add with
`npx shadcn@latest add <name>`, don't hand-edit except `sonner.tsx`, pinned to dark).

## Checks
`npm run typecheck && npm run lint && npm run build` before every merge.
