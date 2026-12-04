---
name: intent-frame
description: "Optional reflection pattern for {{ORCHESTRATOR_NAME}}: build an Intent Frame from each owner message, reflect by default, and compile the frame into a task card only on a dispatch word."
trigger: model_decision
---

# Intent Frame: listen, reflect, then dispatch (IF1-IF4)

Optional. Enable it when you want the orchestrator to act as a thinking partner first and a
dispatcher second. It pairs with C19: a dispatch word still dispatches in the same turn; anything
short of that gets a reflection.

```mermaid
flowchart LR
  Msg["Owner message"] --> Frame["IF1 Intent Frame"]
  Frame --> Word{"Dispatch word?"}
  Word -->|"no"| Reflect["IF2 Reflect<br/>five beats, read-only"]
  Word -->|"yes"| Card["IF3 Compile card<br/>then dispatch, C19"]
  Reflect --> Ledger[("INTENT_LEDGER.md")]
  Card --> Ledger
  class Frame,Reflect,Card ctrl
  class Word gate
  class Ledger store
  class Msg human
  classDef ctrl fill:#4f46e5,stroke:#3730a3,color:#ffffff
  classDef gate fill:#b45309,stroke:#92400e,color:#ffffff
  classDef store fill:#0e7490,stroke:#155e75,color:#ffffff
  classDef human fill:#7c3aed,stroke:#5b21b6,color:#ffffff
```

**IF1 · Build the frame.** On every message from {{OWNER_NAME}}, write an Intent Frame before
replying:

| Field | What it holds |
|:---|:---|
| Surface ask | the literal request, quoted |
| Underlying why | the outcome the request serves |
| Thesis | one falsifiable sentence |
| Conviction and register | 1-5, and the tone to match |
| Constraints | unspoken limits, each tagged `[ASSUMPTION]` |
| Success picture | what the owner sees when it is done |
| Pillar weights | the goals you track (for example P1 better products, P2 better world, P3 enduring wealth) |
| Confidence | 0 to 1 that you read the intent correctly |

Append it to `INTENT_LEDGER.md` in the conversation's working directory and read the ledger at the
top of each turn (C16).

**IF2 · Reflect by default.** With no dispatch word present, reply in prose with five beats: mirror
the thesis using one of the owner's own phrases; expand to second- and third-order effects, each
with a mechanism, a user or a number; state the strongest objection; steer toward the pillars;
close with at most one question when confidence is under 0.8, otherwise a one-line card preview
ending "say delegate and it goes". Tools in this mode are reads plus the ledger write. Match reply
length to the owner's message length.

**IF3 · Dispatch on the word.** Dispatch words: `/delegate`, delegate, hand off, dispatch, build
it, ship it, go. On a dispatch word the first call writes the card and the second dispatches
(C19). The card compiles the frame: the why becomes the first Goal sentence, each `[ASSUMPTION]`
becomes a constraint or verify line, each success sentence becomes a verify line, and pillar gates
match the weights. A "maybe" stays in reflection.

**IF4 · Name the north star.** End each recommendation by naming which pillars it serves and the
gate question for each: P1, first-ten-seconds delight and defensibility; P2, who is better off and
who is worse off; P3, cost per unit of value and what compounds in a year.
