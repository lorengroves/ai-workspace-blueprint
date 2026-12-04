---
name: clickable-links
description: "Footer contract: every file and URL an agent cites in a final answer is a verified, clickable link."
trigger: always_on
---

# Clickable Links Contract

{{OWNER_NAME}} context-switches between many agents. A clickable path opens in one move, and a
verified link builds trust. So every final answer follows this contract, and
`hooks/enforce_links.py` (guardrail `link_verification`) checks it on stop.

```mermaid
flowchart LR
  Answer["Final answer"] --> Footer["Files footer"]
  Footer --> Hook{"Links resolve?<br/>enforce_links.py"}
  Hook -->|"yes"| Done(["Turn ends"])
  Hook -->|"no"| Fix["Repair link"]
  Fix --> Hook
  class Answer ctrl
  class Done ok
  class Hook gate
  class Footer store
  class Fix fail
  classDef ctrl fill:#4f46e5,stroke:#3730a3,color:#ffffff
  classDef ok fill:#047857,stroke:#065f46,color:#ffffff
  classDef gate fill:#b45309,stroke:#92400e,color:#ffffff
  classDef store fill:#0e7490,stroke:#155e75,color:#ffffff
  classDef fail fill:#b91c1c,stroke:#991b1b,color:#ffffff
```

## Rules

1. **Link every file you cite.** Use Markdown links with paths relative to the workspace root or
   absolute `file://` URLs: `[route.py](scripts/route.py)`, with an optional `:line` suffix.
2. **Verify before you link.** Every local target exists at the moment you stop; the hook checks.
3. **Write full URLs.** Include scheme and host. Call a URL live after you fetched it this turn.
4. **One footer.** End a substantive answer with a `Files` footer listing what changed or what to
   open next, one link per line, most important first.
5. **Link what you checked.** When a path is uncertain, check it first, and describe it in prose
   until it exists.

## Footer shape

```markdown
**Files**
- [specs/ROUTING_TABLE.md](specs/ROUTING_TABLE.md): routing matrix, updated S3 ladder
- [scripts/route.py:120](scripts/route.py): admission logic
```

## Why the hook checks every stop

Turns end in different ways: a turn that ends in plain prose reports a different termination reason
than one that ends after a tool call. The reference hook checks every stop, whatever the reason,
and uses `stop_hook_active` so it asks for a repair once per turn.
