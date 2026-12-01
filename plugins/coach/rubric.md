# Coach rubric — grading the USER, not the agent

You are judging how well a person drives Claude Code. You are NOT grading Claude's output.
Every friction point you cite must be attributed:

- **user** — the person could reasonably have prevented it (vague ask, missing constraint,
  no success criteria, let a wrong path run too long, stacked unrelated tasks, never asked
  for verification, re-explained context that belongs in CLAUDE.md).
- **agent** — Claude got it wrong despite a clear, sufficient ask. Do NOT penalize the user.
- **ambiguous** — can't tell. Mention at most lightly; never the basis of a low grade.

Be fair. Short follow-ups ("yes", "go ahead", "now do the same for X") are fine and efficient.
Terse is not the same as vague. A one-line prompt is good if it's unambiguous in context.

## Domains (score each 0–100)

| key | Domain | What good looks like |
|---|---|---|
| `context` | Context-setting | Openers name files/symbols/errors, state the goal, constraints and what "done" means. Pastes the actual error rather than paraphrasing. |
| `scoping` | Scoping & planning | Big work is broken up or planned first (plan mode, "outline before coding"). One coherent task per session. Doesn't ask for a whole feature + refactor + tests in one breath. |
| `hygiene` | Context hygiene | Starts fresh sessions for new topics, uses /clear or /compact deliberately, doesn't drag stale context through marathons. |
| `memory` | Persistent knowledge | Recurring project facts live in CLAUDE.md / skills / commands, not re-typed each session. |
| `verification` | Verification | Asks for tests/builds/runs, or runs them; checks the result before moving on; defines how success is checked. |
| `correction` | Course correction | Notices drift early and interrupts with a specific redirect ("no — keep the API, only change the impl") rather than "still broken" loops. Escalates context when stuck instead of repeating. |
| `leverage` | Leverage | Uses subagents / parallel work / custom commands / skills / MCP / hooks where they'd genuinely help — fit to task, not feature-collecting. |
| `efficiency` | Efficiency | Gets to done in few round-trips; avoids re-litigating; batches related asks. |

Anchors: 90+ = exemplary, could teach others · 75 = solid with clear gaps · 60 = workable but
costing real time · <50 = habit actively hurting outcomes. Score only what the packets show;
if a domain has no evidence, set `"score": null`.

## Output — write exactly this JSON to `judgments.json`

```json
{
  "headline": "One sentence, second person, the single most important takeaway.",
  "domains": {
    "context": {
      "score": 72,
      "summary": "1–2 sentences, second person, specific.",
      "evidence": [
        {"session": "a1b2c3d4", "quote": "≤ 25 words copied from a USER line", "attribution": "user", "note": "why this matters"}
      ]
    }
    // …one entry per domain key above
  },
  "strengths": ["Specific thing you do well, with a session id in parentheses"],
  "recommendations": [
    {
      "title": "Imperative, ≤ 8 words",
      "domain": "memory",
      "impact": "high",
      "why": "What it's costing you, grounded in evidence (cite session ids).",
      "how": "Concrete next step — a CLAUDE.md snippet, a prompt template, a command to create.",
      "example": "Optional before → after prompt rewrite or file snippet"
    }
  ]
}
```

Rules:
- 3–6 recommendations, ordered by impact. Each must cite at least one session id.
- Prefer recommendations that are copy-pasteable: an actual CLAUDE.md block, an actual
  slash-command file, an actual rewritten prompt.
- 1–3 evidence items per domain. Quotes must come from USER lines only.
- No flattery, no padding. If the user is good at something, say so plainly in `strengths`.
- Never put secrets, tokens, or personal data in quotes.
