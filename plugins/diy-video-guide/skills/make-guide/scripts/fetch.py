#!/usr/bin/env python3
"""Collect what the guide needs from one YouTube video into a single folder.

Two ways in, both standard library only:

  python3 fetch.py ytdlp <url-or-id> <out_dir> [--comments N]
      Runs yt-dlp (must be installed separately) to pull metadata,
      chapters, the transcript and the top comments.

  python3 fetch.py paste <url-or-id> <transcript.txt> <out_dir>
      Turns a transcript the reader copied from YouTube's "Show transcript"
      panel (or any "m:ss text" list) into the same format. Metadata and
      comments are left empty for Claude to fill from what the reader pastes.

  python3 fetch.py comments <raw_comments.json> <out_dir>
      Filters comments collected some other way (for example scraped with
      browser tools) the same way the ytdlp route does. The input is a JSON
      list of {"text": ..., "likes": N, "creator_replied": true/false}.

  python3 fetch.py series <out_dir> [candidates.json]
      Looks for signs that the video is one part of a series ("part 1 of 3",
      "Pt. 2", a shared title prefix, other videos linked in the description)
      and matches candidate videos to part numbers. The ytdlp route runs this
      itself and also searches the creator's channel. With browser tools,
      collect candidates yourself (end screen, cards, playlist, channel search)
      as a JSON list of {"youtube_id", "title", "description", "channel", "via"}
      and pass that file. Writes series.json into out_dir.

Comments are filtered locally so Claude reads only the useful ones: each is
scored by likes, keywords (wrong part, broke, torque...) and creator replies,
near-duplicates are folded together with a count, and the top few are kept.
The limits live in ../settings.json. All comments stay in comments_all.json.

Writes into out_dir:
  video.json         id, title, channel, duration, description, chapters,
                     transcript segments, filtered comments
  transcript.txt     "[m:ss] text" lines, merged into ~15 s chunks for reading
  comments_all.json  every comment fetched, by likes (only open if needed)
  series.json        only when the video looks like part of a series
"""
import glob
import json
import math
import os
import re
import shutil
import subprocess
import sys
from urllib.parse import quote

ID_RE = re.compile(r"(?:v=|youtu\.be/|shorts/|embed/|live/)([A-Za-z0-9_-]{11})")


def video_id(s):
    if re.fullmatch(r"[A-Za-z0-9_-]{11}", s):
        return s
    m = ID_RE.search(s)
    if not m:
        sys.exit(f"can't find a YouTube video id in {s!r}")
    return m.group(1)


SETTINGS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "settings.json")
COMMENT_DEFAULTS = {"fetch_max": 400, "keep_top": 40, "max_chars": 400, "duplicate_overlap": 0.6,
                    "likes_weight": 1.0, "keyword_weight": 1.5, "creator_reply_bonus": 2.0, "keywords": []}


def comment_settings():
    try:
        with open(SETTINGS_PATH, encoding="utf-8") as f:
            cfg = json.load(f).get("comments", {})
    except FileNotFoundError:
        cfg = {}
    return {**COMMENT_DEFAULTS, **cfg}


WORD = re.compile(r"[a-z0-9']{4,}")


