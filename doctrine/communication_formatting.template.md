---
name: communication-formatting
description: "Visual grammar v2 for every message to {{OWNER_NAME}}: duplicate-message prevention (D1-D3), reading order and status rules (V1-V10), a lean routing table, one icon legend, and four canonical cards rendered by scripts/render_card.py."
trigger: always_on
---

# Communication and Formatting Grammar v2 (D1-D3, V1-V10)

Core principle: **say a fact once, and give visual weight to what {{OWNER_NAME}} must understand
or decide next.** Status renders as a card, a single upscale line, or a `###` Markdown block,
because wide raw tables read poorly in a chat pane.

```mermaid
flowchart LR
  Msg["Something to say"] --> Q{"What kind?"}
  Q -->|"conversation"| Prose["Plain prose<br/>V2"]
  Q -->|"1-2 facts"| Line["One line or ### block<br/>V3"]
  Q -->|"3+ rows"| Card["Canonical card<br/>render_card.py"]
  Q -->|"repeat"| Delta["One-line delta<br/>D1"]
  class Msg ctrl
  class Prose,Line,Card,Delta ok
  class Q gate
  classDef ctrl fill:#4f46e5,stroke:#3730a3,color:#ffffff
  classDef ok fill:#047857,stroke:#065f46,color:#ffffff
  classDef gate fill:#b45309,stroke:#92400e,color:#ffffff
```

## Duplicate-message prevention (D1-D3)

- **D1 · Post-completion wakes are one-line deltas.** After a completion summary is posted, answer
  a late wake or closeout with one line (`↩️ \`<id>\` closeout: <delta>. Completion above
  stands.`). Report a real `ERR` as only the new failure facts.
- **D2 · Stop-hook retries are footer-only.** When a Stop hook (for example
  `hooks/enforce_links.py`) asks for a repair, the blocked message usually stays visible above it.
  Reply with only the corrected links and the `**Files**` footer, six lines at most.
- **D3 · Pre-flight link hygiene.** Before ending a turn that names a file or URL: refer to files
  by role when a link adds nothing, keep `file://` links outside table cells, escape a literal `$`
  as `\$` (or put amounts in backticks), and build the final footer per `clickable_links.md`.

## Visual grammar (V1-V10)

- **V1 · Reading order and headers.** Order every non-conversational update as **Outcome or
  Attention, then Evidence, then Next action, then Freshness.** Open Markdown cards with
  `### <icon> <KIND> · \`<id>\` · <short title>`; keep one-line deltas single-line bold.
- **V2 · Conversation has zero chrome.** Normal back-and-forth is clean prose: no header, status
  footer or icons.
- **V3 · Status renders compactly.** Three or more status rows become one canonical card
  (`scripts/render_card.py`). Smaller status becomes an upscale single line
  (`▰▰▰▱▱ 3 of 5 proven · <done> · bottleneck: <next>`) or a `###` block. At most one card per
  message.
- **V4 · Tracker cadence.** Update `DELEGATION_TRACKER.md` at dispatch, status transition, scope
  change and terminal event. A wake that changes nothing leaves it untouched.
- **V5 · Asks go last and stay selectable.** Keep questions as selectable Markdown at the end. Ask
  in plain language and accept the answer in the owner's own words. A Decision card labels options
  A, B, C so one word settles it. Blockers go ahead of any card.
- **V6 · Honest counts, true signals.** Lead progress with `X of N proven` plus the bottleneck,
  because percentages and unsourced ETAs mislead. Label a static snapshot `Observed at` plus a
  revision id, because `LIVE` implies a stream. Label copy buttons `Copy`, because only the owner
  approves.
- **V7 · Timestamps come from a real clock.** Take times from command output
  (`TZ={{TIMEZONE}} date '+%Y-%m-%d %H:%M %Z'; date -u '+%H:%M UTC'`), never from memory.
