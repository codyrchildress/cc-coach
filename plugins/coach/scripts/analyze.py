#!/usr/bin/env python3
"""
coach/analyze.py — read Claude Code session transcripts and score the USER's habits.

Reads ~/.claude/projects/*/*.jsonl (Claude Code's local session logs), computes
heuristic metrics per domain, and writes:
  <out>/metrics.json        heuristic scores, metrics, weekly trend, flags
  <out>/judge_packets.md    condensed excerpts of sampled sessions for the LLM judge

Everything stays local. Obvious secrets are redacted from judge packets.
"""
import argparse
import json
import re
import statistics
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

# ----------------------------------------------------------------- patterns
EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
SUBAGENT_TOOLS = {"Task", "Agent"}
BUILTIN_COMMANDS = {
    "clear", "compact", "help", "model", "config", "cost", "init", "memory", "review",
    "permissions", "status", "doctor", "login", "logout", "resume", "mcp", "agents",
    "hooks", "plugin", "plugins", "exit", "quit", "context", "vim", "terminal-setup",
    "bug", "pr-comments", "add-dir", "export", "rewind", "usage", "output-style",
    "statusline", "ide", "upgrade", "release-notes", "todos", "bashes", "security-review",
}
VERIFY_RE = re.compile(
    r"\b(test|tests|pytest|jest|vitest|mocha|rspec|go test|cargo (test|build|check|clippy)|"
    r"npm (run )?(test|build|lint|typecheck)|pnpm|yarn (test|build|lint)|tsc|eslint|ruff|mypy|"
    r"make\b|cmake --build|msbuild|dotnet (build|test)|gradle|mvn|xcodebuild|"
    r"UnrealBuildTool|RunUAT|Build\.(bat|sh)|unity.*-runTests|ctest|flake8|lint)\b",
    re.I,
)
SPECIFIC_RE = re.compile(
    r"(`[^`]+`|[\w.-]+/[\w./-]+|\b\w+\.(py|ts|tsx|js|jsx|cs|cpp|h|hpp|go|rs|rb|java|kt|swift|"
    r"md|json|yaml|yml|toml|uasset|uproject|ini|sql|sh)\b|\b[a-z]+_[a-z_]+\b|\b[a-z]+[A-Z]\w+\b|"
    r"\b[A-Z][a-z]+[A-Z]\w+\b|Traceback|Error:|Exception|line \d+|https?://)"
)
CRITERIA_RE = re.compile(
    r"\b(should|must|so that|expected|expect|done when|acceptance|without breaking|"
    r"make sure|ensure|verify|constraint|don't touch|do not (change|touch|modify))\b",
    re.I,
)
CORRECTION_RE = re.compile(
    r"^\s*(no\b|nope|wrong|that'?s not|that is not|not what i|revert|undo|stop\b|"
    r"why did you|you (broke|deleted|removed|changed)|still (broken|failing|not|wrong)|"
    r"(it )?(doesn'?t|didn'?t|does not|did not) work|try again|actually,? (no|that)|"
    r"this is wrong|that broke)",
    re.I,
)
PLAN_WORDS_RE = re.compile(r"\b(plan|outline|approach|before (you )?(start|code|write)|step by step|first,)\b", re.I)
SECRET_RES = [
    re.compile(r"(sk-[A-Za-z0-9_-]{16,}|ghp_[A-Za-z0-9]{20,}|xox[abp]-[A-Za-z0-9-]{10,}|AKIA[0-9A-Z]{16})"),
    re.compile(r"(?i)((api[_-]?key|secret|token|password|passwd)\s*[:=]\s*)\S+"),
]
STOP_SHINGLE = re.compile(r"^[\W\d_]+$")


def redact(s: str) -> str:
    s = SECRET_RES[0].sub("[REDACTED]", s)
    return SECRET_RES[1].sub(lambda m: m.group(1) + "[REDACTED]", s)


def clamp(x, lo=0.0, hi=100.0):
    return max(lo, min(hi, x))


def parse_ts(s):
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None


# ----------------------------------------------------------------- parsing
def text_of(content):
    """Return (text, has_tool_result) for a user message content field."""
    if isinstance(content, str):
        return content, False
    parts, has_tr = [], False
    for b in content or []:
        if not isinstance(b, dict):
            continue
        if b.get("type") == "text":
            parts.append(b.get("text", ""))
        elif b.get("type") == "tool_result":
            has_tr = True
    return "\n".join(parts), has_tr


