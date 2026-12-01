#!/usr/bin/env python3
"""
coach/render.py — blend heuristic metrics + LLM judgments into a self-contained HTML report card.

Inputs  (in --dir): metrics.json (required), judgments.json (optional), history.json (optional)
Outputs (in --dir): report.html, report-<date>.html, history.json (appended)
"""
import argparse
import html
import json
from datetime import datetime
from pathlib import Path

DOMAINS = [
    ("context", "Context-setting", "Do your asks carry the files, constraints and definition of done?"),
    ("scoping", "Scoping & planning", "Is big work planned and right-sized?"),
    ("hygiene", "Context hygiene", "Fresh sessions for fresh topics, deliberate /clear and /compact."),
    ("memory", "Persistent knowledge", "Recurring facts live in CLAUDE.md, not your keyboard."),
    ("verification", "Verification", "Do you make it prove the change works?"),
    ("correction", "Course correction", "Early, specific redirects instead of 'still broken' loops."),
    ("leverage", "Leverage", "Subagents, commands, skills and MCP, used where they fit."),
    ("efficiency", "Efficiency", "Round-trips and tokens per thing actually done."),
]
# how much the LLM judge counts vs. the heuristic, per domain
JUDGE_W = {"context": .6, "scoping": .6, "hygiene": .3, "memory": .4,
           "verification": .5, "correction": .7, "leverage": .4, "efficiency": .6}
TREND_KEYS = ["context", "verification", "hygiene", "correction"]
TREND_COLORS = {"context": "#5b8def", "verification": "#2fa37a", "hygiene": "#d08a2c", "correction": "#c2577a"}


def letter(score):
    if score is None:
        return "—"
    for cut, g in [(90, "A"), (85, "A-"), (80, "B+"), (75, "B"), (70, "B-"), (65, "C+"),
                   (60, "C"), (55, "C-"), (50, "D+"), (45, "D")]:
        if score >= cut:
            return g
    return "F"


def tone(score):
    if score is None:
        return "na"
    return "good" if score >= 80 else "ok" if score >= 65 else "warn" if score >= 50 else "bad"


def e(x):
    return html.escape(str(x if x is not None else ""))


def blend(h, j, key):
    if h is None and j is None:
        return None
    if j is None:
        return h
    if h is None:
        return j
    w = JUDGE_W.get(key, .5)
    return round(w * j + (1 - w) * h)


