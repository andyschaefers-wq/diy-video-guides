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

Writes into out_dir:
  video.json       id, title, channel, duration, description, chapters,
                   transcript segments, comments (sorted by likes)
  transcript.txt   "[m:ss] text" lines, merged into ~15 s chunks for reading
"""
import glob
import json
import os
import re
import shutil
import subprocess
import sys

ID_RE = re.compile(r"(?:v=|youtu\.be/|shorts/|embed/|live/)([A-Za-z0-9_-]{11})")


def video_id(s):
    if re.fullmatch(r"[A-Za-z0-9_-]{11}", s):
        return s
    m = ID_RE.search(s)
    if not m:
        sys.exit(f"can't find a YouTube video id in {s!r}")
    return m.group(1)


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
        cur.append(seg["text"])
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
          f"{len(bundle['chapters'])} chapters, {len(bundle['comments'])} comments")
    if not n:
        print("warning: no transcript found. Ask the reader to paste it (see fetching.md).", file=sys.stderr)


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


def from_info(info, transcript, source, max_comments):
    comments = [
        {"text": c.get("text", ""), "likes": c.get("like_count") or 0,
         "is_creator": bool(c.get("author_is_uploader")),
         "is_reply": c.get("parent", "root") != "root"}
        for c in info.get("comments") or []
    ]
    comments.sort(key=lambda c: -c["likes"])
    return {
        "youtube_id": info["id"],
        "title": info.get("title", ""),
        "channel": info.get("channel") or info.get("uploader", ""),
        "duration_s": int(info.get("duration") or 0),
        "views": info.get("view_count"),
        "upload_date": info.get("upload_date"),
        "description": info.get("description", ""),
        "chapters": [{"start_s": int(c["start_time"]), "title": c.get("title", "")}
                     for c in info.get("chapters") or []],
        "transcript_source": source,
        "transcript": transcript,
        "comments_total": info.get("comment_count"),
        "comments": comments[:max_comments],
    }


def cmd_ytdlp(args):
    if len(args) < 2:
        sys.exit(__doc__)
    vid, out_dir = video_id(args[0]), args[1]
    max_comments = int(args[args.index("--comments") + 1]) if "--comments" in args else 150
    exe = shutil.which("yt-dlp")
    if not exe:
        sys.exit("yt-dlp is not installed. Install it (pip install yt-dlp, brew install yt-dlp, "
                 "or winget install yt-dlp) or use the paste fallback.")
    os.makedirs(out_dir, exist_ok=True)
    cmd = [exe, "--skip-download", "--write-info-json", "--write-subs", "--write-auto-subs",
           "--sub-langs", "en.*,en", "--sub-format", "json3", "--write-comments",
           "--extractor-args", f"youtube:max_comments={max_comments * 2},all,0;comment_sort=top",
           "-o", os.path.join(out_dir, "%(id)s.%(ext)s"), f"https://www.youtube.com/watch?v={vid}"]
    r = subprocess.run(cmd)
    info_path = os.path.join(out_dir, f"{vid}.info.json")
    if not os.path.exists(info_path):
        sys.exit(f"yt-dlp failed (exit {r.returncode}). Try updating it (yt-dlp -U) or use the paste fallback.")
    with open(info_path, encoding="utf-8") as f:
        info = json.load(f)
    transcript, source = pick_subs(out_dir, vid, info)
    write(out_dir, from_info(info, transcript, source, max_comments))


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


if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in ("ytdlp", "paste"):
        sys.exit(__doc__)
    (cmd_ytdlp if sys.argv[1] == "ytdlp" else cmd_paste)(sys.argv[2:])