def parse_session(path: Path):
    s = {
        "id": path.stem, "file": str(path), "project_dir": path.parent.name,
        "cwd": None, "start": None, "end": None,
        "prompts": [],            # human-typed prompts: {text, ts, tools_before}
        "events": [],             # condensed timeline for judge packets
        "slash": [], "interrupts": [], "compactions": 0,
        "tool_calls": 0, "edits": 0, "edited_files": set(), "bash_cmds": [],
        "tool_errors": 0, "verify_runs": 0, "plan_mode": False, "todo": False,
        "subagents": 0, "skills": 0, "mcp_tools": set(), "worktree": False,
        "tokens_in": 0, "tokens_out": 0, "cache_read": 0, "cache_write": 0,
    }
    seen_msg_ids = set()
    tools_since_prompt = 0
    try:
        fh = path.open(encoding="utf-8", errors="replace")
    except OSError:
        return None
    with fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                o = json.loads(line)
            except json.JSONDecodeError:
                continue
            if o.get("isSidechain"):
                continue
            t = o.get("type")
            ts = parse_ts(o.get("timestamp"))
            if ts:
                s["start"] = s["start"] or ts
                s["end"] = ts
            if o.get("cwd") and not s["cwd"]:
                s["cwd"] = o["cwd"]
            if t == "summary" or (t == "system" and o.get("subtype") == "compact_boundary"):
                s["compactions"] += 1
                s["events"].append(("compact", ""))
                continue
            msg = o.get("message") or {}
            if t == "user":
                if o.get("isCompactSummary"):
                    continue
                txt, has_tr = text_of(msg.get("content"))
                if has_tr:
                    for b in msg.get("content") or []:
                        if isinstance(b, dict) and b.get("type") == "tool_result" and b.get("is_error"):
                            s["tool_errors"] += 1
                            s["events"].append(("err", ""))
                if not txt.strip() or o.get("isMeta"):
                    continue
                st = txt.strip()
                if st.startswith("[Request interrupted by user"):
                    s["interrupts"].append(tools_since_prompt)
                    s["events"].append(("interrupt", str(tools_since_prompt)))
                    continue
                m = re.search(r"<command-name>/?([\w:.-]+)</command-name>", st)
                if m:
                    s["slash"].append(m.group(1))
                    s["events"].append(("slash", m.group(1)))
                    args = re.search(r"<command-args>(.*?)</command-args>", st, re.S)
                    if args and args.group(1).strip():
                        s["prompts"].append({"text": args.group(1).strip(), "ts": ts, "tools_before": tools_since_prompt, "slash": m.group(1)})
                        tools_since_prompt = 0
                    continue
                if st.startswith(("<local-command-stdout>", "<command-message>", "Caveat:", "<system-reminder>", "<bash-")):
                    continue
                s["prompts"].append({"text": st, "ts": ts, "tools_before": tools_since_prompt})
                s["events"].append(("user", st))
                tools_since_prompt = 0
            elif t == "assistant":
                mid = msg.get("id")
                u = msg.get("usage") or {}
                if u and mid not in seen_msg_ids:
                    seen_msg_ids.add(mid)
                    s["tokens_in"] += u.get("input_tokens", 0) or 0
                    s["tokens_out"] += u.get("output_tokens", 0) or 0
                    s["cache_read"] += u.get("cache_read_input_tokens", 0) or 0
                    s["cache_write"] += u.get("cache_creation_input_tokens", 0) or 0
                for b in msg.get("content") or []:
                    if not isinstance(b, dict):
                        continue
                    if b.get("type") == "text" and b.get("text", "").strip():
                        s["events"].append(("asst", b["text"].strip()))
                    elif b.get("type") == "tool_use":
                        name = b.get("name", "")
                        inp = b.get("input") or {}
                        s["tool_calls"] += 1
                        tools_since_prompt += 1
                        detail = ""
                        if name in EDIT_TOOLS:
                            s["edits"] += 1
                            fp = inp.get("file_path") or inp.get("notebook_path") or ""
                            s["edited_files"].add(fp)
                            detail = fp
                        elif name == "Bash":
                            cmd = str(inp.get("command", ""))
                            s["bash_cmds"].append(cmd)
                            if VERIFY_RE.search(cmd):
                                s["verify_runs"] += 1
                            if "git worktree" in cmd:
                                s["worktree"] = True
                            detail = cmd[:120]
                        elif name == "ExitPlanMode":
                            s["plan_mode"] = True
                        elif name in ("TodoWrite", "TaskCreate"):
                            s["todo"] = True
                        elif name in SUBAGENT_TOOLS:
                            s["subagents"] += 1
                            detail = str(inp.get("description", ""))[:80]
                        elif name == "Skill":
                            s["skills"] += 1
                            detail = str(inp.get("skill", inp.get("name", "")))
                        elif name.startswith("mcp__"):
                            s["mcp_tools"].add(name.split("__")[1] if name.count("__") >= 2 else name)
                        else:
                            detail = str(inp.get("file_path") or inp.get("pattern") or inp.get("url") or "")[:100]
                        s["events"].append(("tool", f"{name} {detail}".strip()))
    if not s["prompts"]:
        return None
    return s


