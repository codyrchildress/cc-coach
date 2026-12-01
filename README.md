# Coach: a Claude Code report card for the human

`/coach:grade` reads your local Claude Code session history and grades **you**, not the agent, across eight domains:

| Domain | Asks |
|---|---|
| Context-setting | Do your asks carry files, constraints and a definition of done? |
| Scoping & planning | Is big work planned and right-sized? |
| Context hygiene | Fresh sessions for fresh topics, deliberate `/clear` and `/compact`? |
| Persistent knowledge | Do recurring facts live in CLAUDE.md, or do you re-type them? |
| Verification | Do you make Claude prove the change works? |
| Course correction | Early, specific redirects, or "still broken" loops? |
| Leverage | Subagents, commands, skills and MCP, where they fit? |
| Efficiency | How many round-trips per thing actually done? |

## How it works

1. **`scripts/analyze.py`** parses `~/.claude/projects/*/*.jsonl` and computes heuristic signals: opener specificity, compaction rate, verification runs, correction loops, repeated context across sessions, feature usage, token use. It also writes condensed excerpts of about 10 sampled sessions, with obvious secrets redacted.
2. **Claude judges** those excerpts against `rubric.md` and tags every friction point as *user*, *agent* or *ambiguous*. Only *user* items lower your grade.
3. **`scripts/render.py`** blends the heuristic and judge scores per domain and writes `~/.claude/coach/report.html`. It also keeps a history, so later report cards show the trend.

Nothing leaves your machine except the sampled excerpts, which go to the model inside your own Claude Code session.

## Install

```bash
# in Claude Code
/plugin marketplace add /path/to/cc-coach
/plugin install coach@cc-coach
```

## Use

```
/coach:grade                          # last 30 days, all projects
/coach:grade --days 14 --project ProjectBeast
/coach:grade --sample 16              # judge more sessions (slower, more tokens)
```

Heuristics only, with no LLM pass:

```bash
python3 plugins/coach/scripts/analyze.py --days 30
python3 plugins/coach/scripts/render.py
```

## Live panel

While you work, a **Coach** pane sits beside the chat (desktop app, terminal and VS Code) and updates on every prompt and tool call. Reopen it with `/coach-live`.

| Signal | Shows |
|---|---|
| Course correction | Corrections in a row, and the share of prompts that were corrections |
| Verification | Edits since the last test, build or lint run |
| Last prompt | Vague or specific, whether it names files or code, whether it says what "done" is |

Nudges appear above the prompt, with a **Dismiss** button:
- three corrections in a row: try restating the constraint, or what "done" looks like;
- five or more edits without a test or build at the end of a turn: ask Claude to prove it works.

The live pane uses the same patterns as `analyze.py` and counts only your main conversation, not subagents. It is built on Claude Code's function-hook plugin API (`hooks/register.tsx`), which is early access and may change between releases. Run its tests with `claude plugin test plugins/coach`.

## Roadmap
- Live panel: compare live signals against your last report card's baseline.
- Per-project report cards, plus CLAUDE.md suggestions you can apply in one click.
- Team mode: an anonymized, aggregated version for onboarding.
