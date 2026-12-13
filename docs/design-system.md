# RegReady AI — Design System & UI Architecture

> **Visual Identity**: Calm Forest Green, Warm Ivory, and Neutral Enterprise  
> **Target Ergonomics**: Mobile-first, high accessibility (WCAG AA+ contrast), large microphone touch targets, zero decorative clutter.

---

## 1. Color Tokens

| Token | Hex | Role |
|-------|-----|------|
| `--bg-ivory` | `#F7F6F1` | Primary page canvas (warm ivory, low glare) |
| `--surface-paper` | `#FFFFFF` | Elevated work surfaces (transcript editor, ledger rows, document intake) |
| `--surface-sage` | `#EDF2EE` | Navigation rail & subtle context panels |
| `--forest-primary` | `#174134` | Primary brand actions, active navigation state, microphone focal button |
| `--forest-hover` | `#1E5443` | Hover/pressed state for forest controls |
| `--ink-charcoal` | `#17211D` | Primary typography (`> 13:1` contrast on ivory/white) |
| `--ink-muted` | `#52615A` | Supporting guidance & timestamps |
| `--border-hairline` | `#D8DFDA` | Crisp 1px structural boundaries (preferred over heavy drop shadows) |

### Semantic Regulatory State Colors
- **Satisfied / Verified**: Ink `#1A5E3E`, Tint `#EAF4EE`, Border `#B8DBC7`
- **Conditional / Confirmation Needed**: Ink `#8C4F0E`, Tint `#FDF5E6`, Border `#EDD09E`
- **Conflict / Escalated / Watermark**: Ink `#992626`, Tint `#FCEEEE`, Border `#EABABA`
- **Unconfigured / Unresolved**: Ink `#43504B`, Tint `#EFF2F0`, Border `#CED6D2`

---

## 2. Typography & Copy Rules

- **Primary Sans**: `Plus Jakarta Sans`, system-ui fallback — readable tabular numerals (`tabular-nums`) for INR amounts, counts, and latency metrics.
- **Technical Mono**: `IBM Plex Mono` — used strictly for clause IDs (`CL-SYN-01`), SHA-256 prefixes, and version badges (`v1.0-synthetic`).
- **Line Width**: Body prose constrained to `<= 72ch` for fast scanning.
- **Copy Discipline**:
  - Sentence case across labels, tabs, and headings (no `ALL-CAPS` tracked eyebrows).
  - Active voice buttons describing the action (`Record voice input`, `Confirm value`, `Run evaluation suite`).
  - Honest empty/unconfigured states: explain exact configuration needed rather than displaying placeholder metrics.

---

## 3. Responsive Layout Structure

### Desktop (`>= 1024px`)
```text
+-------------------------------------------------------------------+
| Top Integrity Bar: RegReady AI | Synthetic Mode Notice | Env State |
+----------------+--------------------------------------------------+
| Nav Rail       | Page Header (Title + Single Concise Context Line)|
| (260px, sage)  |--------------------------------------------------|
|                |                                                  |
| Intake         | Primary Workspace Canvas (max-width: 920px)      |
| - Language     | - Focused single-purpose task panels             |
| - Voice Input  | - Clear source citations & version stamps        |
| - Facts        |                                                  |
|                |                                                  |
| Pathway        |                                                  |
| - Pathway      |                                                  |
| - Checklist    |                                                  |
| - Doc Intake   |                                                  |
| - Delta        |                                                  |
|                |                                                  |
| Outputs        |                                                  |
| - Readiness    |                                                  |
| - Escalation   |                                                  |
|                |                                                  |
| Operations     |                                                  |
| - Reviewer     |                                                  |
| - Sources      |                                                  |
| - Evaluation   |                                                  |
+----------------+--------------------------------------------------+
```

### Mobile (`< 768px`)
- Single-column stacked workspace with collapsible navigation drawer (`Menu` button >= 44px touch target).
- On Voice Workspace (`/workspace`), a thumb-friendly `64px` circular/pill forest-green microphone control with visible listening state, manual transcript correction field, and language switcher sits clearly at reach.

---

## 4. Accessibility & Safety Guardrails in UI

1. Keyboard focus rings (`2px solid #174134`, `2px` offset) visible on every interactive control.
2. `prefers-reduced-motion` respected globally; transitions reserved for deliberate user-triggered state confirmations.
3. Persistent, unmistakable **Prototype & Synthetic Data Notice** bar indicating whether official organizer journey rules are loaded or synthetic fixtures are active, and showing live backend service readiness (`configured` vs. `unconfigured`).
4. Watermarked banner on Readiness Report and Mock Escalation views reminding users no official filing or certification occurs.