# ----------------------------------------------------------------- features
def opener_features(text):
    words = len(text.split())
    specific = bool(SPECIFIC_RE.search(text))
    criteria = bool(CRITERIA_RE.search(text))
    vague = words < 12 and not specific
    return words, specific, criteria, vague


def is_custom_slash(name):
    base = name.split(":")[-1].lower()
    return ":" in name or base not in BUILTIN_COMMANDS


def shingles(text, n=6):
    toks = re.findall(r"[a-z0-9_./-]+", text.lower())
    out = set()
    for i in range(len(toks) - n + 1):
        sh = " ".join(toks[i:i + n])
        if not STOP_SHINGLE.match(sh):
            out.add(sh)
    return out


def repeated_spans(texts_by_session, rep, n=6):
    """Rebuild readable phrases: maximal token spans covered by repeated shingles."""
    spans = Counter()
    for texts in texts_by_session:
        found = set()
        for text in texts:
            toks = re.findall(r"[a-z0-9_./-]+", text.lower())
            cov = [False] * len(toks)
            for i in range(len(toks) - n + 1):
                if " ".join(toks[i:i + n]) in rep:
                    for j in range(i, i + n):
                        cov[j] = True
            i = 0
            while i < len(toks):
                if cov[i]:
                    j = i
                    while j < len(toks) and cov[j]:
                        j += 1
                    found.add(" ".join(toks[i:j]))
                    i = j
                else:
                    i += 1
        spans.update(found)
    out = []
    for sp, c in spans.most_common():
        if c < 2 or any(sp in o["phrase"] for o in out):
            continue
        out.append({"phrase": sp if len(sp) < 160 else sp[:157] + "…", "sessions": c, "words": len(sp.split())})
    return sorted(out, key=lambda o: -(o["sessions"] * o["words"]))[:6]


