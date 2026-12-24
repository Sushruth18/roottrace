---
# gstack: design-md-format=spec
name: Hypocenter Control room
description: The landing page's street, used as a working tool. Flat colour bands, a black ground line and simple outlined drawings say what is shaking; one answer, sized like an answer, says why, with trust drawn as a line that hardens.
colors:
  floor: "#DDE2E7"
  tile: "#FFFFFF"
  tile-2: "#F1F3F5"
  line: "#B9C1CA"
  line-strong: "#5B6470"
  ink: "#0C0F13"
  ink-muted: "#48505A"
  cobalt: "#1747E0"
  cobalt-hover: "#0F38BD"
  on-cobalt: "#FFFFFF"
  link: "#1747E0"
  link-tint: "#E4EAFD"
  critical: "#B3261E"
  critical-text: "#9A1E17"
  critical-tint: "#FCE9E7"
  warning: "#875400"
  warning-text: "#7A4C00"
  warning-tint: "#FBF0DC"
  healthy: "#17703D"
  diff-bg: "#F1F3F5"
  diff-removed: "#48505A"
  diff-added: "#0C0F13"
  floor-night: "#0C0F13"
  tile-night: "#151A20"
  tile-2-night: "#1D232B"
  line-night: "#4E5967"
  line-strong-night: "#808C99"
  ink-night: "#EEF2F6"
  ink-muted-night: "#A7B1BE"
  cobalt-night: "#86A6FF"
  cobalt-hover-night: "#A3BCFF"
  on-cobalt-night: "#0C0F13"
  link-night: "#86A6FF"
  link-tint-night: "rgba(134, 166, 255, 0.12)"
  critical-night: "#FF7B72"
  critical-text-night: "#FF948C"
  critical-tint-night: "rgba(255, 123, 114, 0.16)"
  warning-night: "#F2B441"
  warning-text-night: "#F5C266"
  warning-tint-night: "rgba(242, 180, 65, 0.12)"
  healthy-night: "#5BD48C"
  diff-bg-night: "#0C0F13"
  diff-removed-night: "#A7B1BE"
  diff-added-night: "#EEF2F6"
  sky: "#B9C9FB"
  sun: "#FFD79A"
  on-sun: "#0C0F13"
  coral: "#F16F70"
  on-coral: "#0C0F13"
  paper: "#FFFFFF"
  fog: "#DDE2E7"
  rule: "#B9C1CA"
  edge: "#0C0F13"
  layer-1: "#2857CC"
  layer-2: "#1C46A8"
  layer-3: "#0D1A45"
  layer-3b: "#12265C"
  on-layer: "#FFFFFF"
  link-on-layer: "#86A6FF"
  solid: "#0C0F13"
  on-solid: "#FFFFFF"
  wall: "#FFFFFF"
  glass: "#C9D3F2"
  track: "#DDE2E7"
  drawn: "#0C0F13"
  glow: "#FFD79A"
  alarm: "#F16F70"
  awning: "#1747E0"
  door: "#142A6E"
  moon: "#FFE9C4"
  star: "#DFE6FF"
  sky-night: "#17234F"
  sun-night: "#3A2B12"
  on-sun-night: "#FFE2B3"
  coral-night: "#45191C"
  on-coral-night: "#FFC9C5"
  paper-night: "#0F1319"
  fog-night: "#1A2029"
  rule-night: "#3A4552"
  edge-night: "#04060A"
  layer-1-night: "#1F459F"
  layer-2-night: "#163682"
  layer-3-night: "#0B1638"
  layer-3b-night: "#122352"
  solid-night: "#FFD79A"
  on-solid-night: "#0C0F13"
  wall-night: "#CDD5EA"
  glass-night: "#31406F"
  track-night: "#2A3340"
typography:
  display:
    fontFamily: Archivo
    fontWeight: 780
    fontSize: 64px
    lineHeight: 0.95
    letterSpacing: -0.03em
    fontStretch: 118%
  count:
    fontFamily: Archivo
    fontWeight: 780
    fontSize: 104px
    lineHeight: 0.95
    letterSpacing: -0.03em
    fontStretch: 118%
  street-title:
    fontFamily: Archivo
    fontWeight: 800
    fontSize: 58px
    lineHeight: 0.98
    letterSpacing: -0.03em
    fontStretch: 112%
  street-heading:
    fontFamily: Archivo
    fontWeight: 800
    fontSize: 34px
    lineHeight: 0.98
    letterSpacing: -0.02em
    fontStretch: 112%
  street-card-title:
    fontFamily: Archivo
    fontWeight: 800
    fontSize: 28px
    lineHeight: 1.1
    letterSpacing: -0.02em
    fontStretch: 112%
  h1:
    fontFamily: Archivo
    fontWeight: 780
    fontSize: 28px
    lineHeight: 1.15
    letterSpacing: -0.03em
    fontStretch: 108%
  h2:
    fontFamily: Archivo
    fontWeight: 700
    fontSize: 15px
    lineHeight: 1.3
  lede:
    fontFamily: Archivo
    fontWeight: 450
    fontSize: 20px
    lineHeight: 1.45
  body:
    fontFamily: Archivo
    fontWeight: 400
    fontSize: 15px
    lineHeight: 1.5
    fontFeature: tnum
  data:
    fontFamily: Archivo
    fontWeight: 400
    fontSize: 14px
    lineHeight: 1.4
    fontStretch: 92%
    fontFeature: tnum
  label:
    fontFamily: Archivo
    fontWeight: 700
    fontSize: 13px
    lineHeight: 1.3
  mono:
    fontFamily: JetBrains Mono
    fontWeight: 500
    fontSize: 13px
    lineHeight: 1.5
    fontFeature: tnum
rounded:
  chip: 6px
  control: 8px
  tile: 18px
  full: 9999px
spacing:
  xs: 4px
  sm: 8px
  md: 16px
  lg: 24px
  xl: 32px
  2xl: 48px
  gap: 16px
  tile-pad: 24px
  row: 36px
  drawer: 480px
components:
  tile:
    backgroundColor: "{colors.tile}"
    borderColor: "{colors.line}"
    rounded: "{rounded.tile}"
    padding: "{spacing.tile-pad}"
  button-primary:
    backgroundColor: "{colors.cobalt}"
    textColor: "{colors.on-cobalt}"
    rounded: "{rounded.control}"
    height: 40px
  button-primary-hover:
    backgroundColor: "{colors.cobalt-hover}"
  button-secondary:
    borderColor: "{colors.line-strong}"
    textColor: "{colors.ink}"
    rounded: "{rounded.control}"
    height: 40px
  button-secondary-hover:
    backgroundColor: "{colors.tile-2}"
  input:
    borderColor: "{colors.line-strong}"
    backgroundColor: "{colors.tile}"
    rounded: "{rounded.control}"
    height: 40px
  chip-verified:
    borderColor: "{colors.healthy}"
    textColor: "{colors.ink}"
    rounded: "{rounded.chip}"
    height: 24px
  chip-unverified:
    borderColor: "{colors.line-strong}"
    textColor: "{colors.ink}"
    rounded: "{rounded.chip}"
    height: 24px
  chip-contradicting:
    borderColor: "{colors.critical}"
    textColor: "{colors.ink}"
    rounded: "{rounded.chip}"
    height: 24px
  badge-critical:
    backgroundColor: "{colors.critical-tint}"
    textColor: "{colors.critical-text}"
    rounded: "{rounded.chip}"
    height: 24px
  badge-warning:
    backgroundColor: "{colors.warning-tint}"
    textColor: "{colors.warning-text}"
    rounded: "{rounded.chip}"
    height: 24px
  badge-verified:
    borderColor: "{colors.healthy}"
    textColor: "{colors.ink}"
    rounded: "{rounded.chip}"
    height: 24px
  evidence-drawer:
    backgroundColor: "{colors.tile}"
    borderColor: "{colors.line-strong}"
    width: "{spacing.drawer}"
  nav-link:
    textColor: "{colors.ink-muted}"
  nav-link-active:
    textColor: "{colors.ink}"
---

# Hypocenter Control room

The approved preview is `~/.gstack/projects/Sushruth18-roottrace/designs/design-system-20261215/preview.html`. Every value in the front matter comes from that page's CSS. Its contrast table is computed live from the same tokens.

## Overview

**Creative North Star:** the landing page's street, used as a working tool. The shop's seven services are seven buildings on one street. What is shaking leans, and a crack leads down from it to the incident. The answer is the biggest thing on its page, and trust is a line you can see harden.

**One look for the landing page and the app** (decided by SK, 2026-12-24): big Archivo headings, flat colour bands, a black ground line, 5px outlines and simple drawings. Dark is the same street at night. The approved pages are in `docs/design/app-street/`. They are being built one at a time:

| Page | Reference | State |
|---|---|---|
| Header and shared parts | all five files | built |
| Inbox | `inbox.html` | built (see The street) |
| Incident, Evaluation, Audit | `incident.html`, `evaluation.html`, `audit.html` | not yet: they have the new header, and keep the control-room layout described below until they are rebuilt |

**Product context:** Hypocenter turns a Kubernetes alert storm into one incident with a ranked, cited, verified root cause and a remediation a person approves. It is used by SREs and on-call engineers. It is a hackathon prototype for Code Red 2026 (PS-02), shown to judges, most likely on a projector. Never describe it as autonomous or production-ready.

**Mode per surface:**
- Incident board: operate. It is dense and scannable, and the answer leads.
- Evidence drawer and tables: read. They show raw values, mono and full sentences.
- The opening storm collapse: experience. This is the one authored moment.
- Inbox: operate. The street says at a glance what is shaking; the cards, the table and the alerts say it in words.
- Evaluation and audit: operate, as plain pages without tiles, until they are rebuilt.

**What the user wants remembered, in this order:**
1. **Storm to one answer.** A flood of alerts collapses into one ranked root cause. This is the visual and motion centrepiece.
2. **Trust you can see.** Once the answer appears, its citations and its dashed-to-solid trust line make it believable at a glance.