def filter_comments(comments, cfg):
    """Score, fold near-duplicates, keep the top cfg['keep_top'].

    Each comment: {"text", "likes", "creator_replied"}. Returns the kept list,
    best first, each with "score", "matched" keywords and "similar" (how many
    other comments said much the same) plus "similar_likes".
    """
    kws = [k.lower() for k in cfg["keywords"]]
    scored = []
    for c in comments:
        text = (c.get("text") or "").strip()
        if not text:
            continue
        low = text.lower()
        matched = [k for k in kws if k in low]
        likes = int(c.get("likes") or 0)
        score = (cfg["likes_weight"] * math.log10(likes + 1)
                 + cfg["keyword_weight"] * min(len(matched), 3)
                 + (cfg["creator_reply_bonus"] if c.get("creator_replied") else 0))
        scored.append({"text": text, "likes": likes, "creator_replied": bool(c.get("creator_replied")),
                       "matched": matched, "score": round(score, 2), "_words": set(WORD.findall(low))})
    scored.sort(key=lambda c: -c["score"])
    kept = []
    for c in scored:
        dup = None
        for k in kept:
            a, b = c["_words"], k["_words"]
            if a and b and len(a & b) / len(a | b) >= cfg["duplicate_overlap"]:
                dup = k
                break
        if dup:
            dup["similar"] = dup.get("similar", 0) + 1
            dup["similar_likes"] = dup.get("similar_likes", 0) + c["likes"]
            continue
        kept.append(c)
    out = []
    for c in kept[:cfg["keep_top"]]:
        c.pop("_words")
        if len(c["text"]) > cfg["max_chars"]:
            c["text"] = c["text"][:cfg["max_chars"]].rstrip() + "..."
        out.append(c)
    return out


def apply_comment_filter(bundle, all_comments, out_dir):
    """Store every comment on disk, and only the filtered ones in the bundle."""
    cfg = comment_settings()
    all_sorted = sorted(all_comments, key=lambda c: -int(c.get("likes") or 0))
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "comments_all.json"), "w", encoding="utf-8") as f:
        json.dump(all_sorted, f, indent=1, ensure_ascii=False)
    bundle["comments_scanned"] = len(all_sorted)
    bundle["comments"] = filter_comments(all_sorted, cfg)
    return bundle


def mmss(t):
    t = int(t)
    return f"{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}" if t >= 3600 else f"{t // 60}:{t % 60:02d}"


def chunk(segments, span=15):
    """Merge caption fragments into readable chunks of about `span` seconds."""
    out, cur, start = [], [], None
    for seg in segments:
        if cur and seg["t"] - start >= span:
            out.append((start, " ".join(cur)))
            cur, start = [], None
        if start is None:
            start = seg["t"]
        cur.append(seg["text"] + (" (?)" if seg.get("low_conf") else ""))
        if seg["text"].rstrip().endswith((".", "?", "!")) and seg["t"] - start >= span / 2:
            out.append((start, " ".join(cur)))
            cur, start = [], None
    if cur:
        out.append((start, " ".join(cur)))
    return out


def write(out_dir, bundle):
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "video.json"), "w", encoding="utf-8") as f:
        json.dump(bundle, f, indent=1, ensure_ascii=False)
    with open(os.path.join(out_dir, "transcript.txt"), "w", encoding="utf-8") as f:
        for t, text in chunk(bundle["transcript"]):
            f.write(f"[{mmss(t)}] {text}\n")
    n = len(bundle["transcript"])
    print(f"wrote {out_dir}/video.json and transcript.txt: {n} transcript segments, "
          f"{len(bundle['chapters'])} chapters, {len(bundle['comments'])} of "
          f"{bundle.get('comments_scanned', len(bundle['comments']))} comments kept")
    if not n:
        print("warning: no transcript found. Follow 'When the video has no captions' in fetching.md "
              "(creator's site, then the Whisper fallback: transcribe.py check).", file=sys.stderr)


# ---------- series detection ----------

NUM_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
             "eight": 8, "nine": 9, "ten": 10, "first": 1, "second": 2, "third": 3, "final": None}
NUM = r"(\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten)"
# Markers that are safe anywhere (title or description).
PART_OF = re.compile(rf"\b(?:part|pt\.?|episode|ep\.?|video)\s*#?{NUM}\s*(?:of|/)\s*{NUM}\b", re.I)
PART = re.compile(rf"\b(?:part|pt\.?|episode|ep\.?)\s*#?{NUM}\b", re.I)
# Bare "1/3" or "(1 of 3)" only counts in a title (descriptions are full of 1/4" sizes).
BARE_OF = re.compile(r"[(\[]\s*(\d{1,2})\s*(?:of|/)\s*(\d{1,2})\s*[)\]]|\b(\d{1,2})\s*/\s*(\d{1,2})\s*$", re.I)
SERIES_WORDS = re.compile(r"\b(series|playlist|next video|previous video|last video|follow[- ]up|"
                          r"continued|to be continued|in part|stay tuned)\b", re.I)