# ----------------------------------------------------------------- scoring
def score_sessions(sessions, project_claude_md=None, global_claude_md=False):
    """Heuristic scores per domain for a list of sessions. Returns dict domain -> {score, metrics}."""
    out = {}
    if not sessions:
        return out
    openers = [s["prompts"][0]["text"] for s in sessions]
    feats = [opener_features(t) for t in openers]
    all_prompts = [p for s in sessions for p in s["prompts"]]
    n_prompts = len(all_prompts)

    # --- context
    spec = sum(f[1] for f in feats) / len(feats)
    crit = sum(f[2] for f in feats) / len(feats)
    vague = sum(f[3] for f in feats) / len(feats)
    med_words = statistics.median(f[0] for f in feats)
    out["context"] = {
        "score": round(clamp(100 * (0.40 * spec + 0.20 * crit + 0.25 * (1 - vague) + 0.15 * min(1, med_words / 40)))),
        "metrics": {
            "Openers with concrete specifics": f"{spec:.0%}",
            "Openers stating success criteria": f"{crit:.0%}",
            "Vague openers (<12 words, nothing concrete)": f"{vague:.0%}",
            "Median opener length": f"{med_words:.0f} words",
        },
    }

    # --- scoping
    big = [s for s in sessions if s["edits"] >= 8 or s["tool_calls"] >= 40]
    if big:
        planned = [s for s in big if s["plan_mode"] or s["todo"] or PLAN_WORDS_RE.search(s["prompts"][0]["text"])]
        rate = len(planned) / len(big)
        mega = sum(1 for s in sessions if s["edits"] >= 40 or len(s["edited_files"]) >= 25) / len(sessions)
        out["scoping"] = {
            "score": round(clamp(35 + 65 * rate - 40 * mega)),
            "metrics": {
                "Large sessions (8+ edits or 40+ tool calls)": str(len(big)),
                "Large sessions that started with a plan": f"{rate:.0%}",
                "Plan mode used": f"{sum(s['plan_mode'] for s in sessions)} sessions",
                "Mega-sessions (40+ edits or 25+ files)": f"{mega:.0%}",
            },
        }

    # --- context hygiene
    substantial = [s for s in sessions if len(s["prompts"]) >= 10] or sessions
    comp = sum(1 for s in substantial if s["compactions"] > 0) / len(substantial)
    longr = sum(1 for s in sessions if len(s["prompts"]) >= 60) / len(sessions)
    clears = sum(1 for s in sessions for c in s["slash"] if c in ("clear", "compact"))
    out["hygiene"] = {
        "score": round(clamp(100 - 55 * comp - 45 * longr)),
        "metrics": {
            "Substantial sessions that hit compaction": f"{comp:.0%}",
            "Marathon sessions (60+ prompts)": f"{longr:.0%}",
            "Median prompts per session": f"{statistics.median(len(s['prompts']) for s in sessions):.0f}",
            "/clear + /compact used": f"{clears}×",
        },
    }

    # --- persistent knowledge
    by_proj = defaultdict(list)
    for s in sessions:
        by_proj[s["cwd"] or s["project_dir"]].append(s)
    repeated = []
    for proj, ss in by_proj.items():
        if len(ss) < 3:
            continue
        cnt = Counter()
        texts_by_session = []
        for s in ss:
            # re-explained context lives in openers and long prompts, not "do the same for X"
            texts = [p["text"] for idx, p in enumerate(s["prompts"]) if idx == 0 or len(p["text"].split()) >= 25]
            texts_by_session.append(texts)
            sh = set()
            for t in texts:
                sh |= shingles(t)
            cnt.update(sh)
        thresh = max(3, int(0.2 * len(ss)))
        rep = {k for k, v in cnt.items() if v >= thresh}
        if rep:
            for ph in repeated_spans(texts_by_session, rep):
                ph["project"] = proj
                repeated.append(ph)
    m = {"Repeated context phrases across sessions": str(len(repeated))}
    if project_claude_md is not None:
        projs = [p for p in by_proj if p in project_claude_md]
        cov = (sum(project_claude_md[p] for p in projs) / len(projs)) if projs else 0
        m["Projects with a CLAUDE.md"] = f"{cov:.0%}"
        m["Global ~/.claude/CLAUDE.md"] = "yes" if global_claude_md else "no"
        mem_score = 60 * cov + 10 * global_claude_md + 30 * (1 - min(1, len(repeated) / 5))
    else:
        mem_score = 100 - min(100, len(repeated) * 20)
    out["memory"] = {"score": round(clamp(mem_score)), "metrics": m, "repeated": repeated[:12]}

    # --- verification
    edit_sessions = [s for s in sessions if s["edits"] >= 2]
    if edit_sessions:
        vr = sum(1 for s in edit_sessions if s["verify_runs"] > 0) / len(edit_sessions)
        asked = sum(1 for s in edit_sessions if any(re.search(r"\b(test|build|run it|verify|check that|compile)\b", p["text"], re.I) for p in s["prompts"])) / len(edit_sessions)
        out["verification"] = {
            "score": round(clamp(15 + 60 * vr + 25 * asked)),
            "metrics": {
                "Edit sessions with a test/build/lint run": f"{vr:.0%}",
                "Edit sessions where you asked for verification": f"{asked:.0%}",
                "Edit sessions analyzed": str(len(edit_sessions)),
            },
        }

    # --- course correction
    corrections = [p for p in all_prompts if CORRECTION_RE.search(p["text"])]
    corr_rate = len(corrections) / max(1, n_prompts)
    loop_sessions = 0
    for s in sessions:
        streak = best = 0
        for p in s["prompts"]:
            streak = streak + 1 if CORRECTION_RE.search(p["text"]) else 0
            best = max(best, streak)
        loop_sessions += best >= 3
    loop_rate = loop_sessions / len(sessions)
    ints = [i for s in sessions for i in s["interrupts"]]
    late = sum(1 for i in ints if i >= 15) / len(ints) if ints else 0
    out["correction"] = {
        "score": round(clamp(100 - 180 * corr_rate - 60 * loop_rate - 25 * late)),
        "metrics": {
            "Prompts that are corrections": f"{corr_rate:.0%}",
            "Sessions with a 3+ correction loop": f"{loop_rate:.0%}",
            "Interrupts": str(len(ints)),
            "Late interrupts (15+ tool calls in)": f"{late:.0%}" if ints else "—",
        },
    }

    # --- leverage
    feats_used = {
        "Subagents": sum(s["subagents"] for s in sessions),
        "Custom slash commands": sum(1 for s in sessions for c in s["slash"] if is_custom_slash(c)),
        "Skills": sum(s["skills"] for s in sessions),
        "MCP servers": len(set().union(*[s["mcp_tools"] for s in sessions])),
        "Plan mode": sum(s["plan_mode"] for s in sessions),
        "Git worktrees": sum(s["worktree"] for s in sessions),
    }
    used = sum(1 for v in feats_used.values() if v)
    out["leverage"] = {
        "score": round(clamp(20 + 14 * used)),
        "metrics": {k: str(v) for k, v in feats_used.items()},
    }

    # --- efficiency
    tc = sum(s["tool_calls"] for s in sessions)
    err_rate = sum(s["tool_errors"] for s in sessions) / max(1, tc)
    total_in = sum(s["tokens_in"] + s["cache_read"] + s["cache_write"] for s in sessions)
    cache_hit = sum(s["cache_read"] for s in sessions) / max(1, total_in)
    ppe = statistics.median(len(s["prompts"]) for s in edit_sessions) if edit_sessions else 0
    out["efficiency"] = {
        "score": round(clamp(100 - 40 * min(1, ppe / 40) - 120 * err_rate - 25 * corr_rate)),
        "metrics": {
            "Median prompts per edit session": f"{ppe:.0f}",
            "Tool-call error rate": f"{err_rate:.0%}",
            "Cache hit ratio": f"{cache_hit:.0%}",
            "Output tokens": f"{sum(s['tokens_out'] for s in sessions):,}",
        },
    }
    return out