**Key characteristics:**
- Light by default. Flat, light bands hold up under a projector, where dark greys wash into one surface.
- Full-width bands of one flat colour, stacked. A band is never a gradient, and the band with the drawing ends on the ground line.
- On the incident page, a bento board sized by importance. The answer tile spans the left seven columns, and the service name is set at 64px.
- Archivo in a wide cut for display and in a narrow cut for tables. It is one family whose width carries the hierarchy, not its weight alone.
- There is no "AI colour". An AI-written answer is ink on a tile with a dashed line. It earns solid, heavier and finally green lines through checks and people.
- Cobalt is the only colour for action. Red and amber appear only when something is wrong.

## Colors

**Strategy:** the bands carry the colour, and the text on them is ink or white. Cobalt marks what you can act on. Critical and warning mark faults. Green marks only what has been verified.

**Light or dark:** light by default, because the demo runs on a projector in a lit room. A projector lifts blacks and crushes dark greys, so a dark board loses its tile structure (checked with the preview's projector filter: contrast 60%, brightness 110%). Control room night is the same system with a second set of values, offered through the theme switch. Night is the same street after dark: the same drawings and bands, with a moon over the Inbox on wide windows. The `-night` keys in the front matter are the `.dark` values of the same tokens. They are not separate colours to use directly.

### Tokens and how they map to shadcn

CSS variables are named `--rt-<token>` and defined twice: under `:root, .light` and under `.dark`. They sit outside `@layer base` and are mapped through `@theme inline`, the Tailwind v4 pattern shadcn uses. Components use the shadcn names or `--rt-*`, never hex.

| shadcn variable | Points at | Note |
|---|---|---|
| `--background` | `--rt-floor` | The floor shows only in the gaps between tiles |
| `--foreground` | `--rt-ink` | |
| `--card`, `--popover` | `--rt-tile` | |
| `--primary` / `--primary-foreground` | `--rt-cobalt` / `--rt-on-cobalt` | Primary buttons only |
| `--secondary`, `--muted`, `--accent` | `--rt-tile-2` | shadcn's `--accent` is a hover surface, not the brand colour |
| `--muted-foreground` | `--rt-ink-muted` | |
| `--destructive` | `--rt-critical` | |
| `--border` / `--input` | `--rt-line` / `--rt-line-strong` | |
| `--ring` | `--rt-link` | |

Expose the rest through `@theme inline` as `--color-cobalt`, `--color-link`, `--color-link-tint`, `--color-critical`, `--color-critical-text`, `--color-critical-tint`, `--color-warning`, `--color-warning-text`, `--color-warning-tint`, `--color-healthy`, `--color-floor`, `--color-tile`, `--color-tile-2`, `--color-line`, `--color-line-strong`, `--color-ink`, `--color-ink-muted`, `--color-diff-bg`, `--color-diff-removed` and `--color-diff-added`. You then get utilities such as `bg-critical-tint` and `text-warning-text`.

**The street's colours** (from `docs/design/app-street/`, defined as `--rt-*` beside the others and exposed the same way: `bg-sky`, `text-on-sun`, `bg-layer-3`, …)

| Token | Where |
|---|---|
| `sky` | The band of the Inbox and the incident pages, header included. Its text is `ink` |
| `sun` / `on-sun` | The Evaluation band |
| `coral` / `on-coral` | A band or card for what went wrong |
| `paper`, `fog` | Plain bands under the drawing. Text `ink`, rules `rule` |
| `layer-1`, `layer-2`, `layer-3`, `layer-3b` / `on-layer` | Under the ground: the band with the cracks, and the cards on it. `layer-3` is the Audit band too. Links and focus rings there are `link-on-layer` |
| `edge` | The ground line |
| `solid` / `on-solid` | The strongest button on a coloured band |
| `drawn`, `glow`, `alarm`, `awning`, `door`, `moon`, `star` | Drawings and the labels on dark cards. One value for both themes: a sign, an alarm and an outline look the same at night |
| `wall`, `glass`, `track` | Drawings too, dimmed at night |

A `Band` sets its own text colour, link colour and focus ring, so what is inside takes them with `currentColor` and never needs to know which band it is on. The landing page keeps its own `--rt-land-*` palette and does not change with the theme. Page background, tiles and their text keep the values above, so the pages not rebuilt yet read as before.

**Values that were hard-coded and are now tokens:**
- `#9A1E17` becomes `critical-text`.
- `#7A4C00` becomes `warning-text`.
- The badge backgrounds become `critical-tint` and `warning-tint`.
- The current-row highlight becomes `link-tint`.
- The diff colours become `diff-bg`, `diff-removed` and `diff-added`.
- Shadows become `--rt-shadow-raise` and `--rt-shadow-drawer`. Light: `0 10px 24px -14px rgba(15,19,24,.35)` and `-24px 0 48px -28px rgba(15,19,24,.45)`. Night: `0 12px 28px -14px rgba(0,0,0,.7)` and `-24px 0 48px -24px rgba(0,0,0,.75)`.

The only hex left anywhere is inside the token blocks (light, night, and the landing page's fixed palette), and in `public/favicon.svg`, which cannot read tokens (see Name and logo).

### Roles

- **Cobalt** (`cobalt`, `link`): primary buttons, links, incident IDs, the focus ring and the step tracker's finished and current steps and filled line. In night it is lightened to `#86A6FF`, the same as `link`, and its button text turns dark (`on-cobalt-night`): 8.15:1.
- **Critical** (`critical`, `critical-text`, `critical-tint`): firing alert counts, the likely-origin node and its label, error edges on the map, and contradicting evidence (chip border, Contradicts badge, error span rows). `critical` is for strokes and icons. `critical-text` is for text, because it is darker in light and lighter in night so small text stays at 4.5:1 or better.
- **Warning** (`warning`, `warning-text`, `warning-tint`): alerting nodes, unsupported and inconclusive trust lines, the "What we don't know" heading, the degraded banner, and citations that are not verified.
- **Green** (`healthy`): see below.
- **Night tints** are rgba, so they sit on any tile. Their alphas are kept low (0.12 to 0.16) so ink on top stays at 12:1 or better.

### Green, defined

**Green means verified by a machine check or by remediation. It is never used for AI-written text.**

It appears in exactly three places:

1. **Verified citation chips.** The chip's border and check icon are green once the citation verifier has confirmed that the evidence ID exists and backs the claim. The ID text stays ink.
2. **The Verified badge** in the evidence drawer. It shows when every citation of that item passed the check. The border and icon are green and the label is ink.
3. **The confirmed-by-remediation trust line**, the 3.5px solid green line on the answer tile, plus the matching status tag and the action card's finished message (its 3.5px left border and check icon; its text stays ink). It appears only after the executor ran the approved action and the post-check showed the symptom gone.

Never green:
- Any text, including a hypothesis, summary, lede or claim, whoever wrote it.
- The proposed, evidence-verified or human-confirmed states.
- Buttons, toasts, "resolved" labels, healthy-looking charts and quiet map nodes.

A quiet service is neutral (`line-strong`), not green. If green shows up anywhere else, it's a bug.

### Contrast, both themes

Targets, set for a projector:
- Ink at least 12:1.
- Muted text at least 6:1 on tiles.
- All other text at least 4.5:1 (WCAG AA).
- Lines that carry meaning, and focus rings, at least 3:1.
- Night tile edges at least 2.5:1 against the floor, and at least 2:1 after the projector filter.

Tints are composited onto the tile before measuring. **Every pair passes in both themes.** The preview recomputes this table from the live tokens.

| Pair | Target | Light | Night |
|---|---|---|---|
| Ink on tile | 12 | 19.21 | 15.55 |
| Ink on tile 2 | 12 | 17.27 | 14.06 |
| Ink on floor | 12 | 14.73 | 17.07 |
| Muted on tile | 6 | 8.17 | 8.06 |
| Muted on tile 2 | 6 | 7.34 | 7.29 |
| Muted on floor (incident header meta) | 4.5 | 6.27 | 8.85 |
| Ink on warning tint (degraded banner) | 12 | 17.01 | 12.35 |
| Link and incident ID on tile | 4.5 | 6.97 | 7.42 |
| Incident ID on floor | 4.5 | 5.34 | 8.15 |
| Button text on cobalt | 4.5 | 6.97 | 8.15 |
| Button text on cobalt hover | 4.5 | 9.05 | 10.24 |
| Critical text on tile | 4.5 | 8.16 | 8.22 |
| Critical text on critical tint (badge) | 4.5 | 6.98 | 6.37 |
| Warning text on tile | 4.5 | 7.34 | 10.65 |
| Warning text on warning tint (badge) | 4.5 | 6.50 | 8.46 |
| Ink on link tint (current row) | 12 | 15.99 | 12.61 |
| Diff added on diff background | 12 | 17.27 | 17.07 |
| Diff removed on diff background | 6 | 7.34 | 8.85 |
| Trust line, proposed and verified (muted) | 3 | 8.17 | 8.06 |
| Trust line, human-confirmed (ink) | 3 | 19.21 | 15.55 |
| Trust line, confirmed-by-remediation (healthy) | 3 | 6.14 | 9.36 |
| Trust line, unsupported (warning) | 3 | 6.37 | 9.48 |
| Origin outline and error edges (critical) | 3 | 6.54 | 6.94 |
| Origin outline on its tint | 3 | 5.59 | 5.38 |
| Line strong (inputs, disabled, quiet nodes) | 3 | 6.00 | 5.11 |
| Focus ring | 3 | 6.97 | 7.42 |
| Cobalt fill against tile | 3 | 6.97 | 7.42 |
| Tile edge against floor | none light, 2.5 night | 1.40 | 2.70 |
| Tile edge against floor, projector filter | none light, 2 night | 1.26 | 2.10 |
| Tile against floor | none | 1.30 | 1.10 |
| Tile against floor, projector filter | none | 1.21 | 1.12 |
| Line against tile (table rules) | none | 1.82 | 2.46 |

**On the street.** Text needs 4.5:1 or better on every band; focus rings need 3:1.

| Pair | Light | Night |
|---|---|---|
| Ink on sky | 11.72 | 13.43 |
| On-sun on sun | 14.12 | 10.94 |
| On-coral on coral | 6.63 | 10.23 |
| Ink on paper | 19.21 | 16.56 |
| Ink on fog | 14.73 | 14.55 |
| Muted on paper / fog / sky | 8.17 / 6.27 / 4.98 | 8.58 / 7.54 / 6.96 |
| Link on paper / fog | 6.97 / 5.34 | 7.90 / 6.95 |
| Critical text on paper / fog / sky | 8.16 / 6.26 / 4.98 | 8.75 / 7.69 / 7.10 |
| White on layer 1 / layer 3 | 6.31 / 16.79 | 8.71 / 17.71 |
| Drawn on glow / alarm (signs, labels) | 14.12 / 6.63 | the same |
| Focus ring on sky / sun / layer 3 | 4.25 / 5.12 / 7.13 | 6.41 / 5.81 / 7.51 |

The `alarm` crack on `layer-1` is 2.18:1 in light, and an `alarm` block on `paper` 2.90:1. Both are drawings beside text that says the same thing, so neither is the only sign.

**How the tiles stay separate:**
- **Light:** the white fill carries the separation, helped by the raise shadow.
- **Night:** the tile and floor are nearly the same (1.10:1), so the edge does the work. `line-night` was raised from `#313A45` (1.67:1) to `#4E5967` (2.70:1, or 2.10:1 under the projector filter). It is the same token as the table rules, which land at 2.46:1 on a tile: visible but not heavy.

## Typography

**Faces:**
- **Archivo** (Omnibus-Type, OFL 1.1) for UI, display and data. It is a grotesque with a variable width axis from 62 to 125. The wide cut (118%) gives the service name and the storm count presence at a distance without going ultra-bold. The narrow cut (92%) fits more columns into tables without shrinking the size.
- **JetBrains Mono** for logs, queries, raw values, evidence IDs and trace IDs only. Its 0/O and 1/l/I are distinct, which matters for IDs read aloud from a projector.

**Loading:**
- Install `@fontsource-variable/archivo` and import `@fontsource-variable/archivo/wdth.css`. That file carries both the wdth and wght axes, and registers the family as `"Archivo Variable"`.
- Install `@fontsource-variable/jetbrains-mono` and import `@fontsource-variable/jetbrains-mono/wght.css`. It registers the family as `"JetBrains Mono Variable"`.
- Set `--font-sans: "Archivo Variable", ui-sans-serif, sans-serif` and `--font-mono: "JetBrains Mono Variable", ui-monospace, monospace`.
- Both are bundled by Vite, so the app makes no font request off the machine and works offline.
- Remove the Atkinson Hyperlegible imports.
- `tabular-nums` stays global.

**Roles** (sizes and weights are in the front matter):

| Role | Where |
|---|---|
| street-title (`clamp(36px, 4.6vw, 58px)`, 800, 112% width) | A rebuilt page's h1, in its band. Utility `type-street-title` |
| street-heading (`clamp(26px, 2.7vw, 34px)`) | The h2 of a plain band |
| street-card-title (`clamp(22px, 9cqi, 28px)`, by the card's width) | The h2 of an incident's card |
| display (64px, 780 weight, 118% width) | The service name on the answer tile, and only there |
| count (104px) | The alert storm count while firing, then "1 incident" |
| h1 (28px, 108% width) | Incident title, until that page is rebuilt |
| h2 (15px, 700) | Tile headings |
| lede (20px, 450) | The hypothesis sentence under the service name |
| body (15px) | Everything else |
| data (14px, 92% width) | Tables, the alert list, the drawer's raw tables |
| label (13px, 700) | Small headings ("Supporting evidence (5)"), badges, tags |
| mono (13px, chips too) | Evidence IDs, log lines, diffs, span names, attributes |

**Rules:**
- The display size is `clamp(36px, 12vw, 64px)`: it stays 64px from 540px up and shrinks on narrow screens so service names never break mid-word.
- The minimum text size is 13px, so nothing goes thin on a projector. That covers chips, badges, tags, table meta, tooltips and the service map's labels at every width. There is no `text-xs` (12px) anywhere.
- On the street, body text is 16 to 20px, table text 16px, labels and table headings 14px.
- Body weight never drops below 400.
- Muted text is never lighter than `ink-muted`.
- Sentence case everywhere. No ALL CAPS, no " · " joins, no arrows in buttons or links.

**Heading levels:** one `h1` per page and no skipped levels. Size follows the role above, not the level.

| Level | Where |
|---|---|
| h1 | The page title (`PageHeader`) on plain pages; the incident title on the incident page |
| h2 | A section on a plain page; a tile's heading on the board; the answer tile's service name (display), the Investigating and run-ended tiles' headings and the "No investigation yet" note; the heading of the Signals, Timeline and Actions tabs; the evidence drawer's ID |
| h3 | A subsection inside an h2: "What we don't know" in the answer tile, the Signals groups, the action's dry-run and progress, the drawer's parts |

Nothing goes below h3. Dialogs have their own h2 title.

**Long strings:**
- Text that comes from telemetry or people (alert names and summaries, service names, incident titles) takes `wrap-anywhere`, so an unbroken 80-character string wraps instead of widening the page.
- Use `wrap-anywhere`, not `break-words`: only `wrap-anywhere` lets a flex item or table cell shrink below the longest word. A flex item also needs `min-w-0`.
- Tables that are still too wide scroll inside their own box; the page never scrolls sideways. A grid around such a table needs `grid-cols-1` or `min-w-0`, or the table stretches it.
- **Scroll boxes and the keyboard** (`ScrollBox`, used by the shared `Table`, the drawer's raw tables, the audit, verification and diff boxes): only while the content really overflows (measured, re-measured on resize and on new content) is the box `tabindex="0"`, `role="region"` and labelled "<name>, scrolls sideways", the name coming from the table's label or caption when none is given. A box that fits is a plain div: no tab stop, no landmark. Inside an overflowing box, Left and Right scroll it 40px (instantly under reduced motion) and the key goes no further, so it never steps the evidence drawer. With a modifier, or in a control that uses arrows itself, the key is left alone.
- Applied so far: the inbox (alert feed and incident table). The incident and evaluation pages don't follow it yet.

## Layout

**Incident board:** a 12-column grid with 16px gaps, inside the 1480px max-width page with 24px side padding. Rows: `auto auto 1fr auto`.

| Tile | Columns | Rows |
|---|---|---|
| Answer (rank 1) | 1 to 7 | 1 to 3 |
| Alert storm | 8 to 12 | 1 |
| Service map | 8 to 12 | 2 |
| Rank 2 (collapsed disclosure) | 8 to 12 | 3 |
| Evidence table | 1 to 8 | 4 |
| Proposed action | 9 to 12 | 4 |

- Rows 1 and 2 hug their content. The rank 2 tile hugs its content too: row 3 takes whatever extra height the answer adds, and the floor shows below the right column. The service map never stretches and its graph sits right under its heading.
- "What we don't know" is a section inside the answer tile, under the evidence lists, with a top rule and a warning heading. It is always visible, never a tooltip.
- The answer's review block (note field, Confirm, Correct, Reject) is ordinary content, the last part of the tile, resting at its bottom (`margin-top: auto`). It is never sticky or fixed, at any width, so it never covers the service name or anything else. A small "Review" text button at the right end of the "Rank 1 of 2" row scrolls to it and focuses its first control (instant scroll under reduced motion). It shows only while the review controls exist.
- The incident title takes the room up to the Re-run button and wraps cleanly; the button drops below it only when less than 20rem is left. No `ch` cap on the title.

**While the storm is firing:**
- The storm tile spans all 12 columns in row 1, and the alert list flows in two columns.
- An "Investigating" tile holds the answer's slot (columns 1 to 7, rows 2 to 3). It has a dashed border and a "Not ready" tag, and walks the real `InvestigationStatus` steps: collecting (counting up the evidence items), scoring, gemini, verifying.
- The map sits beside it (columns 8 to 12, rows 2 to 3), and its nodes take the warning outline as their alerts arrive.
- The answer and rank 2 are hidden until the collapse.

**Density:** table rows are 36px, and tile padding 24px, the answer tile included (it was 32px). Below 1100px the board becomes one column in the order answer, storm, map, rank 2, evidence, action. While firing it is storm, investigating, map.

**Rebuilt pages** (the Inbox today) are full-width bands stacked without gaps: the page's own colour with the header, the h1 and the drawing, ending on the ground line; then `layer-1` with its `layer-3` cards; then `paper` and `fog` bands with ruled tables and lists. Content sits in one column (`StreetColumn`): 1280px at most, `clamp(20px, 4vw, 50px)` at the sides. `BANDS` in `src/lib/pageBand.ts` says which colour each page has and whether it is rebuilt.

**Pages not rebuilt yet** (evaluation, audit, 404): plain sections on the floor colour, ruled tables, no tiles, under a header in the page's colour that ends on the ground line.

## Elevation & Depth

- **Bands and cards are flat:** no shadow, no border. The colour change is the edge.
- **Flat by default.** Tiles have a 1px `line` border and no shadow at rest.
- **Hover:** a tile that is not the answer lifts with `--rt-shadow-raise` over 160ms.
- **Evidence drawer:** `--rt-shadow-drawer` (an offset shadow to the left) and a 1.5px `line-strong` left border. Nothing behind it is dimmed.
- The answer tile draws no border of its own: its trust line is the border (see Components).
- No glows, no zero-offset blurs, no gradients, no glass.

## Shapes

- **Outlines in drawings are 5 units** in `drawn`, mitred, on flat fills.
- **Ground line:** 6px of `edge`, the full width of the window.
- **Cards on the street, street buttons:** 6px radius. Labels 4px.
- **Tile radius 18px.** The answer's trust line is inset 1.5px with radius 17px, so it follows the tile.
- **Control radius 8px:** buttons and inputs, including the header's 44px icon buttons (user menu, theme switch).
- **Chip and badge radius 6px.**
- **Map nodes:** 7px in viewBox units.
- **Circles** only for pipeline step dots and the logo's origin dot.

## Components

### The street

The Inbox's drawing (`src/components/street/`, rules in `src/lib/street.ts`).

- **One building per service**, always the same drawing, with its name on its sign: gateway an arch, order a shop with an awning, payment a bank, inventory a warehouse, catalog a tall house, auth a tower with a keyhole, postgres a tank.
- **A building shakes** when an unresolved incident names its service **and that service still has a firing alert in that incident**. Then it leans, has an alarm on it, and a crack runs from it down to that incident's card. Every other building stands straight. An incident stays open for 10 quiet minutes after its alerts end, so status alone would keep the street shaking after the trouble has stopped.
- **When the alerts have stopped** the building straightens, the crack closes from the bottom up, and the card stays with "The alerts have stopped. It closes by itself after 10 quiet minutes." (`AUTO_CLOSE_GRACE_MIN` mirrors `DEFAULT_AUTO_CLOSE_GRACE` in `backend/app/investigations/service.py`; a test compares the two.) Never "fixed" or "verified" here: the list API does not say so.
- **The words come from the same rule as the drawing.** The h1 is "5 of 7 parts are shaking.", "All 7 parts are shaking." or "Everything is standing still.", which can be true while an incident is open. The sentence under it counts the open incidents. "An answer ready" is said only of `diagnosed` incidents. No cause is named: the list API has none.
- **When it can't be known** (the alerts did not load, or a list is cut off) it says less instead of guessing: "At least 2 of 7 parts are shaking." or "1 open incident." When a refresh of either list fails, the street stays and a line says it is old. The alert list holds the newest 100, so from 80 rows up the Inbox also asks for the firing ones on their own.
- **Order:** incidents with an answer first, then the newest. A building stands over the newest incident its service has a firing alert in, else the newest open incident that names it. Two incidents that share a service both keep their card; each card names its services in words.
- **More than three open incidents:** the cards become a plain grid, without cracks. The buildings still lean and stand by the same rule.
- **Crack colour:** `glow` under an incident with an answer, `alarm` under one without. The card's label says the same.
- **Up to 900px** (1180px when the groups need more room) all seven buildings stand in one row and the cards stack below. Each crack keeps its building's place and passes behind the cards above its own.
- **Names are never under 13px.** Where a building is too small for its sign, the sign is left blank and the name stands under the ground line below it. On phones under about 385px wide every other name stands one line lower, so they never touch.
- **Screen readers** get a list of the seven services, each "gateway, shaking" or "auth, standing still". Cracks, moon and small blocks are hidden from them; the text says the same.
- **Small blocks** (`ServiceBlocks`): one per service, always in street order. Those that shook are `alarm` and full height, the others `track` and half height, with the names in text below.

### Bands, labels, buttons and tables on the street

- **`Band`**: a flat colour (`sky`, `sun`, `coral`, `paper`, `fog`, `layer-1`, `layer-3`), its text, link and ring colours, and with `ground` the ground line.
- **`Label`**: 14px, 700, 4px radius. `alarm` for Critical, `glow` for Diagnosed, `white` for Open, a `glow` outline for Warning, a white outline for the rest, dashed while investigating. For dark cards.
- **Buttons**: `size="street"` is 46px tall with 16px text. `variant="line"` is a 2px outline in the band's text colour, `variant="chalk"` white on a dark card, `variant="solid"` the strongest one on a coloured band. `variant="band"` is the header's quiet icon button.
- **`StreetTable`**: 16px text, a 3px rule under 14px headings, 1px `rule` between rows. Up to 700px each row stacks into a block, so nothing scrolls sideways; it keeps its table roles.

### Header

- It is part of the page's band: the same colour, no line of its own. On a page not rebuilt yet it ends on the ground line. It stays at the top while the page scrolls.
- The logo and name (20px), Inbox, Evaluation and Audit (17px; the current page is 800 weight with a 4px bar under it, and `aria-current`), then the model on incident pages, the theme switch and the account, 44px each.
- Below 768px the menu takes its own row; below 640px so does the model.

### Name and logo
- **Name:** Hypocenter. One capital letter, "-center" spelling. Every visible name and every page title reads it from `PRODUCT_NAME` in `src/lib/brand.ts`; `index.html` gets it at build time. Never type it anywhere else.
- **Meaning:** a seismic trace with one spike, and a dot below it. The spike is what people see (the alert storm); the dot is where it started (the root cause).
- **Shapes:** `components/layout/Logo.tsx`, a 24-unit viewBox: the trace `M1.5 12.2H7l5-8.8 5 8.8h5.5` (no fill, 3 stroke, miter limit 6, butt ends) and the dot at 12, 18.4, radius 3. Use the component; never redraw them.
- **Colours:** the trace is `ink` (it takes the text colour around it), the dot is `link` (`link-on-layer` on a dark band), in both themes. The browser tab icon (`public/favicon.svg`) is the same mark in white on a cobalt `#1747E0` square with 7/32 corners, and `public/apple-touch-icon.png` (180px) is rendered from it with square corners, because iOS rounds them itself. No other colours.
- **Size:** 16px minimum. 28px in the headers of the app and the landing page (with the name at 20px), 40px on the 404 page.
- **Clear space:** one dot (a quarter of the logo's size) on every side, with nothing else inside it.
- **Where:** the app's header, the landing page's header, the 404 page, the tab icon and the share image, nowhere else. The app has no loading screen of its own today; if one is added, it may show the logo too.
- **Header:** the logo, then the name in the wordmark style (20px, 700, the band's text colour, underline on hover), as one link to the landing page (`/`), in the app and on the landing page alike. The Inbox is reached from the nav's Inbox link. Its accessible name is the name; the svg is `aria-hidden`. The logo is moved down 0.5px so it overhangs the name's cap height and baseline equally. At 390px both still fit on the header's first row. Should they ever not fit, show the logo alone and keep the name as the link's accessible name.
- **Don't:** no other colours, no effects (shadow, glow, gradient, outline) and no animation. Never green. No blast imagery: no shock rings, rays, cracks or explosions. The street and the landing page may show cracks; the logo never does.

### Tile
- White (night: `tile-night`) with a 1px `line` border, 18px radius and 24px padding.
- Its heading is h2 at the top left, with any meta (for example "Window 15:30 to 15:44 IST") at the top right in muted label size.

### Answer tile and the trust ladder
- The tile's border is an SVG rect drawn over it, so the dash pattern, width and colour can animate.
- A meta row at the top holds "Rank 1 of 2", the status tag and "Written by <model>". The model name comes from the API, never hard-coded.
- Below it: the service name (display), with the category and confidence beside it, bottom-aligned to it, then the explanation.
- **The explanation, split after its first sentence:** the first sentence is the lede (20px), and the rest follows directly below it (6px) at body size, 15px, always in full: it is never clamped or collapsed. The split uses `Intl.Segmenter` (sentence granularity), so a version ("1.5.0"), a time ("12:21:51Z") or a decimal never ends a sentence, and no word is changed or dropped. It is kept only when it is certain: the first part ends on `.`, `?` or `!`, the second starts with a capital letter and not with an evidence ID or a bracket, and the boundary is not inside an ID or a dotted or coloned number. Otherwise (one sentence, no `Intl.Segmenter`, an uncertain boundary) the whole explanation is the lede, as before. Only the answer tile splits; rank 2 rows keep one paragraph.
- Then "Supporting evidence (n)" and "Contradicting evidence (n)". Each claim is a chip with its evidence ID followed by the claim text.
  - Supporting evidence shows its first 3 items and a "Show all N" text button (`aria-expanded`, `aria-controls` on the list) when there are more; pressed, it shows them all and reads "Show first 3".
  - Contradicting evidence is never collapsed, nor is "What we don't know".
- Then the confidence breakdown, "Why cause, not correlation" and "Confirm by", then "What we don't know", then the review block. The "Review" text button sits at the right end of the meta row.
- **The fold:** the order and spacing (24px padding, 16px gaps, 6px between evidence rows) put the service, cause, confidence, lede and first supporting item inside a 1280×640 window for a short explanation (the S7 answer: first item ends at y≈621). For long live answers this is not a requirement: the explanation is never clamped and the lede token stays 20px. Decided by Sushruth, 2026-12-22.

| Status | Line |
|---|---|
| proposed | 2px dashed (9 7), `ink-muted` |
| evidence_verified | 2px solid, `ink-muted` |
| human_confirmed | 3.5px solid, `ink` |
| human_corrected | 3.5px solid, `ink`, never green. Tag "Human-corrected"; the corrected service and category take the answer's place, with the original struck through |
| confirmed_by_remediation | 3.5px solid, `healthy` (one of green's three places) |
| unsupported, remediation_inconclusive | 2px dashed, `warning` |
| human_rejected | 1.5px solid, `line-strong`; the service name and lede go muted |

Each state also has a text tag in the meta row, with the same border and the state's name. Colour is never the only signal.

### Failed re-run
- When the latest run ended without an answer (failed, or degraded with no hypotheses), the answer slot shows that run's failure tile first, then the earlier run's answer below it.
- The earlier run is the newest other run that finished done or degraded, from `GET /api/incidents/{id}/investigations`, with its detail from `GET /api/investigations/{id}`. Nothing is fetched unless the latest run ended without an answer.
- The earlier answer is the same answer tile, read-only: a first line "From the earlier run, started <IST time>", its own status tag, trust line, "Written by" and "What we don't know", and **no Review button and no review or approval controls**. Its accessible name is "Earlier answer, hypothesis 1", so it is never taken for the current answer.
- Its chips open the drawer on the earlier run's evidence; the drawer's "Cited by" follows that run too.
- **Everything else that still comes from an earlier run says so**, with the same words and time as the earlier answer's first line ("From the earlier run, started <IST time>", one function, `earlierRunLabel`), in 13px bold ink:
  - the service map: the origin drawn is the earlier answer's service (the corrected one, if a person corrected it), with "Likely origin: From the earlier run, started …" under the graph, and the same words in the graph's `aria-label`. The topology's own origin is not drawn then: the backend takes it from the latest run's rank 1, which this run does not have. With no earlier answer, no origin is drawn.
  - the proposed action, on the Diagnosis tab's tile, on the Actions tab's card and in its approval dialog. An action belongs to the run in its `investigation_id`; an action of an older run takes that run's start time, from the run list. An action whose `investigation_id` is missing, or is the latest run, has no label: nothing is guessed. Dry-run and approval work as before, as far as the backend allows them; the card's "Written by" is the earlier run's model.
- None of these labels shows unless the latest run ended without an answer.

### Investigating tile
- 2px dashed `line-strong` border and a "Not ready" tag. It shares the view-transition name `rt-answer` with the answer, so it morphs into it.
- Step dots:
  - done: filled `ink-muted`
  - current: filled `cobalt`, with the label in bold ink
  - pending: an empty ring
- Its copy says plainly that nothing in it is a finding yet.

### Evidence chips
- Mono at 13px and 500 weight, 24px tall, 1.5px border, 6px radius, ink text.
- An evidence ID that is a link in a table row (the evidence tile, Signals) is 24px tall too, so it is as easy to hit as a chip.
- Border by state:
  - verified: `healthy` border and a check icon
  - not verified: `line-strong` border and a warning-coloured alert icon
  - contradicting: `critical` border and a cross icon
- Hover fills `link-tint`. Press moves the chip down 1px. While its item is open in the drawer, it gets `aria-expanded="true"` and a 2px `link` outline.
- **Cited, not listed** (an ID in the model's prose that is in the evidence list but not one of its citations): a 1.5px *dashed* `ink-muted` border and no icon. Its name and tooltip say "cited, not listed as supporting", and the same meaning is in visible text: one 13px muted line, "A dashed chip is cited in the text but not listed as supporting evidence.", with a small dashed sample, directly under the paragraph that holds the first such chip (the explanation, as a whole when it is split; the causality note; or the data gaps list). It shows only when such a chip is on screen, once per block.
- Every chip is a button. Clicking it opens the evidence drawer.

### Badges and tags
- 24px tall (tags 26px), label size, 700 weight, 6px radius.
- Critical and warning badges are a tint fill with `-text` colour.
- The Verified badge has a `healthy` border and an ink label.
- Neutral badges have a `line-strong` border.

### Focus ring
- A solid 2px `link` outline offset 2px, on every control, from one global `:focus-visible` rule in `index.css`. Components don't add their own ring.
- **Exception: an inset ring, where an outside ring would clip.**

  | Element | Offset | Why |
  |---|---|---|
  | Table rows | -2px | The table's scroll box cuts off anything outside the row |
  | Dropdown options | -2px | The list scrolls inside its popup |
  | The `main` landmark (after "Skip to main content") | -2px | It runs to the window's edges. It is focusable only while the skip link's focus is on it, so a mouse click never rings the page |
  | Service map nodes | -4px | Nodes can touch the map's edges; inset this far, the node's role border stays visible |

- Libraries that set `outline: none` on themselves (the tab list, toasts) get the same ring back.
- A dropdown option under the pointer shows its highlight only, no ring. Dropdowns move focus to whatever the pointer is over, so the ring would follow the mouse.
- The drawer title that takes focus on first open (see Evidence drawer) shows this same ring whenever the browser matches it to `:focus-visible`, which is after a keyboard open. After a mouse open the browser usually does not match it, so there is usually no ring. The title has no override of its own.
- **Dialog titles take first focus without a ring.** When a dialog opens, its title takes focus from code (`tabindex="-1"`), so reading starts there. It is not a control, so it shows no ring, after a keyboard open too: `[data-slot='dialog-title']:focus-visible { outline: none }` in `index.css`. The evidence drawer title is not a dialog title and keeps its ring (the bullet above).

### Buttons
- **Primary:** cobalt fill and `on-cobalt` text, 40px tall, 700 weight, 8px radius. Hover goes to `cobalt-hover` over 120ms, and press moves it down 1px. Cobalt stays as the primary colour.
- **Secondary:** a 1.5px `line-strong` border. Hover fills `tile-2`.
- **Ghost** (Reject): muted text, ink on hover.
- **Disabled:** transparent, muted text, 1.5px *dashed* `line-strong` border, so "not yet" stays readable on a projector instead of a faded fill.
- **Focus:** the focus ring below, on every control.

### Approve gate
- The approve button stays disabled until the dry-run has returned and the person has typed the target's name exactly.
- The dry-run result and the diff (`diff-bg`, removed in `diff-removed`, added in bold `diff-added`) sit above the input.
- There is no business logic in the browser. The gate reflects state the API returns.

### Action card
- **Who decided:** the person's name, matched by user id to the name a hypothesis review carries (`src/lib/people.ts`, shared with the Timeline): "Approved by SK (dev) at …". With no name it says when, not who: "Approved at 13 Dec 2026, 19:14:43 IST" (and "Blocked at …", "Cancelled at …"); the Timeline's line is "Rollback approved", its row's time saying when. Never an ID.
- **While executing:** the status line says what the executor is doing (a rollback: "Rolling payment back to revision 27 and waiting for its new pods to be ready"), with "Since approval" and the elapsed time beside it in mono. The time ticks; the status line does not.
- **While verifying:** "Time left to verify" never shows more than the whole window (`timeout_s`, else `deadline_at - started_at`). "Still blocking" lists the last failed check's problems only while `healthy_since` is not set.
- **When verified:** a finished message at the top of the card, under its title: what was done, that the services recovered and how long they held, the time from the incident's first alert to verified (left out if either moment is missing), the check's own words, that recovery does not prove the action is why, and that the incident closes by itself about 10 minutes after its alerts stop. Not verified, unknown and failed stay in the outcome block lower down, never green.

### Evidence drawer (non-modal)
- A right-side overlay, `min(480px, 100vw)` wide. It is a **complementary landmark**: `<aside aria-label="Evidence detail">`.
- **It starts below the sticky header** (`top: var(--rt-header-height)`, which TopNav publishes, 56px when unset) and runs to the bottom of the window, so the navigation and the theme switch stay visible and usable while it is open.
- It is not modal:
  - There is no `aria-modal`, no focus trap and no click-to-close scrim.
  - Where it is narrower than the window, the answer tile stays visible and usable beside it.
- **Where it is full width** (a window 480px wide or less, so phones): nothing is beside it, so `<main>` gets `inert` while it is open and loses it on close; the header is outside `<main>` and stays usable. It follows the window width while open. The page renders the drawer into `<body>` (a portal), outside `<main>`, so the drawer itself is never inert.
- **Opening:** any evidence chip or evidence table row opens it, with the trigger getting `aria-controls` and `aria-expanded`.
  - On the first open, focus moves to the drawer title (the evidence ID, `tabindex="-1"`). It shows the global focus ring when it takes `:focus-visible` (a keyboard open), and usually none after a mouse open. The title is `self-start`, so the ring hugs the ID.
  - Clicking another chip or row while it's open swaps the content in place. Focus stays where the reader is, and a polite live region announces "Showing E-T-002, Trace, gateway". The latest trigger becomes the one that gets focus back.
- **Moving through evidence:**
  - Previous and next buttons, with an "N of 14" counter.
  - Left and right arrow keys while focus is inside the drawer, except inside a raw-data box that scrolls sideways, where they scroll the box (see Long strings).
- **Closing:** Esc (anywhere on the page) or the close button closes it and returns focus to the latest trigger.
- **URL:** kept in sync as `?ev=E-C-001` through `history.replaceState`. Loading that URL opens the drawer on that item.
- **Content, top to bottom:**
  1. The ID in mono at 24px.
  2. A meta row: Verified / Not verified / Not cited badge, type, service, time.
  3. The full summary at 17px.
  4. "Cited by": each claim that cites the item, with its hypothesis, a Supports badge (neutral) or a **Contradicts badge (critical tint and critical text, cross icon)**, whether the citation was verified, and the claim text.
  5. "Raw item", by kind:
     - change: key/value plus the image diff
     - k8s event: key/value
     - log cluster: key/value plus log lines
     - metric or version split: a value table
     - trace: a span table with the error span in `critical-text`, and span and status cells that don't wrap
- The matching evidence table row is highlighted with `link-tint`.
- **In the React app:** build it as a plain `<aside>`. It is simpler than bending the shadcn Sheet.
  - If you use the Sheet (Radix Dialog), set `modal={false}` and render no `SheetOverlay`.
  - Call `event.preventDefault()` in `onInteractOutside`, so a click on another chip swaps the content instead of closing the drawer.
  - Restore focus to the latest chip yourself in `onCloseAutoFocus`, because the chips are not Radix triggers.
- **Motion:** it slides in from the right over 200ms with the ease-out curve (`@starting-style` with `translateX(100%)`) and closes in 160ms. Under reduced motion it appears with no slide.

### Service map
- An SVG with viewBox `0 18 362 234`, drawn 219px tall, anchored to the top of the tile under its heading. Node labels render at 14px: in the SVG they are 15 units scaled by 219/234.
- The tile hugs its content and never stretches.
- It never draws smaller than that scale, so the 15-unit labels stay 14px and the 14-unit "Likely origin" label 13px at every width. Where the tile is narrower than the graph (a 390px phone), the graph scrolls sideways inside its own `ScrollBox`; the page does not.
- Its code is a lazy chunk. Until it loads, the tile shows its heading, filter line and the same 219px skeleton as while the topology loads, so nothing moves when the graph arrives.
- Nodes are filled with `tile` and have a 1.5px `line-strong` stroke when quiet.
- **Alerting:** a 2.5px `warning` stroke.
- **Likely origin, after the collapse:** a 3.5px `critical` stroke, `critical-tint` fill and a "Likely origin" label in `critical-text`. The error edges turn 2.5px `critical`.
- The legend sits below the graph. The SVG has an `aria-label` describing the graph and the origin in words.

### Alert storm tile
- **While firing:** the count is shown at count size in `critical-text`, with alert rows landing one by one (time, severity icon, name, service, detail). Severity is shown by icon shape (filled square for critical, triangle for warning) as well as colour.
- **After the collapse:** "1 incident" in ink, plus one sentence saying how many alerts from which services were grouped into which incident, and which services stayed quiet. While any of the incident's alerts still fires it says "No alerts from … so far" instead: more can still join.
- The page reads the incident again every 5 seconds until it is resolved (the event stream sends nothing when an alert joins), so the count and the services catch up. The Inbox reads its incidents, alerts and counts every 5 seconds too; rows already shown stay, so focus and scroll stay where they are.

### Degraded banner
- `warning-tint` fill with ink text and a warning icon, across the top of the board.
- It shows `degraded_reason` in plain words.
- It is amber, never red, and never dismissable while the state holds.

### Step tracker
A stepper in the incident header: Queued, Collecting, Scoring, Gemini, Verifying, Complete, joined by a 2px line. It is an ordered list; each step carries screen-reader text for its state, and the current one has `aria-current="step"`.

| State | Dot | Line into the step | Label |
|---|---|---|---|
| Finished | filled `link` | solid `link` | `ink-muted` |
| Current | filled `link` with a ring (pulses, unless reduced motion) | solid `link`: the line is filled up to it | bold `ink` |
| Waiting | hollow, `line-strong` ring | `line` | `ink-muted` |
| Run complete | every dot and line filled `link` | | |
| Failed | 16px `critical` dot with an X icon, at the step the run stopped at | solid up to it, nothing after | bold `critical-text` |
| Degraded | Verifying is a 16px hollow ring with a minus (skipped, not done); the end is a 16px `warning` dot | dashed from Gemini on | the end reads "Degraded" |

- Never green: the tracker reports progress, not verification.
- A step is whole. The fill is all or nothing per step and moves only when a real step event arrives (a 300ms `ease-out` transform); there is no partial progress inside a step. A page opened on a finished run is already filled.
- If a failed run's step is not known (the page opened after it ended), only the end is marked "Failed" and no earlier step is claimed.
- Below 768px (so at 390px too) every dot and the line stay and only the focused step's label shows (the current step, the failed step, or the end of a finished run). The other labels stay for screen readers.
- Dots and the filled line are `link` on the floor: at least 3:1 in both themes.

### Theme switch
- One 44px icon button in the header, the same quiet button as the user menu beside it: no fill at rest, an icon in the band's text colour, a faint hover fill and the focus ring.
- It shows the theme a click switches to (a moon in light, a sun in dark). Its name says the same: "Switch to dark theme" or "Switch to light theme".
- There is no System option. Light and dark only, light by default.
- Switching adds a `switching` class to `<html>` for one frame to suppress transitions, so colours don't animate.
- The `theme-color` meta tag (the phone's browser bar) follows the theme, except on the landing page, which has its own: it is the colour of the page's band (TopNav), read from the token.

### Times
- **Every time on the site is IST (Asia/Kolkata)**, whatever the computer's own zone is: app pages and the mocks alike. Never "Z", never UTC, never the browser's local time. The API stores and sends UTC; only what is shown changes.
- **One formatter, `src/lib/time.ts`.** Nothing else turns a timestamp into text (no `toISOString().slice`, no `toLocaleString` on a date):
  - `formatIstDateTime`: "23 Dec 2026, 21:00:38 IST", the default for a moment.
  - `formatIstMinute`: "23 Dec 2026, 21:00", on the Inbox street, where the second does not matter. IST is written after it or in the column's heading.
  - `formatIstTime`: "21:00:38 IST", where the date is clear from what is around it (a sentence about one day, the storm's alert list).
  - `formatIstClock` and `formatIstWindow`: "21:00:38" and "17:51:51 – 17:52:50", only in a column, heading or note that says IST ("At (IST)", "Times are IST.").
  - `formatIstDate`: "23 Dec 2026", for day lines.
  - The day is the IST day: the Timeline's day lines change at midnight IST, not midnight UTC. Month names are fixed English ("Sep", never "Sept"); the day has no leading zero; the hour runs 00 to 23.
- **UTC times inside AI-written text** (explanations, citation claims, summaries, what we don't know, action rationale and effect) are shown in IST by `istTimesInText`, with the precision they were written with: "12:21:51Z" reads "17:51:51 IST", "2026-12-22T18:30Z" reads "23 Dec 2026, 00:00 IST". Only the display changes; the stored text never does. `MechanismText` does it for every chip-bearing text; every other place reads it through `useAiTimes` (`src/lib/aiTextTimes.ts`).
  - **A time with no zone is UTC too**, in AI-written text only: the evidence the model reads is all UTC, and it writes clocks bare ("starting at 14:41."). "14:41" reads "20:11 IST", "10:07:12" reads "15:37:12 IST", "12:21–12:25" reads "17:51–17:55 IST", "2026-12-13T12:21:51" reads "13 Dec 2026, 17:51:51 IST".
  - **Its day:** the date the text gives before it ("On 2026-12-13 at 20:00"), else the incident's: the UTC day that puts the clock nearest the incident's first signal (`opened_at`, provided by the incident page). The IST date is printed only when it is not that day ("at 18:00" on an incident first seen 24 Dec 01:30 IST reads "23 Dec 2026, 23:30 IST"). Outside an incident the clock is shown in IST without a date.
  - **Only a valid 24-hour clock with a two-digit hour.** Left as written: one-digit hours ("9:05"), durations ("took 00:45", "for 02:30 min"), ratios ("16:9", "3:1"), ports and addresses ("localhost:8080", "10.0.0.12:5432"), versions and image tags, evidence IDs, 12-hour times ("12:30 pm"), times that name another zone or an offset ("14:41 PST", "14:41+05:30", "UTC-05:00"), and anything out of range.
- **Typed times are IST too.** The Audit page's "Since (IST)" takes a date or date and time in IST and keeps it in the URL as typed; the API is sent the UTC instant ("2026-12-13" asks for `2026-12-12T18:30:00Z`). A value that names its own zone, or is not a date, is sent as typed, so the API's 422 explains it.
- **Raw payloads, queries and hashes are shown as stored**, never rewritten, and labelled UTC: the evidence drawer's "Raw item (UTC)" and "Query (UTC)", the audit entry's "Payload and hashes as stored, in UTC.", and the Submit alert dialog's "Start time, ISO 8601 in UTC".
- The landing page shows no times.

## Theme setup (React, shadcn, Tailwind v4)

This follows shadcn's Vite dark-mode guide (checked with Context7).

1. **ThemeProvider** (`src/components/theme-provider.tsx`):
   - `type Theme = "dark" | "light"`, with `storageKey="roottrace-theme"`.
   - On change, it removes `light` and `dark` from `document.documentElement` and adds the chosen class. It never reads `prefers-color-scheme`. A saved `"system"` (from an older version) is not a theme and loads as light.
   - It also sets `document.documentElement.style.colorScheme`.
2. **Default theme:**
   - `defaultTheme="light"`. A first visit is light even when the OS is dark.
3. **`index.html`:**
   - Remove the hard-coded `class="dark"` from `<html>`.
   - Change `<meta name="color-scheme" content="dark">` to `content="light dark"`.
   - Add this inline script in `<head>`, before the stylesheet, so the first paint is already the right theme:
     ```html
     <script data-theme-prepaint>(function(){var t=null;try{t=localStorage.getItem('roottrace-theme')}catch(err){}if(t!=='light'&&t!=='dark')t='light';var e=document.documentElement;e.classList.remove('light','dark');e.classList.add(t);e.style.colorScheme=t})();</script>
     ```
     Only the storage read is inside `try`, so blocked storage still gets a class and a colour scheme. `src/lib/themePrepaint.test.mjs` runs this script against fake browser APIs, and fails if it reads the OS colour scheme. A saved `"system"` falls back to light here too, so the first paint never flashes.
4. **`src/index.css`:**
   - Keep `@custom-variant dark (&:is(.dark *));`.
   - Replace the single dark token block with `:root, .light { … }` and `.dark { … }` carrying every `--rt-*` token from the front matter, then map them in `@theme inline`.
   - Set the radius tokens to the tile, control and chip values; `--radius` becomes 8px.

## Accessibility and projector

- Every pair in the contrast table meets its target in both themes.
- Meaning never rests on colour alone:
  - Trust states differ in dash and width, and carry a text tag.
  - Severity differs in icon shape.
  - Contradicting chips have a cross icon.
- Focus is always visible (see Focus ring). The drawer's behaviour is described above.
- Every control has `touch-action: manipulation` (no double-tap zoom delay), and scroll areas (scroll boxes, the drawer, dialogs, dropdowns, the tab row) contain their overscroll, so reaching an end does not scroll the page behind or swipe back.
- Every route is a lazy chunk: the landing page, the app (its layout, Inbox, incident and 404 pages), Evaluation and Audit; the service map is one too, and React and the router have a chunk of their own, so the app's main chunk stays under 500 kB and the landing page loads none of the app. A lazy page is loaded before the router shows it, and on a first visit before the first paint, so no half-drawn page shows.
- `prefers-reduced-motion`: the storm collapse jumps to its final state, the drawer appears without sliding, and the trust line changes without animating.
- Check on the real projector before the demo. The preview's projector simulation is an approximation, not a measurement.

## Landing page

The page at `/` (`src/pages/LandingPage.tsx`), for judges and anyone seeing the product for the first time, on-call or not. The Inbox is at `/inbox`. The approved design is `docs/design/landing-follow-the-crack.html`, except the header and hero, which follow the rules below (see the Decisions Log, 2026-12-24).

**It has its own fixed look.** It tells one story with drawings, so it uses its own palette, type sizes and motion, and it looks the same whether the app is set to light or night. Only this section, Name and logo, the fonts, the 13px minimum, the contrast targets and the banned words apply to it. The app shares the look (see Overview) but not these tokens, sizes or motion: it has its own, which follow the theme.

- **It stands alone.** It is outside the app's shell and loads none of the app's code: no data layer, no mocks, no API call, so it works with the backend off. "Approve the fix" only plays an animation and never sends a request.
- **Facts.** Every number comes from `src/landing/inc0017.ts` (INC-0017 as read from the API, each value beside its source) or the bundled evaluation report through `src/landing/results.ts`, rounded to a whole number for display (14.84% shows as 15%). No number is typed into a component. `LandingPage.dom.test.tsx` and `LandingPage.noApp.dom.test.tsx` check both, and check each sentence that rests on a fact.
- **No theme switch.** The page keeps `color-scheme: light`, its own page background and its own `theme-color` while it is open, in either theme.

**The story, top to bottom**
1. **Hero** on the floor: the shop is split in two, shakes once, and one crack starts under it.
2. **Three layers**, front door, Orders and Payments, each a deeper blue. One crack runs down behind them, wider as it goes, from the shop to the Payments star. It is ink until the reader reaches it, then yellow.
3. **How do we know?** on ink: three records, each a white card and a link to that evidence in the app (`/incidents/INC-0017?ev=<id>`).
4. **You close the crack.** The button heals the crack from the bottom up, then the shop straightens, opens and the sky turns blue. The same button puts it back ("See that again").
5. **Does it work?** on white: two bars and the limits, with a link to `/evaluation`. Then the closing band on cobalt.

**Palette** (`--rt-land-*` in `src/index.css`, one value each, no night values; components use the tokens, never hex)

| Token | Value | Where |
|---|---|---|
| `floor` | `#DDE2E7` | Hero and closing-scene ground, the bars' track |
| `ink` | `#0C0F13` | Text on light, every outline, the unlit crack, the records band |
| `paper` | `#FFFFFF` | Text on dark, cards, the results band |
| `cobalt` | `#1747E0` | Buttons, the logo's dot, awnings, Hypocenter's bar, the closing band |
| `layer-1`, `layer-2`, `layer-3` | `#2857CC`, `#1C46A8`, `#0D1A45` | Front door, Orders, Payments |
| `glow` | `#FFD79A` | The lit crack, the star, the shop's sign, a lit window |
| `alarm` | `#F16F70` | The alarms and the cracked window. Drawings only, never text |
| `sky` | `#B9C9FB` | The scene once the crack is closed |
| `glass`, `door` | `#C9D3F2`, `#142A6E` | The closed shop's window and door |
| `bar-muted` | `#5B6470` | The baseline's bar |
| `ring` | `#86A6FF` | Focus ring on the dark bands |

- **No green:** the page reports a run that has finished; it does not show a check passing.
- **Contrast:** all text is 4.5:1 or better. The focus ring is 4px, offset 3px, and 3:1 or better on its band: `cobalt` on light bands, `ring` on dark ones, `paper` on the closing band.
- **Width:** a 1280px column with `clamp(20px, 4vw, 50px)` sides. Text is 18px, leads 20 to 21px.
- **Type:** headings are Archivo at 800, 112% width, line height 0.98, -0.03em: the h1 `clamp(43px, 5vw, 64px)` and 34px below 640px, the closing scene `clamp(43px, 6.1vw, 78px)` and 42px below 364px, layers and records `clamp(38px, 5.4vw, 69px)`, results `clamp(34px, 4.2vw, 54px)`. Record names are JetBrains Mono, 14px.
- **Drawings** (`Shop.tsx`, `Crack.tsx`, `Layers.tsx`) are inline SVG with 5px ink outlines and flat fills. They are `aria-hidden`; the text says everything they show, with a visually hidden sentence for what only the shop shows. The number of alarms drawn is the incident's alert count. Words inside a drawing are 13px or more at every width too.
- **The crack never runs behind text.** Up to 900px it runs down the right side and the text keeps clear of it (`max(76px, 19.5vw)`). From 901px it crosses between the text and the drawing of each layer. Above 1280px it, the shop and the star stay with the 1280px column instead of spreading with the window. Its top meets the split under the shop and its end is under the star, at every width.
- **Hero:** from 901px the h1 is exactly two lines, "Everything’s shaking." and "Follow the crack.", never wrapped; the first may run over the empty sky above the shop. The hero ends about 510px down, so the whole shop, its alarms and the start of the crack show without scrolling at 1280×620 and up. Keep it that short. The shop shrinks where the window is narrow, so all its alarms stay inside the window from 320px up, during the shake too.
- **Header:** on the page's own ground, not a bar. The logo and name (linking to `/`), then a menu of the app's pages (Inbox, Evaluation, Audit; 16px, 600, underline on hover), and "Does it work?" on the right. Below 640px the menu takes its own row under the logo. The menu's links are router links: no app code loads until one is followed. Nothing on the page is sticky or pinned.
- **Share image:** `public/share.png`, 1200×630, drawn from `scripts/share-image.html`. It shows the split shop and the crack down to Payments beside the headline, in the page's own colours. Its alt text in `index.html` describes it: change the two together. The title, description and share tags are in `index.html`, so previews work without JavaScript.

## Do's and Don'ts

- **Do** put the answer first: it is the largest tile and the only text at display size.
- **Do** make every claim a chip with its evidence ID, and every chip open the drawer.
- **Do** show "Written by <model>" and a status tag on every AI-written block.
- **Do** keep "What we don't know" visible inside the answer tile.
- **Do** use `-text` tokens for coloured text and the base tokens for strokes and icons.
- **Don't** use green for anything outside its three places, or for any text.
- **Don't** use white bordered tiles outside the incident board. On the street, cards are flat `layer-3` blocks on `layer-1`, and only for incidents.
- **Don't** add a hue for "AI". Trust is line style, and it is earned.
- **Do** draw what the data says: a building, an alarm or a crack stands for something the text says too.
- **Don't** draw for decoration, or show a state only in a drawing. The night moon is the one thing on the street that means nothing.
- **Don't** add gradients, glows, glass or a dark-mode-only treatment.
- **Don't** dim the page behind the drawer, or close the drawer on an outside click. Making the page inert behind a full-width drawer is not dimming: nothing changes on screen.

## Motion

- **Approach:** intentional. Controls get short transitions; one moment is authored.
- **Easing:**
  - ease-out `cubic-bezier(0.16, 1, 0.3, 1)` to enter and exit
  - ease-in-out `cubic-bezier(0.65, 0, 0.35, 1)` to move (the tile fold, the dash closing)
  - never ease-in on UI
- **Duration:**
  - press 120ms
  - hover and controls 160ms
  - drawer open 200ms, close 160ms
  - fold 560ms, land 520ms
  - the answer's cross-fade 200ms, inside the land
  - alert rows staggered 60ms apart, only the first time an incident's storm is drawn: coming back to the tab does not replay it, and an alert that joins later lands at once
- **The one authored moment, storm to one answer:**
  1. Alerts land one by one in the full-width storm tile while the count climbs in `critical-text`, the investigating tile walks its steps, and map nodes pick up the warning outline.
  2. When the investigation reaches `done` (or `degraded`), one `document.startViewTransition` runs. The storm folds into "1 incident" at its slot (the top right), the investigating tile morphs into the answer through the shared `rt-answer` name (the two cross-fade in the first 200ms, so no text is seen twice), and rank 2 lands under the map, rising 6px as it fades in, as the alert rows do.
  3. The origin node turns critical with its label.
  4. About 900ms later the trust line's dashes close from proposed to evidence-verified.

  It is driven by the real SSE events (`investigation.step`, then `hypothesis.updated`), never by a timer in production.
- **Landing page** (its own motion, in `src/components/landing/landing.css`; only `transform`, `opacity` and `clip-path` change, apart from the sky's colour):
  - **The shake:** the hero shop shakes in one burst, three 550ms turns, 500ms after the page loads. Never again.
  - **The crack lights as the reader scrolls:** the yellow copy of the crack is clipped to 62% of the way down the window. The scroll handler writes `clip-path` through a ref: no React render per scroll event, no scroll hijacking, and scrolling back up takes the light back. If the whole page fits in the window, the crack is fully lit.
  - **The star** swells by 5% and back every 1.1s.
  - **The button:** the crack heals from the bottom up over 1.3s (`ease-in-out`); at 1.2s the two halves of the shop straighten over 700ms (`ease-out`) and the sky changes over 1s; at 1.6s the open shop fades in over 350ms. Transitions, so pressing again part-way reverses from where it is. The words change at once and are announced.
  - With reduced motion: no shake, no swelling, the crack is fully lit from the start, and the button shows its end state at once.
- **After an approval:** the card brings its execution progress into view once, its top below the sticky header (the page's scroll padding): smooth, or instant under reduced motion. If the whole progress is already on screen below the header, the page stays still. If the person scrolls first (wheel, touch or a scroll key), it does not scroll, and it never scrolls again for that approval.
- **Step tracker:** its line fills over 300ms (`ease-out`, a transform) when a step event arrives, and the current dot's ring pulses gently. Neither runs under reduced motion.
- **The street** (`street.css`; only `transform` and `clip-path` change):
  - A building shakes once, three 550ms turns, when its incident first appears in this visit, then only leans. Coming back to the Inbox does not replay it.
  - When its alerts stop it straightens once over 700ms (`ease-out`), and its crack closes from the bottom up over the same time.
  - Nothing repeats. With reduced motion nothing moves: a building leans or stands at once.
- With reduced motion, the final state shows at once.

## Rule changes against UI_RULES.md

`frontend/UI_RULES.md` predated this system; it is now a short summary of this file (2026-12-22). For the record, these rules changed or were superseded:

| UI_RULES.md says | Becomes |
|---|---|
| No cards | Tiles only on the incident board (2026-12-15). **Since 2026-12-24: tiles on the incident board until it is rebuilt, and flat incident cards on the street. Decided by SK.** |
| Dark only | Light is the default, night through the theme switch. There is no System option |
| Nine colours | A token set with light and night values: neutrals, cobalt, link, critical, warning, healthy, each with `-text` and `-tint` roles where needed |
| Atkinson Hyperlegible | Archivo (width axis) for UI and display, JetBrains Mono for mono |
| 3px radius, no large radius | 18px tiles, 8px controls, 6px chips |
| No hover transitions | Short hover and press transitions (120 to 160ms). The storm collapse and the street are the app's authored motion; the landing page has its own (see Motion) |

These rules stay as they are:
- Trust is shown by line style.
- Green only for verified.
- "Written by <model>" on every AI-written block.
- Claims as chips.
- The approve gate.
- Sentence case.
- Mono only for raw values and IDs.
- "What we don't know" visible.
- The degraded banner.
- No business logic in the browser.

## Decisions Log

| Date | Decision | Rationale |
|------|----------|-----------|
| 2026-12-15 | Control room chosen from four directions (Graphite, Casefile, Control room, Flight deck) | Readable on a projector, stands apart from incident.io and PagerDuty, gives the answer the most space |
| 2026-12-15 | Light is the default for the demo; after the hackathon the default becomes System | The demo is on a projector in a lit room, where light keeps its tile structure. The switch already offers System. **Superseded 2026-12-22: System is removed; light stays the default** |
| 2026-12-15 | Control room night added as a second value set, same layout, type and trust ladder | On request; for dim rooms and personal use |
| 2026-12-15 | Night `line` raised from `#313A45` to `#4E5967` | Tiles stay distinct under the projector filter: 2.70:1 raw, 2.10:1 filtered |
| 2026-12-15 | Evidence drawer is non-modal (complementary landmark) | The answer stays visible and usable beside the evidence; clicking another chip swaps the content |
| 2026-12-15 | Green defined as "verified by a machine check or by remediation; never for AI-written text", in three places only | Nothing AI-written is shown as green or "resolved" |
| 2026-12-15 | Service map hugs its content; rank 2 absorbs the slack | Removes the empty band above the graph |
| 2026-12-15 | Rank 2 hugs its content; empty floor below the right column is fine | Decided by Sushruth; a stretched tile with nothing in it read as missing content. Supersedes the row above for rank 2 |
| 2026-12-15 | human_corrected gets a solid ink 3.5px line, with the original answer struck through | Decided by Sushruth; a correction is a person's answer, not a rejection |
| 2026-12-15 | Answer review buttons pin to the viewport bottom at 1100px and up, resting at the tile's bottom | Decided by Sushruth (delegated by SU), 2026-12-15. The answer is taller than a 720px screen, so the buttons were off screen. **Superseded 2026-12-22: no longer pinned; a Review button reaches them** |
| 2026-12-15 | Cobalt stays as the primary button colour | One colour for action, separate from status colours |
| 2026-12-15 | "No cards" becomes "tiles only on the incident board" | Decided by Sushruth (delegated by SU), 2026-12-15 |
| 2026-12-15 | Archivo replaces Atkinson Hyperlegible | The width axis gives display presence and dense tables from one family; distinct letterforms at 13px and up |
| 2026-12-15 | Focus ring drawn inside on table rows, dropdown options, the main landmark and service map nodes | An outside ring is clipped there; everywhere else stays offset 2px |
| 2026-12-15 | Long strings wrap with `wrap-anywhere` | `break-words` does not shrink flex items or table cells, so one long string still widened the layout |
| 2026-12-22 | Answer review block is ordinary content at the end of the tile, not sticky at any width. A "Review" button in the Rank row scrolls to it and focuses its first control | Decided by Sushruth. The pinned bar covered the service name at the top of the page. Supersedes the 2026-12-15 pinning rule; `--rt-review-bar-h` and the bottom scroll padding are gone |
| 2026-12-22 | Step tracker is a stepper: dots joined by a line, filled in `link`; failed stops at its step, degraded shows Verifying as skipped | Decided by Sushruth. The unjoined dots did not read as a sequence. Never green |
| 2026-12-22 | The theme switch loses System: one 32px icon button, light and dark only, light by default. A saved `system` loads as light | Decided by Sushruth. Supersedes the 2026-12-15 plan to make System the default after the hackathon, and the three-part radio group |
| 2026-12-22 | The incident title is no longer capped at 34ch | Decided by Sushruth. It wrapped while the row had free space beside the Re-run button |
| 2026-12-22 | The evidence drawer starts below the header; where it is full width (480px and less) the page behind it is inert while it is open | Decided by Sushruth. At full height it covered the theme switch and navigation; at full width there is nothing beside it to use. Supersedes "no inert on the page" for that width only |
| 2026-12-22 | Sideways scroll boxes are focusable, labelled regions only while they overflow; arrows inside them scroll them, not the drawer | Decided by Sushruth. Keyboard users could not scroll a wide table; a tab stop on a box that fits is noise |
| 2026-12-22 | Dashed "cited, not listed" chips are explained in visible text beside them, only when one is present | Decided by Sushruth. A tooltip alone does not reach a projector, touch or keyboard reader |
| 2026-12-22 | Answer tile: 24px padding, category and confidence bottom-aligned to the service, the breakdown after the evidence, supporting evidence shows 3 then "Show all N"; contradicting evidence and "What we don't know" never collapse | Decided by Sushruth. At 1,300px tall the evidence started below a 640px window |
| 2026-12-22 | After a failed re-run the earlier run's answer stays below the failure, labelled with its start time and read-only | Decided by Sushruth. The earlier answer vanished when a re-run failed |
| 2026-12-22 | The answer's explanation splits after its first sentence (Intl.Segmenter): the first is the 20px lede, the rest follows in full at 15px. Never clamped; the lede token stays 20px; the 1280×640 fold is not required for long live answers | Decided by Sushruth. Long live explanations made the whole lede 7 or more lines at 20px |
| 2026-12-22 | After a re-run without an answer, the map's origin and the proposed action say "From the earlier run, started …", on both tabs and in the approval dialog | Decided by Sushruth. They still came from the earlier run but read as current |
| 2026-12-15 | Display size becomes `clamp(36px, 12vw, 64px)` | Decided by Sushruth (delegated by SU), 2026-12-15. At 390px a 64px "inventory" in the wide cut broke mid-word; it stays 64px from 540px up |
| 2026-12-22 | Consistency sweep: 13px minimum everywhere (chips 12.5px to 13px, no `text-xs`), evidence IDs in tables 24px tall, heading levels set (h1 page, h2 section or tile, h3 subsection), service map scrolls sideways instead of shrinking its labels, `theme-color` follows the theme, lazy chunks for Evaluation, Audit and the map | Requested by Sushruth. Small text went thin on a projector and on phones; headings skipped from h1 to h3 in the answer tile |
| 2026-12-23 | The product is renamed Hypocenter, with a logo: a seismic trace with one spike and an origin dot below it (see Name and logo) | Requested by Sushruth. The name comes from `PRODUCT_NAME`; identifiers (`RT_*` settings, `--rt-*` tokens, the `roottrace-theme` storage key, API fields such as `system: "RT"`) keep the old name, and recorded reports are shown as recorded |
| 2026-12-23 | Dialog titles take first focus without a ring; the evidence drawer title keeps its ring | Requested by Sushruth. Records the existing `index.css` rule; a dialog title is where reading starts, not a control |
| 2026-12-23 | A landing page at `/`, the Inbox moves to `/inbox` (see Landing page) | Requested by Sushruth. Judges and on-call engineers need to know what it does in 5 seconds and why to believe it in 60; the page loads none of the app and works with the backend off |
| 2026-12-23 | Landing result bars: Hypocenter in `link`, the raw-log baseline in `ink-muted`; names and values stay in text | Requested by Sushruth. Both fills are 3:1 or more on the floor and the tile in both themes |
| 2026-12-23 | After the first live run (INC-0019): the storm says "so far" while alerts fire and the incident and Inbox re-read every 5 s; the action card names the approver, says what the executor is doing with the time since approval, brings its progress into view once, drops "still blocking" once healthy, caps the countdown at the window and ends with a finished message at its top | Requested by Sushruth. The storm called alerting services quiet, an approver showed as an ID, and nothing visible happened for about 50 s after the approval |
| 2026-12-23 | The landing page's run is a scroll story: one pinned drawing from 1100px with motion allowed, a still drawing per step elsewhere; the hero trace draws itself once on first load | Requested by Sushruth. Shows the storm-to-cause idea in the hero's own style while every step stays ordinary text. Drawn only from the facts file, so a cleaner run replaces INC-0017 by editing that file. No green: the recovery is the trace going flat |
| 2026-12-23 | Every time on the site is shown in IST with one formatter (`lib/time`), including UTC times inside AI-written text; the Audit "Since" field is typed in IST and sent as UTC; raw payloads, queries and hashes stay as stored and are labelled UTC (see Times) | Requested by Sushruth |
| 2026-12-23 | The app header's logo and name link to the landing page (`/`); the Inbox stays in the nav | Requested by Sushruth |
| 2026-12-23 | In AI-written text a clock with no zone ("14:41", "10:07:12") is UTC and shown in IST, on the day the text gives, else the incident's; only valid 24-hour clocks with a two-digit hour; durations, ratios, ports, versions, IDs and zoned times stay as written | Approved by Sushruth. The model writes bare clocks from an all-UTC evidence pack (the live INC-0019 answer did), so they showed as UTC beside IST tables. Supersedes "anything not clearly a UTC time is left as written" |
| 2026-12-23 | With no name for the person who decided, the action card says "Approved at <time>" (Blocked, Cancelled likewise) and the Timeline "Rollback approved"; never "an approver", never an ID | Requested by Sushruth. "Approved by an approver" said nothing |
| 2026-12-24 | The landing page is rebuilt as "Follow the crack" (`docs/design/landing-follow-the-crack.html`), with its own fixed palette (`--rt-land-*`), the same in light and night, and no theme switch | Chosen by Sushruth. Told as one picture a non-engineer can follow. Supersedes the 2026-12-23 landing page rows: the hero trace, the app screenshot, the pinned scroll story and the token bars are gone |
| 2026-12-24 | On the landing page the baseline is "The same AI, given only the error logs and the alerts", and the front door is where visitors "feel it", not where they "notice first" | Decided by Sushruth. The report says the baseline also got the alert list, and in INC-0017 the first alarm was on Payments, not the front door. Both differ from the reference file |
| 2026-12-24 | The landing page may show a crack; the logo still may not | The ban on cracks and shock rings is about the logo. The drawing is a separate illustration |
| 2026-12-24 | Landing page: a smaller two-line h1, a hero about 510px tall, and a menu (Inbox, Evaluation, Audit) after the logo | Requested by Sushruth. At 1280×620 the shop and the crack were below the fold. Built from the written request: the design file still showed the earlier header and hero |
| 2026-12-24 | The app shares the landing page's look: big Archivo headings, flat colour bands, a black ground line, 5px outlines and simple drawings; dark is the same street at night. Starts with the shared parts and the Inbox (`docs/design/app-street/`) | Decided by SK. One product, one look. Replaces "Tiles only on the incident board" and "no decorative illustration". Kept: green only for verified things, 13px minimum text, 4.5:1 contrast, no gradients or glows, times in IST, and the logo never shows a crack |
| 2026-12-24 | On the street a service shakes only while it has a firing alert in an unresolved incident, not for as long as the incident is open | Decided by SK. An incident stays open for 10 minutes after its alerts end, so the street kept shaking after the trouble had stopped |
| 2026-12-24 | Night cobalt becomes `#86A6FF`, the same as night `link`; light ink becomes `#0C0F13`, the landing page's | From the approved designs. Both raise contrast |