VID_LINK = re.compile(r"(?:youtube\.com/(?:watch\?(?:[^\s]*&)?v=|shorts/|live/)|youtu\.be/)([A-Za-z0-9_-]{11})")
LIST_LINK = re.compile(r"[?&]list=([A-Za-z0-9_-]{13,})")
SPLIT = re.compile(r"\s+[|\-–—:]\s+")


def num(x):
    if x is None:
        return None
    x = x.lower()
    return int(x) if x.isdigit() else NUM_WORDS.get(x)


def part_marker(title, description=""):
    """Return (part, of, where) from the strongest marker found, else (None, None, None)."""
    for text, where in ((title or "", "title"), ((description or "")[:600], "description")):
        m = PART_OF.search(text)
        if m:
            return num(m.group(1)), num(m.group(2)), where
    m = BARE_OF.search(title or "")
    if m:
        a, b = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
        if 0 < int(a) <= int(b) <= 20:
            return int(a), int(b), "title"
    for text, where in ((title or "", "title"), ((description or "")[:600], "description")):
        m = PART.search(text)
        if m:
            return num(m.group(1)), None, where
    return None, None, None


def norm(t):
    return re.sub(r"[^a-z0-9 ]+", " ", (t or "").lower()).split()


def series_name(title):
    """Guess the series name: the title with any part marker removed, cut at
    the first ' | ' / ' - ' / ': ' when the left side is at least two words."""
    t = PART_OF.sub("", title or "")
    t = PART.sub("", t)
    t = BARE_OF.sub("", t)
    t = re.sub(r"[\s(\[\]),#|:-]+$", "", t).strip(" -|:")
    pieces = SPLIT.split(t)
    if len(pieces) > 1 and len(norm(pieces[0])) >= 2:
        return pieces[0].strip()
    return t.strip()


def same_series(name, title):
    """True when the candidate title starts with (or contains) the series name."""
    a, b = norm(name), norm(title)
    if len(a) < 2:
        return False
    return b[:len(a)] == a or " ".join(a) in " ".join(b)


def series_hints(bundle):
    title, desc = bundle.get("title", ""), bundle.get("description", "")
    part, of, where = part_marker(title, desc)
    linked = [v for v in dict.fromkeys(VID_LINK.findall(desc)) if v != bundle.get("youtube_id")]
    lists = list(dict.fromkeys(LIST_LINK.findall(desc)))
    words = sorted({m.group(0).lower() for m in SERIES_WORDS.finditer(desc[:1500])})
    name = series_name(title)
    return {
        "looks_like_series": bool(part or words or lists),
        "part": part, "of": of, "marker_in": where,
        "name_guess": name,
        "series_words_in_description": words,
        "linked_videos": linked,
        "linked_playlists": lists,
        "search_query": name,
    }


