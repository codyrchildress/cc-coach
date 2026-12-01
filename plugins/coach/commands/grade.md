---
description: Grade how well YOU are using Claude Code — per-domain report card with recommendations
argument-hint: "[--days N] [--project substring] [--sample N]"
allowed-tools: Bash(python3:*), Bash(python:*), Bash(open:*), Bash(xdg-open:*), Bash(start:*), Read, Write
---

You are running the **Coach** report card. You grade the *user's* habits with Claude Code, not your own performance. Work through these steps without asking questions.

## 1. Collect metrics

Run (use `python` if `python3` is unavailable):

```
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/analyze.py" $ARGUMENTS
```

It prints a JSON summary with `out_dir`. If it exits with "No sessions found", tell the user and stop.

## 2. Judge the sampled sessions

Read these files:
- `${CLAUDE_PLUGIN_ROOT}/rubric.md`: the rubric and the exact output schema
- `<out_dir>/judge_packets.md`: condensed transcripts of the sampled sessions
- `<out_dir>/metrics.json`: heuristic scores; use them as context, but judge from the packets

Apply the rubric honestly. Attribute every friction point to user, agent, or ambiguous, and do not penalize the user for agent mistakes. Leave out the current `/coach:grade` session.

Write your judgment as valid JSON to `<out_dir>/judgments.json`, matching the rubric schema exactly. Write plain JSON with no comments.

## 3. Render the report

```
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/render.py" --dir "<out_dir>"
```

It prints the path to `report.html`. Open it with `open` on macOS, `start ""` on Windows, or `xdg-open` on Linux. If that fails, just print the path.

## 4. Reply in chat

Keep it short:
- the overall grade and the headline
- the top 3 recommendations, one line each
- the report path
