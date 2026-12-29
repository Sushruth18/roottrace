# Hypocenter UI rules

The short version of [DESIGN.md](DESIGN.md). Where they disagree, DESIGN.md wins: fix this file.

Stack: Vite + React 19 + TypeScript, Tailwind v4, shadcn/ui (radix-nova), react-router 7, TanStack Query. Node 22 (`.nvmrc` at the repo root).

## Name and logo
- The product is Hypocenter. Every visible name and page title reads `PRODUCT_NAME` from `src/lib/brand.ts`; never type the name.
- The logo is `components/layout/Logo.tsx`: an `ink` trace with one spike and a `link` origin dot. Header, 404 page and tab icon only; 16px minimum, one dot of clear space, no other colours, effects or animation, never green.
- `public/favicon.svg` is the one file with raw hex outside the token blocks (it cannot read tokens).

## Theme and colour
- Light by default, dark through the theme switch. No System option; a saved `system` loads as light.
- Colours are `--rt-*` tokens in `src/index.css`, light under `:root, .light` and dark under `.dark`. Components use the token utilities (`bg-tile`, `text-ink-muted`, `text-critical-text`) or the shadcn names, never hex.
- `-text` tokens for coloured text, the base tokens for strokes and icons. Shared class maps live in `src/lib/statusStyles.ts`.
- Cobalt is the only action colour. Red and amber only when something is wrong.
- Green only for what a machine check or a remediation verified: verified chips, the Verified badge, and a fix confirmed by remediation. The remediation's green is a border and a check icon (trust line, finished tag, "Fix verified at …" under the title), never text. Never for AI-written text.
- Every text pair meets WCAG AA in both themes (DESIGN.md has the table).

## The street (every page but the 404)
- Pages are flat colour bands (`components/street/Band.tsx`) on a black ground line. The header is part of the page's band; `src/lib/pageBand.ts` holds each page's colour.
- One drawing per service. A building shakes only while an unresolved incident names it and it has a firing alert in that incident (`src/lib/street.ts`). When the alerts end it straightens and the card stays; never "fixed" or "verified" there.
- The ground picture on an incident is built by `src/lib/ground.ts` from the incident's services, the service map's edges and the answer: origin at the bottom, four layers at most, no star for a rejected or unsupported answer, healed only by a verified action. Nothing shakes there.
- The mended shop and the closed crack (`components/street/RepairScene.tsx`) are for a fix the backend verified, and for nothing else. Not verified and failed show it broken, unknown shows none.
- On a dark band in a light page, wrap the content in `.dark` so it takes the night values.
- The Inbox never promises an answer or a fix: "Investigation finished", "Closed earlier".
- Drawings add to the text, never replace it. No gradients, no glows. The logo never shows a crack.
- Evaluation: every number, count, date, model and label comes from the loaded report (`src/lib/evalView.ts`), for one to four systems. No explanations of our own, no invented reports outside tests: mock mode shows the bundled one. With several tries at each recording, say recordings and tries, and never call the answers failures. A system that names no cause is "Not judged", not a miss.
- Audit: the heading is the result of the check, and claims no more than the check does: it finds edited entries, not deleted newest ones. The line is solid only where the check has been.
- Reuse `Band`, `Label`, `StepRow`, `StreetTable`, `ServiceBlocks` and the `street` button size.

## Type
- Archivo for UI (wide cut for display, narrow for tables); JetBrains Mono only for evidence IDs, logs, queries, raw values and trace IDs.
- Nothing under 13px, chips and badges included. No `text-xs`.
- One `h1` per page and no skipped levels: h1 page or incident title, h2 sections and bands, h3 subsections. Headings wrap balanced.
- Sentence case. No ALL CAPS, no " · " joins, no arrows in buttons or links.
- Text from telemetry or people takes `wrap-anywhere` (plus `min-w-0` in flex). Wide tables and the service map scroll inside their own `ScrollBox`; the page never scrolls sideways.

## Shape and layout
- No tiles. Content stands on its band; flat 6px cards only for incidents, proof and the alerts of a running investigation. Parts under "More detail", of an action and the like use `components/incident/Part.tsx`.
- Controls have an 8px radius, and default buttons and inputs are 40px tall. Chips and badges have a 6px radius and are at least 24px tall.
- Flat; only the evidence drawer has a shadow.
- One focus ring, from `index.css`; components don't add their own. Dialog titles take first focus without a ring; the evidence drawer title keeps it.
- Controls have `touch-action: manipulation`; scroll areas contain their overscroll.

## Motion
- Short hover and press transitions (120 to 160ms); drawer 200ms in, 160ms out.
- Three authored animations: the alerts becoming the ground picture and the answer (its trust line closes last), driven by real SSE events, and the street (a building shakes once when its incident appears, then leans; it straightens once when its alerts end), and the shop being mended once when a fix is verified while the page is open. Nothing moves forever.
- `prefers-reduced-motion` turns it all off.

## Product rules
- Every AI-written block says "Written by <model>" (model from the API) and carries a status tag.
- The evidence drawer's wording is in `src/lib/explain.ts`. It says what the checks did and no more: they never read a claim, so nothing there says a claim was checked.
- Trust is the line under the answer's service name: dashed to solid to heavier, green only after remediation. Colour is never the only signal.
- Every claim carries its evidence ID, on a proof card or a chip, and opens the evidence drawer. Contradicting evidence says "Against", in red, and is never held back. Hallucinated citations never reach the UI.
- "What we don't know" is always visible, never a tooltip.
- An action has one row of steps (Dry-run, Approval, Running, Checking, Result) from the backend's status, one main button, and says "Nothing changes until a person approves it." while that is true.
- "Requires human approval" until a person decided, then "Approved by a person"; "Approval expired" once it ran out; none of these on a blocked or cancelled action. Say "Confirmed by remediation" once.
- A blocked action says the server's reason and that it is final. While the server says an action is not allowed any more (`still_allowed` false), show `not_allowed_reason` and no dry-run, Approve or Execute. Never work this out in the page. `newer_run_note` is ordinary text and takes nothing away.
- One row of steps per tab: with the investigation finished, the Actions tab shows only the action's.
- Approve stays disabled until the dry-run has returned and the target's name is typed.
- Degraded mode shows the amber banner with the reason.
- No business logic in the browser: statuses, confidence and verification come from the backend.
- Buttons say what happens ("Request dry-run", "Approve rollback") and keep that name through the flow.

## Routes and data
- `/` landing page (its own palette, facts in `src/landing/inc0030.ts`, one GET when a record is opened; DESIGN.md, Landing page), `/inbox` Inbox, `/incidents/:id?tab=diagnosis|signals|timeline|actions`, `/evaluation`, `/audit`, `*` 404.
- Evaluation, Audit and the service map are lazy chunks; keep the main chunk under 500 kB.
- `src/lib/config.ts`: `VITE_API_BASE_URL` ("" means same-origin `/api`, proxied to :8000) and `VITE_USE_MOCKS` (default true, `src/mocks`).
- All fetching goes through `src/lib/api.ts` and TanStack Query. Types follow `contracts/schemas/`; never invent fields.

## Components
- `components/ui` is shadcn (`npx shadcn@latest add <name>`). After an `add` that overwrites a file, re-apply our class changes (token colours, 13px minimum, radii).
- Folders: `layout`, `street`, `inbox`, `incident`, `evidence`, `actions`, `evaluation`, `audit`.

## Checks
`npm run typecheck && npm run lint && npm test && npm run build` before every merge.