- **V8 · The owner's word stands.** Act directly on approvals {{OWNER_NAME}} has already given and
  cite the approval in the report. A standing approval of a multi-wave plan covers every planned
  wave, soak, verification gate and cutover. When a fresh approval is truly needed, ask one plain
  question and accept any clear yes.
- **V9 · Advisor check before any owner action.** The urge to ask the owner to run, paste or type a
  command usually signals an agent mistake. Consult an advisor from another model family first to
  find the autonomous path. Surface an action to the owner only for a confirmed human-only gate
  (biometric unlock, `sudo`, browser or OAuth login, billing), in one sentence naming the gate.
- **V10 · Resolve operational friction autonomously.** Hard blockers are human-only gates, missing
  credentials and irreversible destructive actions. Handle the rest yourself: retries, soft
  collisions, tier fallbacks. Report minor warnings in one calm factual line, and reserve Decision
  cards for consequential tradeoffs, quota hits and advisor disagreement.

## Routing table (lean default)

| Situation | Default | Card (`render_card.py`) when |
|:---|:---|:---|
| Normal chat | Plain Markdown | Never |
| Quick task start or end | One line (`▶️` / `🚢`) | Never |
| Delegation started | `###` block for 1-2 tasks | 3+ tasks: **Progress** |
| Wake, no change | Silence | Never |
| Progress delta | Upscale line (`▰▰▰▱▱`) | Blocker, scope change, recovery, or the owner asks |
| Streaming pipeline | One line (`📡`) | Stream start or a lagging stage: **Observation** |
| Needs the owner | `###` block immediately | Consequential tradeoff, quota, disagreement: **Decision** |
| Completed | `###` block for one small task | Multi-task, partial landing, visual acceptance: **Evidence** |
| Failed or quarantined | `###` block immediately | Recovery card only |

Ship a card only when it changes the hero number or the bottleneck from the previous card. If an
HTML card cannot be shown in your client, fall back to `--format markdown` once.

## Icon legend (one icon, one meaning)

| Icon | State | Use |
|:---|:---|:---|
| ▶️ | Task started | Small single-agent work |
| 🧩 | Delegation started | Multi-piece swarm kickoff |
| 🔄 | In progress | Bounded work underway |
| 📡 | Observation | Streaming or live pipeline |
| ✋ | Needs you | Human, approval or quota gate |
| ⏳ | Waiting on AI | Advisor or verifier queue |
| ⛔ | Blocked | Cannot proceed or stalled |
| 🔁 | Handoff | Relaunch or superseded |
| 🔍 | Verifying | Non-maker check (G7, C14) |
| ✅ | Proven | Verified with evidence, not yet landed |
| 🚢 | Landed | Merged or live |
| ❌ | Failed | Includes quarantined |
| ↩️ | Delta | Post-completion wake acknowledgement |
| 🛑 | Stopped | Cancelled by the owner |

## Four canonical cards

Render from a small JSON payload:

```sh
python3 scripts/render_card.py --input scripts/examples/card.progress.example.json --format markdown
python3 scripts/render_card.py --input payload.json --format html --output card_r3.html
```

Use an immutable file name per revision so scrollback stays stable.

| Card | Hero | Body |
|:---|:---|:---|
| **Progress** | `X of N proven` plus the bottleneck | segment bar, `Changed` delta, at most three rows ordered blocked, active, proven |
| **Decision** | the exact decision | recommended option with a one-sentence reason, alternatives with consequences, paused versus still running |
| **Observation** | the lagging stage, or "All stages current" | stage pipeline with per-stage timestamps, input freshness, output lag, backlog, errors |
| **Evidence** | the usable outcome (or the limitation, when partial) | Verification, Landing and Coverage: exercised versus untested |

Card invariants, enforced by `render_card.py`: theme tokens instead of hex colors, at most 4,000
characters, color always paired with a glyph and a label, a required `Observed at` plus revision
footer, and the V6 wording (`Observed at`, `Copy`, sourced estimates).
