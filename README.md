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

## Roadmap
- **Live panel:** hooks (`UserPromptSubmit`, `PostToolUse`, `Stop`) feed a rolling score and nudges ("third correction in a row, try restating the constraint").
- Per-project report cards, plus CLAUDE.md suggestions you can apply in one click.
- Team mode: an anonymized, aggregated version for onboarding.