def resolve_series(bundle, hints, candidates):
    """Match candidates to part numbers. Returns the series.json body."""
    me = {"youtube_id": bundle.get("youtube_id"), "title": bundle.get("title", ""),
          "part": hints["part"], "status": "this_video", "found_via": [hints["marker_in"] or "title"]}
    name, total = hints["name_guess"], hints["of"]
    found = {}
    for c in candidates:
        vid = c.get("youtube_id")
        if not vid or vid == me["youtube_id"]:
            continue
        p, o, where = part_marker(c.get("title", ""), c.get("description", ""))
        named = same_series(name, c.get("title", ""))
        linked = vid in hints["linked_videos"]
        if not (named or linked or (p and o and o == total)):
            continue
        conf = "high" if (p and (named or linked)) else "medium" if (named or linked) else "low"
        entry = found.setdefault(vid, {"youtube_id": vid, "title": c.get("title", ""), "part": p,
                                       "status": "found", "found_via": [], "confidence": conf,
                                       "duration_s": c.get("duration_s")})
        if c.get("via") and c["via"] not in entry["found_via"]:
            entry["found_via"].append(c["via"])
        if p and not entry["part"]:
            entry["part"] = p
        if o and not total:
            total = o
        if ["low", "medium", "high"].index(conf) > ["low", "medium", "high"].index(entry["confidence"]):
            entry["confidence"] = conf
    parts = [me] + sorted(found.values(), key=lambda e: (e["part"] is None, e["part"] or 0))
    if total:
        have = {e["part"] for e in parts if e["part"]}
        for n in range(1, total + 1):
            if n not in have:
                parts.append({"part": n, "title": "", "status": "not_found", "found_via": []})
        parts.sort(key=lambda e: (e["part"] is None, e["part"] or 0))
    missing = [e["part"] for e in parts if e["status"] == "not_found"]
    loose = [e for e in parts if e["status"] == "found" and not e["part"]]
    if len(missing) == 1 and len(loose) == 1:
        # One gap and one unnumbered match from the same series: very likely that part.
        loose[0].update(part=missing[0], part_inferred=True, confidence="medium")
        parts = [e for e in parts if e["status"] != "not_found"]
        parts.sort(key=lambda e: (e["part"] is None, e["part"] or 0))
        missing = []
    return {
        "name": name, "part": hints["part"], "of": total,
        "hints": hints, "parts": parts, "missing_parts": missing,
        "candidates_checked": len(candidates),
    }


def write_series(out_dir, bundle, candidates):
    hints = series_hints(bundle)
    found = resolve_series(bundle, hints, candidates)
    if not hints["looks_like_series"] and len(found["parts"]) < 2:
        print("series: no sign this video is part of a series")
        return None
    with open(os.path.join(out_dir, "series.json"), "w", encoding="utf-8") as f:
        json.dump(found, f, indent=1, ensure_ascii=False)
    got = [str(e["part"] or "?") for e in found["parts"] if e["status"] == "found"]
    print(f"series: {found['name']!r} part {found['part']} of {found['of'] or '?'}; "
          f"found part(s) {', '.join(got) or 'none'}; missing {found['missing_parts'] or 'none'} "
          f"-> {out_dir}/series.json")
    return found


def series_settings():
    try:
        with open(SETTINGS_PATH, encoding="utf-8") as f:
            cfg = json.load(f).get("series", {})
    except FileNotFoundError:
        cfg = {}
    return {"search_results": 20, "max_detail_checks": 6, **cfg}