def sparkline_svg(weekly, history):
    """Multi-line weekly trend of selected heuristic domains."""
    W, H, P = 640, 180, 28
    pts = [w for w in weekly if w.get("scores")]
    if len(pts) < 2:
        return '<p class="muted">Trend appears once you have two or more weeks of sessions.</p>'
    n = len(pts)
    x = lambda i: P + i * (W - 2 * P) / (n - 1)
    y = lambda v: H - P - (v / 100) * (H - 2 * P)
    grid = "".join(
        f'<line x1="{P}" x2="{W-P}" y1="{y(v):.1f}" y2="{y(v):.1f}" class="grid"/>'
        f'<text x="{P-6}" y="{y(v)+4:.1f}" class="axis" text-anchor="end">{v}</text>'
        for v in (0, 50, 100))
    lines = ""
    for k in TREND_KEYS:
        seq = [(i, p["scores"].get(k)) for i, p in enumerate(pts) if p["scores"].get(k) is not None]
        if len(seq) < 2:
            continue
        d = " ".join(f"{'M' if j == 0 else 'L'}{x(i):.1f},{y(v):.1f}" for j, (i, v) in enumerate(seq))
        c = TREND_COLORS[k]
        lines += f'<path d="{d}" fill="none" stroke="{c}" stroke-width="2.2" stroke-linejoin="round"/>'
        li, lv = seq[-1]
        lines += f'<circle cx="{x(li):.1f}" cy="{y(lv):.1f}" r="3.5" fill="{c}"><title>{k}: {lv}</title></circle>'
    labels = "".join(
        f'<text x="{x(i):.1f}" y="{H-8}" class="axis" text-anchor="middle">{p["week"][5:]}</text>'
        for i, p in enumerate(pts) if n <= 8 or i % max(1, n // 6) == 0 or i == n - 1)
    legend = "".join(f'<span class="lg"><i style="background:{TREND_COLORS[k]}"></i>{k}</span>' for k in TREND_KEYS)
    return (f'<svg viewBox="0 0 {W} {H}" class="trend" role="img" aria-label="Weekly heuristic scores">'
            f'{grid}{lines}{labels}</svg><div class="legend">{legend}</div>')


def history_strip(history):
    if len(history) < 2:
        return ""
    cells = "".join(
        f'<div class="hcell t-{tone(h["overall"])}" title="{e(h["date"])}: {h["overall"]}">'
        f'<b>{letter(h["overall"])}</b><small>{e(h["date"][5:10])}</small></div>'
        for h in history[-12:])
    return f'<div class="hist"><span class="muted">Past report cards</span>{cells}</div>'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=str(Path.home() / ".claude" / "coach"))
    a = ap.parse_args()
    d = Path(a.dir).expanduser()
    m = json.loads((d / "metrics.json").read_text())
    jpath = d / "judgments.json"
    j = json.loads(jpath.read_text()) if jpath.exists() else {}
    jd = j.get("domains", {})
    hpath = d / "history.json"
    history = json.loads(hpath.read_text()) if hpath.exists() else []

    rows, finals = [], {}
    for key, name, blurb in DOMAINS:
        h = (m["domains"].get(key) or {}).get("score")
        js = (jd.get(key) or {}).get("score")
        f = blend(h, js, key)
        finals[key] = f
        rows.append((key, name, blurb, h, js, f))
    scored = [v for v in finals.values() if v is not None]
    overall = round(sum(scored) / len(scored)) if scored else None

    # ---------- domain cards
    cards = ""
    for key, name, blurb, h, js, f in rows:
        md = m["domains"].get(key) or {}
        jj = jd.get(key) or {}
        metrics = "".join(f"<tr><td>{e(k)}</td><td>{e(v)}</td></tr>" for k, v in (md.get("metrics") or {}).items())
        ev = ""
        for it in (jj.get("evidence") or [])[:3]:
            att = (it.get("attribution") or "ambiguous").lower()
            ev += (f'<li><span class="chip a-{e(att)}">{e(att)}</span> '
                   f'<q>{e(it.get("quote"))}</q> <span class="sid">{e(it.get("session"))}</span>'
                   f'<div class="note">{e(it.get("note"))}</div></li>')
        extra = ""
        if key == "memory" and md.get("repeated"):
            extra = '<div class="rep"><div class="lbl">Phrases you keep re-typing</div>' + "".join(
                f'<div class="ph"><code>{e(r["phrase"])}…</code><span>{r["sessions"]} sessions</span></div>'
                for r in md["repeated"][:5]) + "</div>"
        bars = ""
        if h is not None:
            bars += f'<div class="mk h" style="left:{h}%" title="Heuristic {h}"></div>'
        if js is not None:
            bars += f'<div class="mk j" style="left:{js}%" title="Judge {js}"></div>'
        cards += f"""
<section class="card t-{tone(f)}" id="d-{key}">
  <header><div><h3>{e(name)}</h3><p class="muted">{e(blurb)}</p></div>
  <div class="grade">{letter(f)}<small>{'' if f is None else f}</small></div></header>
  <div class="bar"><div class="fill" style="width:{f or 0}%"></div>{bars}</div>
  <div class="src"><span><i class="dot h"></i>heuristic {h if h is not None else '—'}</span>
  <span><i class="dot j"></i>judge {js if js is not None else '—'}</span></div>
  {f'<p class="sum">{e(jj.get("summary"))}</p>' if jj.get("summary") else ''}
  {f'<ul class="ev">{ev}</ul>' if ev else ''}
  {extra}
  {f'<details><summary>Signals</summary><table>{metrics}</table></details>' if metrics else ''}
</section>"""

    # ---------- recommendations
    recs = ""
    for i, r in enumerate(j.get("recommendations") or [], 1):
        imp = (r.get("impact") or "medium").lower()
        ex = f'<pre>{e(r.get("example"))}</pre>' if r.get("example") else ""
        recs += f"""
<article class="rec">
  <div class="num">{i}</div>
  <div class="body">
    <h4>{e(r.get("title"))} <span class="chip i-{e(imp)}">{e(imp)} impact</span>
    <a class="chip dom" href="#d-{e(r.get('domain'))}">{e(r.get("domain"))}</a></h4>
    <p><b>Why.</b> {e(r.get("why"))}</p>
    <p><b>How.</b> {e(r.get("how"))}</p>{ex}
  </div>
</article>"""
    if not recs:
        recs = '<p class="muted">No judgments yet. Run <code>/coach:grade</code> inside Claude Code to get recommendations.</p>'

    strengths = "".join(f"<li>{e(s)}</li>" for s in (j.get("strengths") or []))
    t = m["totals"]
    projects = "".join(
        f'<tr><td>{e(p["path"])}</td><td>{p["sessions"]}</td>'
        f'<td>{"✓" if p.get("claude_md") else ("✗" if p.get("claude_md") is False else "—")}</td></tr>'
        for p in m.get("projects", []))
    gen = datetime.fromisoformat(m["generated"]).strftime("%b %d, %Y %H:%M UTC")

    page = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Claude Code report card — {letter(overall)}</title>
<style>
:root{{--bg:#f6f4ef;--panel:#fffdf8;--ink:#1d1c1a;--muted:#6f6a61;--line:#e4dfd4;
--good:#2f9e6f;--ok:#5b8def;--warn:#d08a2c;--bad:#c94f4f;--na:#a9a398;--h:#8a8478;--j:#1d1c1a;
--serif:ui-serif,"Iowan Old Style","Palatino Linotype",Palatino,Georgia,serif;
--sans:ui-sans-serif,-apple-system,"Segoe UI",Inter,Roboto,sans-serif;--mono:ui-monospace,"SF Mono",Menlo,Consolas,monospace}}
@media (prefers-color-scheme:dark){{:root{{--bg:#151412;--panel:#1d1c19;--ink:#ece8df;--muted:#9c968a;--line:#2f2d29;--j:#ece8df;--h:#7d776c}}}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--ink);font:15px/1.55 var(--sans)}}
.wrap{{max-width:1180px;margin:0 auto;padding:40px 28px 80px}}
.muted{{color:var(--muted)}}code{{font-family:var(--mono);font-size:.88em}}
.hero{{display:grid;grid-template-columns:auto 1fr;gap:36px;align-items:center;padding-bottom:28px;border-bottom:1px solid var(--line)}}
.big{{font:700 112px/1 var(--serif);letter-spacing:-4px;width:180px;height:180px;display:grid;place-items:center;border-radius:28px;
background:var(--panel);border:1px solid var(--line);position:relative}}
.big small{{position:absolute;bottom:14px;font:600 13px var(--sans);letter-spacing:0;color:var(--muted)}}
.t-good .grade,.big.t-good{{color:var(--good)}}.t-ok .grade,.big.t-ok{{color:var(--ok)}}.t-warn .grade,.big.t-warn{{color:var(--warn)}}.t-bad .grade,.big.t-bad{{color:var(--bad)}}
.eyebrow{{text-transform:uppercase;letter-spacing:.14em;font-size:12px;color:var(--muted);font-weight:600}}
h1{{font:600 34px/1.15 var(--serif);margin:6px 0 10px;max-width:760px}}
.stats{{display:flex;flex-wrap:wrap;gap:22px;margin-top:14px}}.stats div b{{display:block;font:600 22px var(--serif)}}.stats div span{{font-size:12px;color:var(--muted)}}
.hist{{display:flex;gap:6px;align-items:center;margin-top:16px;flex-wrap:wrap}}.hist .muted{{font-size:12px;margin-right:6px}}
.hcell{{border:1px solid var(--line);border-radius:8px;padding:3px 8px;text-align:center;background:var(--panel)}}.hcell b{{display:block;font-family:var(--serif)}}.hcell small{{font-size:10px;color:var(--muted)}}
.hcell.t-good b{{color:var(--good)}}.hcell.t-ok b{{color:var(--ok)}}.hcell.t-warn b{{color:var(--warn)}}.hcell.t-bad b{{color:var(--bad)}}
h2{{font:600 22px var(--serif);margin:44px 0 16px}}
.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(330px,1fr));gap:16px}}
.card{{background:var(--panel);border:1px solid var(--line);border-radius:16px;padding:18px 20px}}
.card header{{display:flex;justify-content:space-between;gap:12px}}.card h3{{margin:0;font:600 17px var(--serif)}}.card header p{{margin:2px 0 0;font-size:13px}}
.grade{{font:700 38px/1 var(--serif);text-align:right;min-width:62px}}.grade small{{display:block;font:500 12px var(--sans);color:var(--muted);margin-top:4px}}
.t-na .grade{{color:var(--na)}}
.bar{{position:relative;height:8px;border-radius:99px;background:var(--line);margin:14px 0 6px}}
.fill{{height:100%;border-radius:99px;background:currentColor}}
.t-good .bar{{color:var(--good)}}.t-ok .bar{{color:var(--ok)}}.t-warn .bar{{color:var(--warn)}}.t-bad .bar{{color:var(--bad)}}
.mk{{position:absolute;top:-4px;width:3px;height:16px;border-radius:2px;transform:translateX(-1px)}}.mk.h{{background:var(--h)}}.mk.j{{background:var(--j)}}
.src{{display:flex;gap:14px;font-size:12px;color:var(--muted)}}.dot{{display:inline-block;width:8px;height:8px;border-radius:2px;margin-right:5px}}.dot.h{{background:var(--h)}}.dot.j{{background:var(--j)}}
.sum{{margin:12px 0 6px}}
.ev{{list-style:none;padding:0;margin:10px 0 0;display:grid;gap:10px}}.ev li{{font-size:13.5px;border-left:2px solid var(--line);padding-left:10px}}
.ev q{{font-style:italic}}.sid{{font:11px var(--mono);color:var(--muted);margin-left:4px}}.note{{color:var(--muted);font-size:12.5px;margin-top:2px}}
.chip{{display:inline-block;font:600 10.5px var(--sans);text-transform:uppercase;letter-spacing:.06em;padding:2px 7px;border-radius:99px;border:1px solid var(--line);vertical-align:2px;color:var(--muted);text-decoration:none}}
.a-user{{color:var(--warn);border-color:currentColor}}.a-agent{{color:var(--ok);border-color:currentColor}}
.i-high{{color:var(--bad);border-color:currentColor}}.i-medium{{color:var(--warn);border-color:currentColor}}.i-low{{color:var(--muted)}}
details{{margin-top:12px;font-size:13px}}summary{{cursor:pointer;color:var(--muted)}}
table{{width:100%;border-collapse:collapse;margin-top:6px}}td{{padding:5px 0;border-bottom:1px solid var(--line);vertical-align:top}}td:last-child{{text-align:right;font-variant-numeric:tabular-nums;padding-left:12px}}
.rep{{margin-top:12px}}.lbl{{font-size:12px;color:var(--muted);margin-bottom:4px}}.ph{{display:flex;justify-content:space-between;gap:8px;font-size:12.5px;padding:3px 0}}.ph span{{color:var(--muted);white-space:nowrap}}
.recs{{display:grid;gap:14px}}
.rec{{display:grid;grid-template-columns:44px 1fr;gap:14px;background:var(--panel);border:1px solid var(--line);border-radius:16px;padding:18px 20px}}
.num{{font:700 28px var(--serif);color:var(--muted)}}.rec h4{{margin:2px 0 8px;font:600 17px var(--serif)}}.rec p{{margin:6px 0}}
pre{{background:var(--bg);border:1px solid var(--line);border-radius:10px;padding:12px 14px;overflow:auto;font:12.5px/1.5 var(--mono);white-space:pre-wrap}}
.two{{display:grid;grid-template-columns:1.4fr 1fr;gap:16px}}@media(max-width:860px){{.two,.hero{{grid-template-columns:1fr}}}}
.panel{{background:var(--panel);border:1px solid var(--line);border-radius:16px;padding:18px 20px}}
.trend{{width:100%;height:auto}}.trend .grid{{stroke:var(--line)}}.trend .axis{{fill:var(--muted);font:11px var(--sans)}}
.legend{{display:flex;gap:14px;font-size:12px;color:var(--muted);margin-top:4px}}.lg i{{display:inline-block;width:10px;height:3px;border-radius:2px;margin-right:5px;vertical-align:3px}}
.strengths li{{margin:6px 0}}
footer{{margin-top:48px;color:var(--muted);font-size:12px}}
</style></head><body><div class="wrap">
<div class="hero">
  <div class="big t-{tone(overall)}">{letter(overall)}<small>{overall if overall is not None else ''} / 100</small></div>
  <div>
    <div class="eyebrow">Claude Code report card · last {m['window_days']} days{(' · ' + e(m['project_filter'])) if m.get('project_filter') else ''}</div>
    <h1>{e(j.get('headline') or 'Heuristic grades only. Run /coach:grade for the full judged report.')}</h1>
    <div class="stats">
      <div><b>{t['sessions']}</b><span>sessions</span></div><div><b>{t['prompts']:,}</b><span>prompts</span></div>
      <div><b>{t['tool_calls']:,}</b><span>tool calls</span></div><div><b>{t['edits']:,}</b><span>edits</span></div>
      <div><b>{t['projects']}</b><span>projects</span></div><div><b>{len(m.get('sampled_sessions', []))}</b><span>sessions judged</span></div>
    </div>
    {history_strip([h for h in history if h['date'][:10] != m['generated'][:10]] + ([{'date': m['generated'], 'overall': overall}] if overall is not None else []))}
  </div>
</div>

<h2>What to work on</h2>
<div class="recs">{recs}</div>

<h2>Grades by domain</h2>
<div class="grid">{cards}</div>

<div class="two">
  <div><h2>Weekly trend</h2><div class="panel">{sparkline_svg(m.get('weekly', []), history)}</div></div>
  <div><h2>What you do well</h2><div class="panel">{f'<ul class="strengths">{strengths}</ul>' if strengths else '<p class="muted">Shows up after a judged run.</p>'}</div></div>
</div>

<h2>Projects</h2>
<div class="panel"><table><tr><td class="muted">Project</td><td class="muted">Sessions</td><td class="muted">CLAUDE.md</td></tr>{projects}</table></div>

<footer>Generated {e(gen)} · Grades blend local heuristics (grey tick) with a rubric-based review of sampled sessions (dark tick).
The judge attributes each friction point to you, the agent, or neither, and only "user" items count against you. Everything stays on this machine.</footer>
</div></body></html>"""

    (d / "report.html").write_text(page, encoding="utf-8")
    stamp = datetime.now().strftime("%Y-%m-%d")
    (d / f"report-{stamp}.html").write_text(page, encoding="utf-8")
    if overall is not None:
        history = [h for h in history if h["date"][:10] != m["generated"][:10]]
        history.append({"date": m["generated"], "overall": overall, "domains": finals})
        hpath.write_text(json.dumps(history[-52:], indent=2))
    print(str(d / "report.html"))


if __name__ == "__main__":
    main()