# ----------------------------------------------------------------- judge packets
def condense(s, budget=5000):
    lines = [f"### Session {s['id'][:8]} · {s['cwd'] or s['project_dir']} · "
             f"{s['start']:%Y-%m-%d %H:%M} · {len(s['prompts'])} prompts, {s['tool_calls']} tool calls, "
             f"{s['edits']} edits, {s['compactions']} compactions"]
    tool_run, last_text = [], [None]

    def flush():
        if tool_run:
            c = Counter(x.split(" ")[0] for x in tool_run)
            sample = "; ".join(dict.fromkeys(tool_run))
            lines.append(f"    [tools ×{len(tool_run)}: {', '.join(f'{k}×{v}' for k, v in c.items())} — e.g. {sample[:220]}]")
            tool_run.clear()
        if last_text[0]:
            t = last_text[0]
            lines.append("  claude: " + redact(t[:280]).replace("\n", " ") + ("…" if len(t) > 280 else ""))
            last_text[0] = None

    for kind, txt in s["events"]:
        if kind == "tool":
            tool_run.append(txt)
            continue
        if kind == "asst":
            last_text[0] = txt  # keep only Claude's latest words in each run
            continue
        if kind == "err":
            tool_run.append("✗error")
            continue
        flush()
        if kind == "user":
            lines.append("USER: " + redact(txt[:1500]).replace("\n", "\n      "))
        elif kind == "interrupt":
            lines.append(f"  ⟂ USER INTERRUPTED (after {txt} tool calls)")
        elif kind == "compact":
            lines.append("  ⧉ CONTEXT COMPACTED")
        elif kind == "slash":
            lines.append(f"USER ran /{txt}")
    flush()
    out = "\n".join(lines)
    if len(out) > budget:
        head, tail = out[: int(budget * 0.6)], out[-int(budget * 0.35):]
        out = head + "\n    […middle of session omitted…]\n" + tail
    return out


