# RootTrace UI rules

> Where this file and frontend/DESIGN.md disagree, DESIGN.md wins. This file will be brought in line after the incident board is built.

Read before changing anything in `frontend/`. Stack: Vite + React 19 + TypeScript, Tailwind v4,
shadcn/ui (radix, nova), react-router 7, TanStack Query. Node 20 (`.nvmrc`). Dark theme only.

## Tokens (`src/index.css`)
Nine colours, no others. There is no "AI" colour: AI status is shown by line style (below).

| Token | Hex | Tailwind | Use |
|---|---|---|---|
| ground | `#1B1E22` | `bg-ground`, `bg-background` | page, the rank-1 hypothesis block, code/log blocks |
| panel | `#23272C` | `bg-panel`, `bg-muted`, `bg-accent`*, `bg-popover` | nav, drawer, dialog, popovers, hover/selected fill |
| rule | `#343A41` | `border` (default), `border-rule` | all borders, inputs, section rules |
| ink | `#E8E4DC` | `text-foreground`, `text-ink` | body text |
| ink-muted | `#A09A90` | `text-muted-foreground`, `border-ink-muted` | secondary text, labels |
| accent | `#6CA0DC` | `bg-primary`, `text-primary` | primary buttons, links, incident IDs, focus ring |
| critical | `#E2574C` | `text-critical`, `destructive` | firing alerts, origin outline, contradicted |
| warning | `#D9A441` | `text-warning` | degraded, unsupported, partial coverage |
| healthy | `#5DB37E` | `text-healthy` | confirmed-by-remediation, verified action, verified citation chip |

\* shadcn's `accent` is its hover surface, **not** our brand accent; the brand accent is `primary`.
Never hard-code hex in components; add a token instead. Shared class maps live in `src/lib/statusStyles.ts`.

### Contrast (WCAG AA, checked)
- ink-muted: 5.99:1 on ground, 5.38:1 on panel, 4.11:1 on rule. So hover and selected fills use **panel**, never rule.
- critical: 4.54:1 on ground, 4.08:1 on panel and on a 10 % critical tint. So critical **text only sits on ground**:
  badges are outlines with no tinted fill, and on panels (drawer, dialog) critical goes on the outline and the text stays ink.
- Degraded banner: ink on a 10 % warning tint over ground is 11.1:1, and warning on it is 6.3:1.
- Primary button text (ground on accent) is 6.13:1.
- Rule against ground is 1.46:1, so a rule-coloured line never carries meaning alone, and no hypothesis status line uses it.
- Hypothesis status lines (non-text, 3:1 needed): ink-muted 5.99:1 on ground and 5.38:1 on panel; warning 7.44:1 and 6.68:1;
  healthy 6.54:1 and 5.88:1; ink 13.2:1 and 11.9:1.

## Type, shape and spacing
- Atkinson Hyperlegible (`font-sans`, `@fontsource/atkinson-hyperlegible`) for all interface text. It ships 400 and 700 only:
  use `font-normal` and `font-bold` (`font-medium` renders as 400, `font-semibold` as 700). Numbers are `tabular-nums` globally.
- JetBrains Mono (`font-mono`) **only** for log lines, queries, raw JSON/diff/telemetry values, evidence IDs and trace IDs.
  No mono on labels, badges, timestamps, hashes, service names or incident IDs.
- Sentence case everywhere. No ALL-CAPS labels, no " · " joins, no "→" in buttons or links.
- Radius 3px on controls (buttons, inputs, selects, badges, chips): `rounded-sm`/`md`/`lg` all resolve to 3px.
  Panels have radius 0: `rounded-xl` and above resolve to 0. No box-shadows; focus rings are the only ring.
- Tiles only on the incident board (see DESIGN.md). Everywhere else, sections (`components/layout/Section.tsx`) are separated by spacing and one rule line; a subsection has no rule.
- 8 px grid: use even Tailwind steps (`2`=8px, `4`=16px, `6`=24px, `8`=32px). Odd steps only inside shadcn primitives.

## Motion
- Only the drawer, dialog and popover open/close transitions remain. No hover transitions, entrance fades or skeleton pulse.
- `prefers-reduced-motion: reduce` turns every animation and transition off (`src/index.css`).

