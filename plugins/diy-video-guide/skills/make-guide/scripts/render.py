#!/usr/bin/env python3
"""Render a DIY guide JSON (schema v0.4) into a single self-contained HTML page.

Usage: python3 render.py guide.json out.html [overlay.json]

The optional overlay holds one reader's setup (intake, fit gate, per-step fit).

Standard library only. The same function (render) can be called from an MCP
server tool that receives the JSON from Claude.
"""
import json
import os
import re
import sys
from html import escape
from urllib.parse import urlencode

FEEDBACK_URL = "https://github.com/andyschaefers-wq/diy-video-guides/issues/new"

TYPE_RANK = ["safety", "correction", "spec", "check", "clarification", "pro_tip", "disputed"]
TYPE_LABEL = {
    "safety": "Safety", "correction": "Correction", "spec": "Spec", "check": "Check",
    "clarification": "Clarification", "pro_tip": "Pro tip", "disputed": "Disputed",
}
SETTINGS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "settings.json")


def load_settings():
    try:
        with open(SETTINGS_PATH, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


SETTINGS = load_settings()
MAX_PRO_TIPS = SETTINGS.get("pro_tips_per_step", 1)


def max_notes(duration_s):
    """Notes allowed per step for a video of this length (settings.json notes_per_step)."""
    for tier in SETTINGS.get("notes_per_step", [{"video_up_to_min": None, "max_notes": 3}]):
        up_to = tier.get("video_up_to_min")
        if up_to is None or duration_s <= up_to * 60:
            return tier["max_notes"]
    return 3


def mmss(s):
    return f"{s // 60}:{s % 60:02d}"


def best_tier(sources):
    return min((src["tier"] for src in sources), default=3)


def may_override(sources):
    tiers = [src["tier"] for src in sources]
    return 1 in tiers or tiers.count(2) >= 2


def from_trigger(a, *kinds):
    return a.get("trigger", {}).get("kind") in kinds


WEIGHT = {"critical": 3, "normal": 2, "minor": 1}
CREDIT = {"same": 1.0, "modified": 0.5, "unknown": 0.5, "skip": 0.0, "extra_step": 0.0}


def merge_overlay(guide, ov):
    """Attach a reader overlay to the base guide. Returns warnings."""
    warnings = []
    if ov["guide_video_id"] != guide["video"]["youtube_id"]:
        raise SystemExit("overlay is for a different video")
    guide["target"], guide["gate"], guide["intake"] = ov["target"], ov["gate"], ov["intake"]
    for st in guide["steps"]:
        if st["id"] in ov.get("step_fit", {}):
            st["fit"] = ov["step_fit"][st["id"]]
    return warnings


def fit_score(guide):
    num = den = 0.0
    for st in guide["steps"]:
        w = WEIGHT[st.get("importance", "normal")]
        den += w
        num += w * CREDIT[st.get("fit", {}).get("status", "unknown")]
    return round(num / den, 2) if den else 0.0


DONT_KNOW = {"don't know", "dont know", "unknown", ""}


def unresolved_hidden(guide):
    """Blocking hidden params the reader hasn't answered (or answered 'don't know')."""
    tp = guide.get("target", {}).get("params", {})
    return [h for h in guide.get("hidden_params", []) if h.get("blocking")
            and str(tp.get(h["param"], {}).get("value", "")).strip().lower() in DONT_KNOW]


def gate_outcome(guide):
    """Recompute the gate from the data so the page can't contradict itself."""
    intake = guide.get("intake", {})
    if intake and not intake.get("complete"):
        return "need_info"
    if unresolved_hidden(guide):
        return "need_info"
    if any(d.get("hard_stop") for d in guide["target"].get("differences", [])):
        return "redirect"
    sc = fit_score(guide)
    return "go" if sc >= 0.8 else "warn" if sc >= 0.5 else "redirect"


def check(guide):
    """Enforce the credibility rules. Returns a list of warnings; fixes in place."""
    warnings = []
    MAX_PER_STEP = max_notes(guide["video"].get("duration_s", 0))
    kept_h = []
    for h in guide.get("hidden_params", []):
        t = h.get("ties_to", {})
        if not (t.get("steps") or t.get("parts")):
            warnings.append(f"hidden param {h['param']}: dropped, not tied to a step or part.")
        else:
            kept_h.append(h)
    kept_h.sort(key=lambda h: -h["cost_of_mistake"] * h["how_common"])
    guide["hidden_params"] = kept_h
    target = {k: str(v["value"]) for k, v in guide.get("target", {}).get("params", {}).items()}
    whisper = guide["video"].get("transcript_source") == "whisper"
    for step in guide["steps"]:
        if whisper and re.search(r"\d", step.get("text", "")) and not any(
                a.get("trigger", {}).get("kind") == "audio_transcript" for a in step.get("annotations", [])):
            warnings.append(f"{step['id']}: has numbers from a Whisper transcript but no audio_transcript check note; "
                            "add one unless the description or the picture confirms them.")
        anns = step.get("annotations", [])
        if target:
            keep = []
            for a in anns:
                cond = a.get("applies_to", {})
                if any(k in target and target[k] != str(v) for k, v in cond.items()):
                    warnings.append(f"{a['id']}: hidden, applies_to does not match target.")
                else:
                    keep.append(a)
            anns = keep
        if target and "fit" not in step:
            warnings.append(f"{step['id']}: target given but no fit; shown as unconfirmed.")
            step["fit"] = {"status": "unknown"}
        for a in anns:
            if a.get("overrides_video") and not may_override(a["sources"]):
                warnings.append(f"{a['id']}: overrides_video without a tier-1 or two tier-2 sources; downgraded.")
                a["overrides_video"] = False
                a["type"] = "disputed"
            if from_trigger(a, "possible_joke") and a["trigger"].get("at_s") is None:
                warnings.append(f"{a['id']}: possible_joke without at_s; the reader gets no button to judge the line.")
        # A doubtful line is kept out of the step text, so its note must not be the one the cap cuts.
        anns.sort(key=lambda a: (a["type"] != "safety" and not from_trigger(a, "possible_joke"),
                                 TYPE_RANK.index(a["type"]), best_tier(a["sources"])))
        kept, tips = [], 0
        for a in anns:
            if a["type"] == "pro_tip":
                if tips >= MAX_PRO_TIPS:
                    warnings.append(f"{a['id']}: dropped, more than {MAX_PRO_TIPS} pro tip on {step['id']}.")
                    continue
                tips += 1
            if len(kept) >= MAX_PER_STEP:
                warnings.append(f"{a['id']}: dropped, over {MAX_PER_STEP} annotations on {step['id']}.")
                continue
            kept.append(a)
        step["annotations"] = kept
    warnings += check_series(guide)
    gate = guide.get("gate")
    if gate:
        sc, out = fit_score(guide), gate_outcome(guide)
        if abs(sc - gate["score"]) > 0.02:
            warnings.append(f"gate score {gate['score']} differs from computed {sc}; using computed.")
            gate["score"] = sc
        if out != gate["outcome"]:
            warnings.append(f"gate outcome {gate['outcome']} differs from rules ({out}); using rules.")
            gate["outcome"] = out
    return warnings


def check_series(guide):
    """Fill gaps in the series list so a missing part is shown, not hidden."""
    ser = guide.get("series")
    if not ser:
        return []
    warnings = []
    parts = ser.setdefault("parts", [])
    vid = guide["video"]["youtube_id"]
    if not any(e.get("status") == "this_video" for e in parts):
        parts.append({"part": ser["part"], "youtube_id": vid, "title": guide["video"]["title"], "status": "this_video"})
    for e in parts:
        if e.get("status") == "found" and not e.get("youtube_id"):
            warnings.append(f"series part {e.get('part')}: status found but no youtube_id; shown as not found.")
            e["status"] = "not_found"
    if ser.get("of"):
        have = {e.get("part") for e in parts}
        for n in range(1, ser["of"] + 1):
            if n not in have:
                warnings.append(f"series part {n} of {ser['of']} not listed; shown as not found.")
                parts.append({"part": n, "status": "not_found"})
    parts.sort(key=lambda e: (e.get("part") is None, e.get("part") or 0))
    return warnings


def render_series(guide, where):
    """Series bar: 'top' under the summary, 'end' after the last step."""
    ser = guide.get("series")
    if not ser:
        return ""
    parts, part, of = ser["parts"], ser["part"], ser.get("of")
    missing = [e for e in parts if e["status"] == "not_found"]
    search = ser.get("search_url", "")
    search_link = (f' <a href="{escape(search)}" target="_blank" rel="noopener">Search the channel</a>.'
                   if search.startswith("https://") else "")
    of_txt = f" of {of}" if of else ""
    if where == "end":
        nxt = next((e for e in parts if e.get("part") == part + 1), None)
        if nxt is None:
            return ""
        if nxt and nxt["status"] != "not_found":
            href = escape(nxt["guide_file"]) if nxt.get("guide_file") else watch_url(nxt["youtube_id"], 0)
            label = escape(nxt.get("title") or f"Part {part + 1}")
            kind = "guide" if nxt.get("guide_file") else "video"
            body = (f'This video stops here, but the project doesn’t. Part {part + 1}: '
                    f'<a href="{href}" target="_blank" rel="noopener">{label}</a> ({kind}).')
        else:
            body = (f'This video stops here, but the project continues in part {part + 1}, '
                    f'which we couldn’t find.{search_link}')
        return f'<div class="series series-end"><p><b>Not done yet.</b> {body}</p></div>'
    lis = []
    for e in parts:
        n = f'Part {e["part"]}' if e.get("part") else "Related"
        covers = f' <span class="covers">{escape(e["covers"])}</span>' if e.get("covers") else ""
        if e["status"] == "this_video":
            lis.append(f'<li class="here"><b>{n}</b> · this guide{covers}</li>')
        elif e["status"] == "found":
            title = escape(e.get("title") or e["youtube_id"])
            link = f'<a href="{watch_url(e["youtube_id"], 0)}" target="_blank" rel="noopener">{title}</a>'
            if e.get("guide_file"):
                link += f' · <a href="{escape(e["guide_file"])}">guide</a>'
            dur = f' · {mmss(int(e["duration_s"]))}' if e.get("duration_s") else ""
            guess = ' <span class="guess">part number inferred</span>' if e.get("part_inferred") else ""
            lis.append(f'<li><b>{n}</b> · {link}{dur}{covers}{guess}</li>')
        else:
            lis.append(f'<li class="missing"><b>{n}</b> · not found{covers}</li>')
    warn = ""
    if missing:
        nums = ", ".join(str(e["part"]) for e in missing if e.get("part"))
        warn = (f'<p class="series-warn">We couldn’t find part{"s" if len(missing) > 1 else ""} {nums}. '
                f'The creator doesn’t link {"them" if len(missing) > 1 else "it"} clearly.{search_link}</p>')
    note = f'<p class="series-note">{escape(ser["note"])}</p>' if ser.get("note") else ""
    return f'''<div class="series"><h3>Part {part}{of_txt} of “{escape(ser["name"])}”</h3>
  <p class="series-sum">This guide covers one video only. The full project spans {of or "several"} videos.</p>
  <ol>{"".join(lis)}</ol>{warn}{note}</div>'''


def render_source(src):
    label = escape(src["label"])
    if src.get("url", "").startswith("https://"):
        label = f'<a href="{escape(src["url"])}" target="_blank" rel="noopener">{label}</a>'
    quote = f' <q>{escape(src["quote"])}</q>' if src.get("quote") else ""
    return f'<li><span class="tier t{src["tier"]}">Tier {src["tier"]}</span> {label}{quote}</li>'


def jump_link(vid, t):
    t = int(t)
    return (f'<a class="jump small" href="{watch_url(vid, t)}" target="yt-video" rel="noopener" '
            f'data-t="{t}">▶ {mmss(t)}</a>')


def render_annotation(a, vid):
    # Notes about the transcript itself are tier 3 too, but no commenter said them.
    community = best_tier(a["sources"]) == 3 and not from_trigger(a, "audio_transcript", "possible_joke")
    claim = escape(a["claim"])
    if community:
        claim = "Commenters suggest: " + claim
    why = f'<p class="why">{escape(a["why_it_matters"])}</p>' if a.get("why_it_matters") else ""
    trig = a["trigger"]
    trig_txt = {"comments": "Raised in comments", "missing_spec": "Missing from video",
                "safety_check": "Safety check", "known_gotcha": "Known gotcha",
                "product_docs": "From product docs",
                "audio_transcript": "Heard only in auto-transcribed audio",
                "possible_joke": "May be a joke or a movie clip"}[trig["kind"]]
    jump = f' {jump_link(vid, trig["at_s"])}' if trig.get("at_s") is not None else ""
    if trig.get("comment_threads"):
        likes = f', {trig["comment_likes"]} likes' if trig.get("comment_likes") is not None else ""
        trig_txt += f' ({trig["comment_threads"]} commenter{"s" if trig["comment_threads"] > 1 else ""}{likes})'
    sources = "".join(render_source(s) for s in a["sources"])
    return f'''
      <aside class="ann {a["type"]}{' community' if community else ''}">
        <div class="ann-head">
          <span class="badge">{TYPE_LABEL[a["type"]]}</span>
          <span class="conf {a["confidence"]}">{a["confidence"]} confidence</span>
          <span class="trig">{escape(trig_txt)}</span>{jump}
        </div>
        <p>{claim}</p>{why}
        <details><summary>Sources</summary><ul>{sources}</ul></details>
      </aside>'''


FIT_LABEL = {"same": "Same as video", "modified": "Changed for you", "skip": "Skip for you",
             "extra_step": "Extra step for you", "unknown": "Not confirmed for you"}


def render_fit(step):
    fit = step.get("fit")
    if not fit:
        return "", ""
    chip = f'<span class="fit-chip {fit["status"]}">{FIT_LABEL[fit["status"]]}</span>'
    if not fit.get("changes"):
        return chip, ""
    sources = "".join(render_source(s) for s in fit.get("sources", []))
    conf = f'<span class="conf {fit["confidence"]}">{fit["confidence"]} confidence</span>' if fit.get("confidence") else ""
    src = f"<details><summary>Sources</summary><ul>{sources}</ul></details>" if sources else ""
    return chip, f'''
      <div class="fit-box {fit["status"]}">
        <div class="ann-head"><b>For your project</b>{conf}</div>
        <p>{escape(fit["changes"])}</p>{src}
      </div>'''


def watch_url(video_id, t):
    return f"https://www.youtube.com/watch?v={escape(video_id)}&amp;t={t}s"


def render_step(i, step, vid):
    anns = "".join(render_annotation(a, vid) for a in step["annotations"])
    chip, fitbox = render_fit(step)
    status = step.get("fit", {}).get("status", "")
    quote = f'<p class="quote">“{escape(step["transcript_quote"])}”</p>' if step.get("transcript_quote") else ""
    return f'''
    <section class="step fit-{status}" id="{escape(step["id"])}">
      <div class="step-head">
        <label class="done"><input type="checkbox" data-step="{escape(step["id"])}"><span>{i}</span></label>
        <h2>{escape(step["title"])} {chip}</h2>
        <a class="jump" href="{watch_url(vid, int(step["start_s"]))}" target="yt-video" rel="noopener" data-t="{int(step["start_s"])}">▶ {mmss(int(step["start_s"]))}</a>
      </div>
      <p class="text">{escape(step["text"])}</p>{quote}{fitbox}{anns}
    </section>'''


FROM_VIDEO = ("video", "video_shown", "description")
VERIFY_TAG = ' <span class="verify" title="Heard in auto-transcribed audio and not confirmed elsewhere">verify</span>'


def heard_only(from_value, whisper):
    """A spec that only a Whisper transcript backs: the video 'said' it, nothing else confirms it."""
    return whisper and from_value in ("video", "video_said")


def render_items(title, items, whisper=False):
    if not items:
        return ""
    lis = "".join(
        f'<li>{escape(it["name"])}' + (f' <span class="itemspec">{escape(it["spec"])}</span>' if it.get("spec") else "")
        + (VERIFY_TAG if it.get("spec") and heard_only(it.get("from", "video"), whisper) else "")
        + ("" if it.get("from", "video") in FROM_VIDEO else ' <span class="added">added</span>') + "</li>"
        for it in items)
    return f"<div><h3>{title}</h3><ul>{lis}</ul></div>"


CSS = """
:root{--ink:#1d232a;--mute:#5b6570;--line:#e3e6ea;--bg:#fafaf8;--card:#fff;--accent:#c2410c}
*{box-sizing:border-box}body{margin:0;font:16px/1.55 system-ui,-apple-system,Segoe UI,sans-serif;color:var(--ink);background:var(--bg)}
header{padding:24px 20px 8px;max-width:860px;margin:auto}h1{font-size:1.6rem;margin:.2em 0}
.meta{color:var(--mute);font-size:.9rem}.draft{background:#fff4d6;border:1px solid #f0d58a;padding:8px 12px;border-radius:8px;margin:12px 0;font-size:.9rem}
.player{position:sticky;top:0;z-index:5;background:#000}.player .wrap{max-width:860px;margin:auto;aspect-ratio:16/9;max-height:42vh}
#yt{width:100%;height:100%}
.player.off{background:#1d232a;color:#fff}.player.off .wrap{aspect-ratio:auto;max-height:none;padding:14px 20px;font-size:.92rem}
.player.off a{color:#fdba74}
main{max-width:860px;margin:auto;padding:12px 20px 60px}
.kit{display:flex;gap:32px;flex-wrap:wrap;background:var(--card);border:1px solid var(--line);border-radius:12px;padding:8px 20px;margin-bottom:20px}
.kit h3{font-size:.95rem;margin:.8em 0 .3em}.kit ul{margin:0 0 .8em;padding-left:18px}.itemspec{color:var(--mute)}
.added{font-size:.7rem;background:#e0f2fe;color:#075985;padding:1px 6px;border-radius:99px}
.verify{font-size:.7rem;font-weight:700;background:#fef3c7;color:#92400e;padding:1px 6px;border-radius:99px;text-transform:uppercase;letter-spacing:.03em}
.whisper{background:#fffbeb;border:1px solid #fcd34d;padding:8px 12px;border-radius:8px;margin:12px 0;font-size:.9rem}
.step{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px 20px;margin:14px 0}
.step-head{display:flex;align-items:center;gap:12px}.step h2{font-size:1.15rem;margin:0;flex:1}
.done input{display:none}.done span{display:inline-grid;place-items:center;width:30px;height:30px;border-radius:50%;border:2px solid var(--ink);font-weight:700;cursor:pointer}
.done input:checked+span{background:#15803d;border-color:#15803d;color:#fff}
.step:has(.done input:checked) .text{color:var(--mute)}
.jump{text-decoration:none;white-space:nowrap;border:0;background:var(--accent);color:#fff;font-weight:600;padding:8px 14px;border-radius:99px;cursor:pointer;font-size:.95rem}
.jump:hover{filter:brightness(1.1)}
.jump.small{font-size:.78rem;padding:3px 10px}
.text{margin:.7em 0 .3em}.quote{color:var(--mute);font-style:italic;font-size:.88rem;margin:.2em 0 .6em}
.ann{border-left:4px solid #94a3b8;background:#f6f7f9;border-radius:0 8px 8px 0;padding:8px 12px;margin:10px 0}
.ann p{margin:.3em 0}.ann .why{color:var(--mute);font-size:.9rem}
.ann-head{display:flex;gap:8px;align-items:center;flex-wrap:wrap;font-size:.78rem}
.badge{font-weight:700;text-transform:uppercase;letter-spacing:.04em;padding:2px 8px;border-radius:4px;color:#fff;background:#64748b}
.safety{border-color:#b91c1c}.safety .badge{background:#b91c1c}
.correction{border-color:#7c3aed}.correction .badge{background:#7c3aed}
.spec{border-color:#0369a1}.ann.spec .badge{background:#0369a1}
.check{border-color:#15803d}.check .badge{background:#15803d}
.clarification{border-color:#a16207}.clarification .badge{background:#a16207}
.pro_tip{border-color:#c2410c}.pro_tip .badge{background:#c2410c}
.disputed{border-color:#be185d}.disputed .badge{background:#be185d}
.community{background:#fbfbfb;border-left-style:dashed}
.conf{color:var(--mute)}.conf.high::before{content:"●●● "}.conf.medium::before{content:"●●○ "}.conf.low::before{content:"●○○ "}
.trig{color:var(--mute)}.trig::before{content:"· "}
details{font-size:.85rem;color:var(--mute)}details ul{padding-left:18px;margin:.3em 0}
.tier{font-size:.7rem;font-weight:700;padding:0 5px;border-radius:3px;background:#e2e8f0;color:#334155}.tier.t1{background:#dcfce7;color:#166534}.tier.t2{background:#e0f2fe;color:#075985}
q{font-style:italic}
footer{max-width:860px;margin:auto;padding:0 20px 40px;color:var(--mute);font-size:.85rem}
footer .fb{margin-top:10px;font-size:.95rem}
.setup{color:var(--mute);font-size:.9rem}
.fit-panel{background:#fff;border:2px solid #0f766e;border-radius:12px;padding:6px 20px 14px;margin-bottom:20px}
.fit-panel h3{margin:.6em 0 .2em;color:#0f766e}.fit-sum{margin:.2em 0 .6em}.blocker{color:#b91c1c;font-weight:700}
.fit-panel table{width:100%;border-collapse:collapse;font-size:.9rem}.fit-panel th,.fit-panel td{text-align:left;padding:5px 8px;border-top:1px solid var(--line);vertical-align:top}
.fit-panel tr.diff td{background:#fff7ed}.fit-panel tr.diff td:nth-child(3){font-weight:700;color:#c2410c}
.fit-chip{font-size:.7rem;font-weight:700;padding:2px 8px;border-radius:99px;vertical-align:middle;margin-left:6px;white-space:nowrap}
.fit-chip.same{background:#dcfce7;color:#166534}.fit-chip.modified{background:#ffedd5;color:#9a3412}
.fit-chip.skip{background:#e2e8f0;color:#475569}.fit-chip.extra_step{background:#e0e7ff;color:#3730a3}.fit-chip.unknown{background:#fef9c3;color:#854d0e}
.fit-box{border:2px solid #f97316;background:#fff7ed;border-radius:8px;padding:8px 12px;margin:10px 0}.fit-box p{margin:.3em 0}
.fit-box.unknown{border-color:#eab308;background:#fefce8}
.step.fit-modified{border-color:#fdba74}.step.fit-skip{opacity:.55}
.gate{border-radius:12px;padding:8px 20px 14px;margin-bottom:16px;border:2px solid}
.gate p{margin:.4em 0}.gate-head{display:flex;justify-content:space-between;align-items:center;font-size:1.1rem;margin-top:.4em}
.gscore{font-size:.85rem;font-weight:700;padding:2px 10px;border-radius:99px;background:#fff}
.gate.go{border-color:#16a34a;background:#f0fdf4}.gate.warn{border-color:#eab308;background:#fefce8}
.gate.redirect{border-color:#dc2626;background:#fef2f2}.gate.need_info{border-color:#2563eb;background:#eff6ff}
.gate h4{margin:.8em 0 .4em}.cands{display:grid;gap:10px}
.cand{display:flex;gap:12px;background:#fff;border:1px solid var(--line);border-radius:10px;padding:10px;color:inherit;text-decoration:none}
.cand:hover{border-color:#dc2626}.cand img{width:160px;height:90px;object-fit:cover;border-radius:6px;background:#ddd;flex:none}
.cmeta,.cscore{font-size:.82rem;color:var(--mute)}.cscore{font-weight:600;color:#166534}
.proceed{margin-top:12px;border:1px solid #dc2626;background:#fff;color:#b91c1c;font-weight:600;padding:8px 14px;border-radius:99px;cursor:pointer}
.gate.dismissed .cands,.gate.dismissed h4,.gate.dismissed .proceed{display:none}
.checks{background:#fff;border:2px solid #7c3aed;border-radius:12px;padding:6px 20px 12px;margin-bottom:20px}
.checks h3{margin:.6em 0 .1em;color:#6d28d9}.checks ol{padding-left:20px;margin:.4em 0}.hp{margin:.8em 0}.hp p{margin:.2em 0}
.hp-head{display:flex;gap:10px;align-items:center;flex-wrap:wrap}.hp-foot{font-size:.82rem;color:var(--mute)}
.hp-foot details{display:inline-block;margin-left:8px}
.hs{font-size:.75rem;font-weight:700;padding:2px 8px;border-radius:99px}.hs.ok{background:#dcfce7;color:#166534}
.hs.differs{background:#ffedd5;color:#9a3412}.hs.unknown{background:#dbeafe;color:#1e40af}.hs.vid{background:#f1f5f9;color:#475569}
.more summary{cursor:pointer;color:#6d28d9;font-size:.9rem}
.todo{background:#fff;border:1px solid #bfdbfe;border-radius:8px;padding:6px 12px;margin:8px 0}.todo p{margin:.2em 0}
.series{background:#fff;border:2px solid #0369a1;border-radius:12px;padding:6px 20px 12px;margin-bottom:20px}
.series h3{margin:.6em 0 .1em;color:#0369a1}.series-sum{margin:.2em 0 .4em;color:var(--mute);font-size:.9rem}
.series ol{list-style:none;padding:0;margin:.4em 0}.series li{padding:4px 0;border-top:1px solid var(--line)}
.series li.here{color:var(--mute)}.series li.missing{color:#b91c1c}.series .covers{color:var(--mute);font-size:.88rem}
.series .covers::before{content:"· "}.series .guess{font-size:.7rem;background:#fef9c3;color:#854d0e;padding:1px 6px;border-radius:99px}
.series-warn{color:#b91c1c;font-size:.9rem;margin:.4em 0}.series-note{font-size:.9rem;margin:.4em 0}
.series-end{border-style:dashed}.series-end p{margin:.5em 0}
@media print{.player,.jump{display:none}.step{break-inside:avoid}}
"""

JS = """
// YouTube embeds need an HTTP Referer (error 153 without one). A page opened
// from file:// has no origin, so there the buttons open youtube.com instead.
var player=null, embedOK=false;
var hosted=/^https?:$/.test(location.protocol);
function fallback(msg){
  embedOK=false;
  var p=document.querySelector('.player'); p.classList.add('off');
  p.querySelector('.wrap').innerHTML='';
  var d=document.createElement('div'); d.textContent=msg+' The ▶ buttons open the video on YouTube at the right time.';
  p.querySelector('.wrap').appendChild(d);
}
if(hosted){
  var tag=document.createElement('script'); tag.src='https://www.youtube.com/iframe_api';
  tag.onerror=function(){fallback('The YouTube player could not load.');};
  document.head.appendChild(tag);
} else {
  fallback('Video player is off because this page was opened as a local file.');
}
function onYouTubeIframeAPIReady(){
  player=new YT.Player('yt',{videoId:VIDEO_ID,host:'https://www.youtube.com',
    playerVars:{rel:0,playsinline:1,origin:location.origin},
    events:{onReady:function(){embedOK=true;},
            onError:function(e){if(!embedOK||e.data>=100){fallback('This video cannot play here (YouTube error '+e.data+').');}}}});
}
document.querySelectorAll('.jump').forEach(function(b){b.addEventListener('click',function(ev){
  if(embedOK&&player&&player.seekTo){ev.preventDefault();player.seekTo(+b.dataset.t,true);player.playVideo();
    document.querySelector('.player').scrollIntoView({block:'nearest'});}
});});
var pb=document.querySelector('.proceed');
if(pb){var PK='diyguide-proceed-'+VIDEO_ID;var g=document.getElementById('gate');
  try{if(localStorage.getItem(PK))g.classList.add('dismissed');}catch(e){}
  pb.addEventListener('click',function(){g.classList.add('dismissed');try{localStorage.setItem(PK,'1');}catch(e){}});}
var KEY='diyguide-'+VIDEO_ID;var saved={};try{saved=JSON.parse(localStorage.getItem(KEY)||'{}');}catch(e){}
document.querySelectorAll('.done input').forEach(function(c){c.checked=!!saved[c.dataset.step];
  c.addEventListener('change',function(){saved[c.dataset.step]=c.checked;try{localStorage.setItem(KEY,JSON.stringify(saved));}catch(e){}});});
"""


WHISPER = False  # set per render; params said in a Whisper transcript get a verify tag


def pval(p):
    v = escape(str(p["value"]))
    if p.get("from") == "inferred":
        return v + "?"
    return v + VERIFY_TAG if heard_only(p.get("from"), WHISPER) else v


def render_setup(guide):
    subj = guide.get("subject", {}).get("params", {})
    tgt = guide.get("target")
    if not subj:
        return ""
    if not tgt:
        items = " · ".join(f'{escape(p.get("label", k))}: <b>{pval(p)}</b>' for k, p in subj.items())
        return f'<p class="setup">Video setup: {items}</p>'
    tparams = tgt.get("params", {})
    diffs = {d["param"]: d for d in tgt.get("differences", [])}
    rows = ""
    for k in list(subj) + [k for k in tparams if k not in subj]:
        sp, tp = subj.get(k), tparams.get(k)
        label = escape((sp or tp).get("label", k))
        d = diffs.get(k)
        cls = ' class="diff"' if d else ""
        note = escape(d["summary"]) if d and d.get("summary") else ""
        rows += f"<tr{cls}><td>{label}</td><td>{pval(sp) if sp else '—'}</td><td>{pval(tp) if tp else '—'}</td><td>{note}</td></tr>"
    counts = {}
    for s in guide["steps"]:
        st = s.get("fit", {}).get("status", "unknown")
        counts[st] = counts.get(st, 0) + 1
    order = ["same", "modified", "skip", "extra_step", "unknown"]
    summary = ", ".join(f'{counts[k]} {FIT_LABEL[k].lower()}' for k in order if k in counts)
    warn = ""
    return f'''
  <div class="fit-panel">
    <h3>Fitted to: {escape(tgt.get("label", "your project"))}</h3>{warn}
    <p class="fit-sum">{len(guide["steps"])} steps: {summary}.</p>
    <table><tr><th></th><th>Video</th><th>Yours</th><th>What changes</th></tr>{rows}</table>
  </div>'''


GATE_TITLE = {"go": "Good match", "warn": "Partial match", "redirect": "Wrong video for your setup",
              "need_info": "We need your full setup first"}


def render_gate(guide):
    gate = guide.get("gate")
    if not gate:
        return ""
    out = gate["outcome"]
    title = GATE_TITLE[out]
    if out == "need_info" and not guide["intake"].get("missing"):
        title = "Check this before you buy anything"
    pct = f'{round(gate["score"] * 100)}% fit'
    body = f'<p>{escape(gate.get("message", ""))}</p>'
    if out == "need_info":
        missing = guide["intake"].get("missing", [])
        if missing:
            body += (f'<p>Missing: <b>{", ".join(escape(m) for m in missing)}</b>. Please describe your whole setup, '
                     'including what matches the video, so we can judge the fit and, if needed, find a better video.</p>')
        for h in unresolved_hidden(guide):
            body += (f'<div class="todo"><b>Check: {escape(h["label"])}</b><p>{escape(h["how_to_check"])}</p>'
                     f'<p class="why">Why: {escape(h["if_wrong"])}</p></div>')
        kind = guide.get("subject", {}).get("kind", "project").replace("_", " ")
        body += f'<p class="why">Add your answers and we\'ll finish fitting this guide to your {escape(kind)}.</p>'
    cands = ""
    if out == "redirect" and gate.get("candidates"):
        cards = ""
        for c in gate["candidates"]:
            vid = escape(c["youtube_id"])
            meta = " · ".join(x for x in [escape(c.get("channel", "")), mmss(c["duration_s"]) if c.get("duration_s") else "",
                                          f'{c["views"]:,} views' if c.get("views") else ""] if x)
            cards += f'''
        <a class="cand" href="https://www.youtube.com/watch?v={vid}" target="_blank" rel="noopener">
          <img src="https://i.ytimg.com/vi/{vid}/mqdefault.jpg" alt="" loading="lazy">
          <div><b>{escape(c["title"])}</b><div class="cmeta">{meta}</div>
          <div class="cscore">About {round(c["est_score"] * 100)}% fit (estimate from {escape(" and ".join(c.get("screened_from", ["title"])))})</div>
          <div>{escape(c["reason"])}</div></div>
        </a>'''
        cands = (f'<h4>Videos that may fit better</h4><div class="cands">{cards}</div>'
                 '<button class="proceed" type="button">Continue with this video anyway</button>')
    return f'''
  <div class="gate {out}" id="gate">
    <div class="gate-head"><b>{title}</b><span class="gscore">{pct}</span></div>
    {body}{cands}
  </div>'''


def render_checks(guide):
    hps = guide.get("hidden_params", [])
    if not hps:
        return ""
    tp = guide.get("target", {}).get("params", {})
    titles = {s["id"]: (i + 1, s["title"]) for i, s in enumerate(guide["steps"])}

    def item(h):
        ties = [f'<a href="#{escape(sid)}">step {titles[sid][0]}</a>' for sid in h["ties_to"].get("steps", []) if sid in titles]
        ties += [escape(x) for x in h["ties_to"].get("parts", [])]
        status = ""
        if tp:
            ans = tp.get(h["param"], {}).get("value")
            if ans is None or str(ans).strip().lower() in DONT_KNOW:
                status = '<span class="hs unknown">Not checked yet</span>'
            elif h.get("video_value") and str(ans) != h["video_value"]:
                status = f'<span class="hs differs">Yours: {escape(str(ans))} (video: {escape(h["video_value"])})</span>'
            else:
                status = f'<span class="hs ok">Yours: {escape(str(ans))}</span>'
        elif h.get("video_value"):
            status = f'<span class="hs vid">Video: {escape(h["video_value"])}</span>'
        sources = "".join(render_source(x) for x in h.get("sources", []))
        return f'''
      <li class="hp">
        <div class="hp-head"><b>{escape(h["label"])}</b>{status}</div>
        <p><b>How to check:</b> {escape(h["how_to_check"])}</p>
        <p class="why"><b>If you skip it:</b> {escape(h["if_wrong"])}</p>
        <div class="hp-foot">Affects {", ".join(ties)} <details><summary>Sources</summary><ul>{sources}</ul></details></div>
      </li>'''
    top, rest = hps[:3], hps[3:]
    more = f'<details class="more"><summary>{len(rest)} more check{"s" if len(rest) > 1 else ""}</summary><ol>{"".join(item(h) for h in rest)}</ol></details>' if rest else ""
    return f'''
  <div class="checks">
    <h3>Check before you start</h3>
    <p class="why">Details that often differ from the video and that most people don't think to check.</p>
    <ol>{"".join(item(h) for h in top)}</ol>{more}
  </div>'''


def render_set_aside(guide):
    """Lines left out as jokes or clips, so a reader can catch a wrong call."""
    lines = [d for d in guide["research"].get("dropped", []) if d.get("reason") == "joke_or_clip"]
    if not lines:
        return ""
    vid = guide["video"]["youtube_id"]
    lis = "".join(f'<li>{escape(d["claim"])}'
                  + (f' {jump_link(vid, d["at_s"])}' if d.get("at_s") is not None else "") + "</li>" for d in lines)
    return (f'<details class="aside"><summary>Left out as jokes or movie clips ({len(lines)})</summary>'
            f'<ul>{lis}</ul></details>')


TRANSCRIPT_LABEL = {"youtube_manual": "the creator's captions", "youtube_auto": "YouTube's auto-captions",
                    "whisper": "auto-transcribed from audio", "other": "another source (see notes)"}


def render(guide):
    global WHISPER
    warnings = check(guide)
    v, p, r = guide["video"], guide["project"], guide["research"]
    WHISPER = v.get("transcript_source") == "whisper"
    steps = "".join(render_step(i + 1, s, v["youtube_id"]) for i, s in enumerate(guide["steps"]))
    draft = ""
    if guide["review"]["status"] != "published":
        draft = f'<div class="draft"><b>{escape(guide["review"]["status"].upper())}</b> · {escape(guide["review"].get("notes", ""))}</div>'
    meta = [escape(v["channel"]), mmss(v["duration_s"])]
    if p.get("difficulty"):
        meta.append(escape(p["difficulty"].replace("_", " ")))
    if p.get("time_estimate_min"):
        meta.append(f'about {p["time_estimate_min"]} min')
    n_ann = sum(len(s["annotations"]) for s in guide["steps"])
    src = v.get("transcript_source")
    transcript_note = f" Transcript: {TRANSCRIPT_LABEL[src]}." if src in TRANSCRIPT_LABEL else ""
    whisper_box = ""
    if WHISPER:
        whisper_box = ('<div class="whisper"><b>Auto-transcribed from audio.</b> This video has no captions, so its '
                       'words were transcribed by Whisper speech recognition. Speech recognition can mishear numbers and '
                       'part names: specs marked <span class="verify">verify</span> were heard only in the audio, so '
                       'check them on the part, the packaging or the manual before you rely on them.</div>')
    fb_base = guide["review"].get("feedback_url", FEEDBACK_URL)
    fb_query = urlencode({"title": f'Guide feedback: {p["title"]} ({v["youtube_id"]})',
                          "body": f'Video: https://www.youtube.com/watch?v={v["youtube_id"]}\n'
                                  "Which step (number or title):\n"
                                  "What's wrong or missing:\n"
                                  "Your setup (brand, model, size...):\n"})
    feedback = f'<p class="fb">Something wrong or missing? <a href="{escape(fb_base + "?" + fb_query)}" target="_blank" rel="noopener">Tell us which step</a>.</p>'
    html = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="referrer" content="strict-origin-when-cross-origin"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{escape(p["title"])}</title><style>{CSS}</style></head>
<body>
<header>
  <h1>{escape(p["title"])}</h1>
  <div class="meta">From the video “{escape(v["title"])}” · {" · ".join(meta)}</div>
  {draft}{whisper_box}
</header>
<div class="player"><div class="wrap"><div id="yt"></div></div></div>
<main>
  <p>{escape(p["summary"])}</p>
  {render_series(guide, "top")}
  {render_gate(guide)}
  {render_checks(guide)}
  {render_setup(guide)}
  <div class="kit">{render_items("Tools", p.get("tools"), WHISPER)}{render_items("Parts", p.get("parts"), WHISPER)}</div>
  {steps}
  {render_series(guide, "end")}
  {render_set_aside(guide)}
</main>
<footer>
  Steps follow the video. Notes underneath are additions, each with its trigger and sources.
  Tier 1 = manufacturer or code docs, Tier 2 = trade or utility sources, Tier 3 = general web or comment consensus.
  {n_ann} notes from {r["searches_used"]} of {r["search_budget"]} allowed searches and {r.get("comments_scanned", 0)} comments.
  Captured {escape(v["captured_at"])}.{transcript_note}
  {feedback}
</footer>
<script>var VIDEO_ID={json.dumps(v["youtube_id"])};{JS}</script>
</body></html>"""
    return html, warnings


def main():
    if len(sys.argv) not in (3, 4):
        sys.exit("usage: render.py guide.json out.html [overlay.json]")
    with open(sys.argv[1], encoding="utf-8") as f:
        guide = json.load(f)
    pre = []
    if len(sys.argv) == 4:
        with open(sys.argv[3], encoding="utf-8") as f:
            pre = merge_overlay(guide, json.load(f))
    html, warnings = render(guide)
    warnings = pre + warnings
    with open(sys.argv[2], "w", encoding="utf-8") as f:
        f.write(html)
    for w in warnings:
        print("warning:", w, file=sys.stderr)
    print(f"wrote {sys.argv[2]}")


if __name__ == "__main__":
    main()