def ytdlp_candidates(exe, info, hints):
    """Search the creator's channel for the series name and read the
    descriptions of the closest matches (where 'part 2 of 3' usually is)."""
    cfg = series_settings()
    cands = []
    chan = info.get("channel_url") or (f"https://www.youtube.com/channel/{info['channel_id']}"
                                       if info.get("channel_id") else None)
    if chan and hints["search_query"]:
        url = f"{chan}/search?query={quote(hints['search_query'])}"
        r = subprocess.run([exe, "--flat-playlist", "-J", "--playlist-end", str(cfg["search_results"]), url],
                           capture_output=True, text=True)
        try:
            for e in json.loads(r.stdout).get("entries") or []:
                if e.get("id") and len(e["id"]) == 11:
                    cands.append({"youtube_id": e["id"], "title": e.get("title", ""),
                                  "description": e.get("description") or "",
                                  "duration_s": int(e["duration"]) if e.get("duration") else None,
                                  "via": "channel_search"})
        except (json.JSONDecodeError, AttributeError):
            print("series: channel search failed, skipping it", file=sys.stderr)
    for lst in hints["linked_playlists"][:2]:
        r = subprocess.run([exe, "--flat-playlist", "-J", f"https://www.youtube.com/playlist?list={lst}"],
                           capture_output=True, text=True)
        try:
            for e in json.loads(r.stdout).get("entries") or []:
                cands.append({"youtube_id": e.get("id"), "title": e.get("title", ""), "via": "playlist"})
        except (json.JSONDecodeError, AttributeError):
            pass
    # Read full metadata for the likeliest few: linked videos first, then name matches without a part number.
    todo = list(hints["linked_videos"])
    todo += [c["youtube_id"] for c in cands
             if same_series(hints["name_guess"], c["title"]) and not part_marker(c["title"], c["description"])[0]]
    for vid in list(dict.fromkeys(todo))[:cfg["max_detail_checks"]]:
        r = subprocess.run([exe, "--skip-download", "-J", f"https://www.youtube.com/watch?v={vid}"],
                           capture_output=True, text=True)
        try:
            d = json.loads(r.stdout)
        except json.JSONDecodeError:
            continue
        cands.append({"youtube_id": vid, "title": d.get("title", ""), "description": d.get("description", ""),
                      "duration_s": d.get("duration"),
                      "via": "linked_in_description" if vid in hints["linked_videos"] else "channel_search"})
    return cands


def cmd_series(args):
    if len(args) not in (1, 2):
        sys.exit(__doc__)
    out_dir = args[0]
    with open(os.path.join(out_dir, "video.json"), encoding="utf-8") as f:
        bundle = json.load(f)
    cands = []
    if len(args) == 2:
        with open(args[1], encoding="utf-8") as f:
            cands = json.load(f)
    write_series(out_dir, bundle, cands)


# ---------- yt-dlp ----------

def parse_json3(path):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    segs = []
    for ev in data.get("events", []):
        text = "".join(s.get("utf8", "") for s in ev.get("segs", []) or []).replace("\n", " ").strip()
        if text:
            segs.append({"t": round(ev.get("tStartMs", 0) / 1000), "text": text})
    return segs


def pick_subs(out_dir, vid, info):
    """Prefer the creator's own English captions over auto-generated ones."""
    files = glob.glob(os.path.join(out_dir, f"{vid}.*.json3"))
    manual = set(info.get("subtitles") or {})

    def rank(path):
        lang = path.rsplit(".", 2)[-2]
        return (lang not in manual, not lang.startswith("en"), "orig" not in lang, len(lang))

    files.sort(key=rank)
    if not files:
        return [], None
    lang = files[0].rsplit(".", 2)[-2]
    return parse_json3(files[0]), ("youtube_manual" if lang in manual else "youtube_auto")


def from_info(info, transcript, source):
    raw = info.get("comments") or []
    creator_replied = {c.get("parent") for c in raw
                       if c.get("author_is_uploader") and c.get("parent", "root") != "root"}
    comments = [
        {"text": c.get("text", ""), "likes": c.get("like_count") or 0,
         "creator_replied": c.get("id") in creator_replied}
        for c in raw if c.get("parent", "root") == "root"
    ]
    return comments, {
        "youtube_id": info["id"],
        "title": info.get("title", ""),
        "channel": info.get("channel") or info.get("uploader", ""),
        "duration_s": int(info.get("duration") or 0),
        "views": info.get("view_count"),
        "channel_url": info.get("channel_url"),
        "upload_date": info.get("upload_date"),
        "description": info.get("description", ""),
        "chapters": [{"start_s": int(c["start_time"]), "title": c.get("title", "")}
                     for c in info.get("chapters") or []],
        "transcript_source": source,
        "transcript": transcript,
        "comments_total": info.get("comment_count"),
        "comments": [],
    }