## Copy
- Buttons say what happens: "Request dry-run", "Approve rollback", "Confirm hypothesis 1", "Check hash chain".
  An action keeps its name through the flow: the button that opens the approval dialog and the dialog's submit
  both say "Approve rollback" (from `actionNoun()` in `src/lib/statusStyles.ts`).
- Icons only when they carry meaning (warning, check, shield, chevron for expand, external link). None beside headings.

## UX rules
- Every AI-written block shows the model as plain text ("Written by gemini-2.5-pro") and a status tag. Nothing AI-written is ever coloured "resolved" green.
- Every claim is a chip with an evidence ID; clicking it opens the raw item (EvidenceDrawer).
  Unverified chips are grey with a warning icon; unlisted IDs are dashed and neutral. Hallucinated citations never reach the UI; they are only counted in the Gemini call log.
  IDs wrapped in brackets in model text lose the brackets: "[E-L-001, E-M-006]" is two chips (`MechanismText`).
- Badges only where state needs attention: severity and status are coloured only for active incidents (resolved ones are
  muted text), coverage "Available" is plain text, and only Partial/Missing get an outline and icon.
- "What we don't know" is a visible panel, never a tooltip.
- Approve stays disabled until the dry-run has returned AND the user has typed the target name.
- Degraded mode shows a full-width amber banner: "Gemini unavailable — ranking below is rule-based only."
- No business logic in the browser: confidence, statuses and verification results come from the backend.

## Hypothesis status → line style
AI status is shown by the line around the rank-1 block and on the status tag, not by text colour.
The line hardens as trust grows. Text stays ink.

| Status | Line |
|---|---|
| Proposed | 1px dashed, ink-muted (only dashed vs solid separates it from Evidence-verified) |
| Evidence-verified | 1px solid, ink-muted |
| Human-confirmed | 2px solid, ink |
| Human-rejected | 1px solid, rule; muted text |
| Human-corrected | 1px solid, rule; muted text + note |
| Unsupported | 1px dashed, warning |
| Remediation-inconclusive | 1px dashed, warning |
| Confirmed-by-remediation | 1px solid, healthy: the ONLY green status (a human approved and telemetry recovered) |

The rank-1 hypothesis is the one large element on the diagnosis tab. Ranks 2 and below are one-line rows
that expand (`<details>`) to the same detail.

## Routes
`/` Inbox, `/incidents/:id?tab=diagnosis|signals|timeline|actions` (tab in URL, default diagnosis),
`/evaluation`, `/audit`, `*` 404.

## Data
`src/lib/config.ts`: `VITE_API_BASE_URL` (default "" → same-origin `/api`, dev proxy to :8000),
`VITE_USE_MOCKS` (default true → `src/mocks`). All fetching goes through `src/lib/api.ts` + TanStack Query.
Types in `src/types/` follow `contracts/schemas/`; never invent fields the backend doesn't send.

## Component tree
```
AppShell (TopNav, ModelBadge, UserMenu); Section, PageHeader
InboxPage: StatsStrip (one sentence), IncidentList → IncidentRow, AlertFeed → AlertRow, SubmitAlertDialog
IncidentWorkspacePage
  IncidentHeader [StatusBadge, StepTracker, RerunButton]
  ServiceMap
  Tabs
    DiagnosisTab: HypothesisCard (rank 1), HypothesisRow (rank 2+), UncertaintyPanel, ConsideredChangesList, ReviewBar, GeminiCallLog
    SignalsTab, TimelineTab
    ActionsTab: ActionCard, DryRunDiff, ApprovalDialog, VerificationStatus
  EvidenceDrawer
EvaluationPage: SummaryTable, RunTable, FailureList
AuditPage: AuditTable
```
Folders: `components/layout` (shell), `components/incident`, `components/evidence`, `components/ui` (shadcn: add with
`npx shadcn@latest add <name>`, don't hand-edit except `sonner.tsx`, pinned to dark, and the class strings that
remove shadows, rings, tinted fills and transitions in `badge`, `button`, `card`, `dialog`, `input`, `select`, `sheet`,
`skeleton`, `table`, `tabs` and `textarea`; re-apply those after any `shadcn add` that overwrites them).

## Checks
`npm run typecheck && npm run lint && npm run build` before every merge.