def pick_sample(sessions, k):
    """Diverse sample: most corrections, largest, most recent, then fill."""
    def corr(s):
        return sum(1 for p in s["prompts"] if CORRECTION_RE.search(p["text"]))
    chosen, seen = [], set()
    pools = [
        sorted(sessions, key=lambda s: -corr(s)),
        sorted(sessions, key=lambda s: -s["tool_calls"]),
        sorted(sessions, key=lambda s: s["start"], reverse=True),
    ]
    i = 0
    while len(chosen) < min(k, len(sessions)):
        pool = pools[i % 3]
        for s in pool:
            if s["id"] not in seen and len(s["prompts"]) >= 2:
                chosen.append(s); seen.add(s["id"]); break
        else:
            for s in pool:
                if s["id"] not in seen:
                    chosen.append(s); seen.add(s["id"]); break
        i += 1
        if i > 3 * k + 3:
            break
    return chosen


# ----------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(Path.home() / ".claude" / "projects"))
    ap.add_argument("--days", type=int, default=30)
    ap.add_argument("--project", default="", help="substring filter on project path")
    ap.add_argument("--sample", type=int, default=10, help="sessions to include for the LLM judge")
    ap.add_argument("--out", default=str(Path.home() / ".claude" / "coach"))
    a = ap.parse_args()

    root = Path(a.root).expanduser()
    out = Path(a.out).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    cutoff = datetime.now(timezone.utc) - timedelta(days=a.days)

    sessions = []
    for f in sorted(root.glob("*/*.jsonl")):
        if a.project and a.project.lower() not in str(f).lower():
            continue
        try:
            if datetime.fromtimestamp(f.stat().st_mtime, timezone.utc) < cutoff:
                continue
        except OSError:
            continue
        s = parse_session(f)
        if s and s["start"] and s["start"] >= cutoff:
            if a.project and a.project.lower() not in (s["cwd"] or "").lower() and a.project.lower() not in str(f).lower():
                continue
            sessions.append(s)

    if not sessions:
        print(f"No sessions found under {root} in the last {a.days} days.", file=sys.stderr)
        sys.exit(2)

    # CLAUDE.md coverage (checked on this machine)
    proj_md = {}
    for s in sessions:
        cwd = s["cwd"]
        if cwd and cwd not in proj_md:
            p = Path(cwd)
            proj_md[cwd] = (p / "CLAUDE.md").exists() or (p / ".claude" / "CLAUDE.md").exists() or (p / "CLAUDE.local.md").exists()
    global_md = (Path.home() / ".claude" / "CLAUDE.md").exists()

    domains = score_sessions(sessions, proj_md, global_md)

    # weekly trend (heuristic only)
    weeks = defaultdict(list)
    for s in sessions:
        wk = (s["start"] - timedelta(days=s["start"].weekday())).date().isoformat()
        weeks[wk].append(s)
    weekly = []
    for wk in sorted(weeks):
        sc = score_sessions(weeks[wk])
        weekly.append({"week": wk, "sessions": len(weeks[wk]), "scores": {k: v["score"] for k, v in sc.items()}})

    projects = Counter(s["cwd"] or s["project_dir"] for s in sessions)
    sample = pick_sample(sessions, a.sample)

    metrics = {
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "window_days": a.days,
        "project_filter": a.project or None,
        "totals": {
            "sessions": len(sessions),
            "prompts": sum(len(s["prompts"]) for s in sessions),
            "tool_calls": sum(s["tool_calls"] for s in sessions),
            "edits": sum(s["edits"] for s in sessions),
            "projects": len(projects),
            "first": min(s["start"] for s in sessions).isoformat(),
            "last": max(s["end"] for s in sessions).isoformat(),
        },
        "projects": [{"path": p, "sessions": n, "claude_md": proj_md.get(p)} for p, n in projects.most_common(12)],
        "domains": domains,
        "weekly": weekly,
        "sampled_sessions": [s["id"][:8] for s in sample],
    }
    (out / "metrics.json").write_text(json.dumps(metrics, indent=2, default=str))

    hdr = (f"# Judge packets — {len(sample)} sampled sessions of {len(sessions)} "
           f"(last {a.days} days)\n\nLegend: USER = what the user typed; claude = assistant text (truncated); "
           f"[tools ×N] = collapsed tool calls (✗error = a failed call); ⟂ = user interrupt; ⧉ = compaction.\n\n")
    (out / "judge_packets.md").write_text(hdr + "\n\n".join(condense(s) for s in sample))

    print(json.dumps({
        "out_dir": str(out), "sessions": len(sessions), "sampled": len(sample),
        "heuristic_scores": {k: v["score"] for k, v in domains.items()},
    }, indent=2))


if __name__ == "__main__":
    main()