def cmd_ytdlp(args):
    if len(args) < 2:
        sys.exit(__doc__)
    vid, out_dir = video_id(args[0]), args[1]
    max_comments = (int(args[args.index("--comments") + 1]) if "--comments" in args
                    else comment_settings()["fetch_max"])
    exe = shutil.which("yt-dlp")
    if not exe:
        sys.exit("yt-dlp is not installed. Install it (pip install yt-dlp, brew install yt-dlp, "
                 "or winget install yt-dlp) or use the paste fallback.")
    os.makedirs(out_dir, exist_ok=True)
    cmd = [exe, "--skip-download", "--write-info-json", "--write-subs", "--write-auto-subs",
           "--sub-langs", "en.*,en", "--sub-format", "json3", "--write-comments",
           "--extractor-args", f"youtube:max_comments={max_comments * 2},{max_comments},all,3;comment_sort=top",
           "-o", os.path.join(out_dir, "%(id)s.%(ext)s"), f"https://www.youtube.com/watch?v={vid}"]
    r = subprocess.run(cmd)
    info_path = os.path.join(out_dir, f"{vid}.info.json")
    if not os.path.exists(info_path):
        sys.exit(f"yt-dlp failed (exit {r.returncode}). Try updating it (yt-dlp -U) or use the paste fallback.")
    with open(info_path, encoding="utf-8") as f:
        info = json.load(f)
    transcript, source = pick_subs(out_dir, vid, info)
    comments, bundle = from_info(info, transcript, source)
    write(out_dir, apply_comment_filter(bundle, comments, out_dir))
    hints = series_hints(bundle)
    if hints["looks_like_series"] or hints["linked_videos"]:
        write_series(out_dir, bundle, ytdlp_candidates(exe, info, hints))
    else:
        print("series: no sign this video is part of a series")


# ---------- pasted transcript ----------

TS = re.compile(r"^\s*(?:(\d+):)?(\d{1,2}):(\d{2})\s*(.*)$")


def parse_pasted(text):
    """Accept 'm:ss' on its own line followed by text, or 'm:ss text' on one line."""
    segs, pending = [], None
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        m = TS.match(line)
        if m:
            h, mi, se, rest = m.groups()
            pending = int(h or 0) * 3600 + int(mi) * 60 + int(se)
            if rest:
                segs.append({"t": pending, "text": rest})
        elif pending is not None:
            if segs and segs[-1]["t"] == pending:
                segs[-1]["text"] += " " + line
            else:
                segs.append({"t": pending, "text": line})
    return segs


def cmd_paste(args):
    if len(args) != 3:
        sys.exit(__doc__)
    vid, path, out_dir = video_id(args[0]), args[1], args[2]
    with open(path, encoding="utf-8") as f:
        segs = parse_pasted(f.read())
    if not segs:
        sys.exit("no 'm:ss' timestamps found. Ask the reader to copy the transcript with timestamps on.")
    write(out_dir, {
        "youtube_id": vid, "title": "", "channel": "", "duration_s": 0, "views": None,
        "upload_date": None, "description": "", "chapters": [],
        "transcript_source": "other", "transcript": segs, "comments_total": None, "comments": [],
    })


# ---------- comments collected another way ----------

def cmd_comments(args):
    if len(args) != 2:
        sys.exit(__doc__)
    path, out_dir = args
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    bundle = {}
    vpath = os.path.join(out_dir, "video.json")
    if os.path.exists(vpath):
        with open(vpath, encoding="utf-8") as f:
            bundle = json.load(f)
    apply_comment_filter(bundle, raw, out_dir)
    target = vpath if os.path.exists(vpath) else os.path.join(out_dir, "comments.json")
    with open(target, "w", encoding="utf-8") as f:
        json.dump(bundle if target == vpath else bundle["comments"], f, indent=1, ensure_ascii=False)
    print(f"kept {len(bundle['comments'])} of {bundle['comments_scanned']} comments in {target}")


COMMANDS = {"ytdlp": cmd_ytdlp, "paste": cmd_paste, "comments": cmd_comments, "series": cmd_series}

if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        sys.exit(__doc__)
    COMMANDS[sys.argv[1]](sys.argv[2:])
