#!/usr/bin/env python3
"""Last-resort transcript: transcribe a video's audio locally with Whisper.

Only for videos with no transcript anywhere (no YouTube captions, nothing on
the creator's site, no "Show transcript" panel). Runs entirely on the user's
computer and uses no Claude tokens. Optional extra: needs yt-dlp and
faster-whisper (pip install yt-dlp faster-whisper). faster-whisper decodes
audio itself, so ffmpeg is not required.

  python3 transcribe.py check <out_dir> [--duration SECONDS]
      Says whether the tools are installed, whether a GPU will be used, which
      model, and how long it should take for this video. Reads the duration
      from <out_dir>/video.json unless --duration is given. Prints a JSON
      line last, for Claude to read. Changes nothing, downloads nothing.

  python3 transcribe.py run <url-or-id> <out_dir> [--model NAME] [--device cpu|cuda]
      Downloads the audio only (never the video), transcribes it with segment
      timestamps, primes Whisper with terms from the title, chapters and
      description, writes video.json and transcript.txt in the same format as
      fetch.py with transcript_source "whisper", and deletes the audio file.
      Segments Whisper wasn't sure of are marked "(?)" in transcript.txt.

Only run `run` after the user said yes to the estimate from `check`.
Settings (models, speed factors) are in ../settings.json under "whisper".
"""
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fetch  # noqa: E402  (same folder)

DEFAULTS = {
    "model_cpu": "small.en", "compute_cpu": "int8",
    "model_gpu": "large-v3-turbo", "compute_gpu": "float16",
    "speed_cpu": [2.5, 8], "speed_gpu": [10, 40],
    "model_download_mb": {"small.en": 480, "medium.en": 1500, "large-v3-turbo": 1600},
    "low_confidence_logprob": -1.0,
    "prompt_max_chars": 600,
}
SPEED_LOG = os.path.join(os.path.expanduser("~"), ".cache", "diy-video-guide", "whisper-speed.json")


def settings():
    try:
        with open(fetch.SETTINGS_PATH, encoding="utf-8") as f:
            cfg = json.load(f).get("whisper", {})
    except FileNotFoundError:
        cfg = {}
    return {**DEFAULTS, **cfg}


def opt(args, name, default=None):
    return args[args.index(name) + 1] if name in args and args.index(name) + 1 < len(args) else default


# ---------- environment ----------

def gpu_state():
    """('cuda', note) if faster-whisper can use an NVIDIA GPU, else ('cpu', note)."""
    try:
        import ctranslate2
        if ctranslate2.get_cuda_device_count() > 0:
            return "cuda", "NVIDIA GPU found"
    except Exception:
        pass
    if shutil.which("nvidia-smi"):
        return "cpu", ("NVIDIA GPU found but its CUDA 12 / cuDNN libraries aren't set up for "
                       "faster-whisper, so the CPU will be used")
    if sys.platform == "darwin":
        return "cpu", "no NVIDIA GPU (Whisper here can't use Apple GPUs, so the CPU will be used)"
    return "cpu", "no NVIDIA GPU, so the CPU will be used"


def model_cached(model):
    try:
        from faster_whisper.utils import download_model
        download_model(model, local_files_only=True)
        return True
    except Exception:
        return False


def measured_speed(device, model):
    try:
        with open(SPEED_LOG, encoding="utf-8") as f:
            return json.load(f).get(f"{device}:{model}")
    except (FileNotFoundError, ValueError):
        return None


def save_speed(device, model, factor):
    os.makedirs(os.path.dirname(SPEED_LOG), exist_ok=True)
    data = {}
    try:
        with open(SPEED_LOG, encoding="utf-8") as f:
            data = json.load(f)
    except (FileNotFoundError, ValueError):
        pass
    data[f"{device}:{model}"] = round(factor, 2)
    with open(SPEED_LOG, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)


def fmt_min(m):
    return "under a minute" if m < 1 else f"{round(m)} min"


def cmd_check(args):
    if not args:
        sys.exit(__doc__)
    out_dir, cfg = args[0], settings()
    duration = opt(args, "--duration")
    if duration is None:
        try:
            with open(os.path.join(out_dir, "video.json"), encoding="utf-8") as f:
                duration = json.load(f).get("duration_s") or None
        except FileNotFoundError:
            pass
    duration = int(duration) if duration else None

    missing = []
    if not shutil.which("yt-dlp"):
        missing.append("yt-dlp")
    try:
        import faster_whisper  # noqa: F401
    except ImportError:
        missing.append("faster-whisper")

    if "faster-whisper" not in missing:
        device, gpu_note = gpu_state()
    elif shutil.which("nvidia-smi"):
        device, gpu_note = "cuda", "NVIDIA GPU found (whether Whisper can use it is confirmed after install)"
    else:
        device, gpu_note = gpu_state()
    dev = device
    model = cfg["model_gpu"] if dev == "cuda" else cfg["model_cpu"]
    cached = model_cached(model) if "faster-whisper" not in missing else False
    download_mb = 0 if cached else cfg["model_download_mb"].get(model, 1000)

    measured = measured_speed(dev, model)
    lo_f, hi_f = ((measured * 0.7, measured * 1.3) if measured else cfg[f"speed_{'gpu' if dev == 'cuda' else 'cpu'}"])
    est = None
    if duration:
        # Audio download is quick (~1 MB per minute of video); add a minute for it and model loading.
        est = {"low_min": round(duration / 60 / hi_f + 1, 1), "high_min": round(duration / 60 / lo_f + 1, 1)}

    lines = []
    lines.append(f"Tools: {'ready' if not missing else 'missing ' + ', '.join(missing)}"
                 + ("" if not missing else f"  (install: pip install {' '.join(missing)})"))
    lines.append(f"Device: {gpu_note}. Model: {model}.")
    if est:
        basis = "based on your last run" if measured else "a rough range; it depends on your computer"
        lines.append(f"Estimate for this {fetch.mmss(duration)} video: about {fmt_min(est['low_min'])} "
                     f"to {fmt_min(est['high_min'])} ({basis}).")
    else:
        lines.append("Duration unknown: pass --duration SECONDS for a time estimate.")
    if download_mb:
        lines.append(f"First run only: the {model} model (about {download_mb} MB) downloads once, before transcribing.")
    lines.append("Runs on this computer only and uses no Claude tokens. The audio file is deleted afterwards.")
    print("\n".join(lines))
    print(json.dumps({"ready": not missing, "missing": missing, "device": device, "gpu_note": gpu_note,
                      "model": model, "model_cached": cached, "model_download_mb": download_mb,
                      "duration_s": duration, "estimate_min": est, "estimate_from_last_run": bool(measured),
                      "uses_claude_tokens": False}))


# ---------- prompt priming ----------

STOP = set("""a an and are as at be but by for from has have how i in is it its my of on or our out so
that the their this to up was we what when with you your video videos channel subscribe like
comment share follow instagram facebook tiktok patreon amazon affiliate link links shop store""".split())
TERM = re.compile(r"[A-Za-z0-9][A-Za-z0-9\-./\"']*[A-Za-z0-9\"]|[A-Za-z0-9]")


def build_prompt(bundle, max_chars):
    """Title, chapter titles, then distinctive terms from the description.

    Whisper's prompt is short (~224 tokens), so we keep names, sizes, part
    numbers and capitalised words, and drop URLs, hashtags and promo lines.
    """
    parts = [bundle.get("title", "")]
    chapters = [c.get("title", "") for c in bundle.get("chapters", []) if c.get("title")]
    if chapters:
        parts.append(", ".join(chapters))
    terms, seen = [], set()
    for line in (bundle.get("description") or "").splitlines():
        low = line.lower()
        if "http" in low or "www." in low or any(w in low for w in ("subscribe", "sponsor", "affiliate", "discount", "promo code")):
            continue
        for tok in TERM.findall(re.sub(r"#\w+", " ", line)):
            key = tok.lower()
            if key in STOP or key in seen or re.fullmatch(r"\d{1,2}:\d{2}", tok):
                continue
            if any(ch.isdigit() for ch in tok) or tok[0].isupper():
                seen.add(key)
                terms.append(tok)
    if terms:
        parts.append(", ".join(terms))
    prompt = ". ".join(p.strip(" .") for p in parts if p.strip()) + "."
    return prompt[:max_chars].rsplit(" ", 1)[0] if len(prompt) > max_chars else prompt


# ---------- run ----------

def download_audio(vid, out_dir):
    exe = shutil.which("yt-dlp")
    if not exe:
        sys.exit("yt-dlp is not installed (pip install yt-dlp).")
    # Smallest audio-only format is plenty for speech; no ffmpeg needed because nothing is converted.
    cmd = [exe, "-f", "worstaudio[acodec!=none][vcodec=none]/bestaudio", "--no-playlist",
           "--write-info-json", "-o", os.path.join(out_dir, "%(id)s.audio.%(ext)s"),
           f"https://www.youtube.com/watch?v={vid}"]
    r = subprocess.run(cmd)
    audio = [p for p in glob.glob(os.path.join(out_dir, f"{vid}.audio.*")) if not p.endswith(".json")]
    if r.returncode or not audio:
        sys.exit(f"yt-dlp couldn't download the audio (exit {r.returncode}). Try yt-dlp -U, then retry.")
    info = None
    for p in glob.glob(os.path.join(out_dir, f"{vid}.audio.info.json")):
        with open(p, encoding="utf-8") as f:
            info = json.load(f)
        os.remove(p)
    return audio[0], info


def cmd_run(args):
    if len(args) < 2:
        sys.exit(__doc__)
    vid, out_dir, cfg = fetch.video_id(args[0]), args[1], settings()
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        sys.exit("faster-whisper is not installed (pip install faster-whisper).")
    os.makedirs(out_dir, exist_ok=True)

    vpath = os.path.join(out_dir, "video.json")
    bundle = None
    if os.path.exists(vpath):
        with open(vpath, encoding="utf-8") as f:
            bundle = json.load(f)

    print("downloading audio only...", flush=True)
    audio, info = download_audio(vid, out_dir)
    if bundle is None:
        if info:
            _, bundle = fetch.from_info(info, [], "whisper")
            bundle["comments_scanned"] = 0
        else:
            bundle = {"youtube_id": vid, "title": "", "channel": "", "duration_s": 0, "views": None,
                      "upload_date": None, "description": "", "chapters": [], "comments_total": None,
                      "comments": []}

    want = opt(args, "--device")
    device = want or gpu_state()[0]
    model_name = opt(args, "--model") or (cfg["model_gpu"] if device == "cuda" else cfg["model_cpu"])
    compute = cfg["compute_gpu"] if device == "cuda" else cfg["compute_cpu"]
    prompt = build_prompt(bundle, cfg["prompt_max_chars"])
    print(f"loading {model_name} on {device} (first run downloads the model)...", flush=True)
    try:
        model = WhisperModel(model_name, device=device, compute_type=compute)
    except Exception as e:
        if device != "cuda":
            raise
        print(f"GPU failed ({e}); falling back to CPU.", flush=True)
        device, model_name, compute = "cpu", cfg["model_cpu"], cfg["compute_cpu"]
        model = WhisperModel(model_name, device=device, compute_type=compute)

    english_only = model_name.endswith(".en")
    t0 = time.time()
    segments, tinfo = model.transcribe(audio, language="en" if english_only else None,
                                       initial_prompt=prompt or None, vad_filter=True, beam_size=5)
    total = tinfo.duration or bundle.get("duration_s") or 0
    segs, low, last_report = [], 0, 0.0
    try:
        for s in segments:
            text = s.text.strip()
            if not text:
                continue
            seg = {"t": round(s.start), "end": round(s.end), "text": text}
            if s.avg_logprob < cfg["low_confidence_logprob"]:
                seg["low_conf"] = True
                low += 1
            segs.append(seg)
            if time.time() - last_report > 20:
                last_report = time.time()
                pct = f" ({100 * s.end / total:.0f}%)" if total else ""
                print(f"transcribed {fetch.mmss(s.end)} of {fetch.mmss(total)}{pct}, "
                      f"{fetch.mmss(time.time() - t0)} elapsed", flush=True)
    finally:
        os.remove(audio)
    elapsed = time.time() - t0
    if total and elapsed > 30:  # too-short runs give a noisy speed
        save_speed(device, model_name, total / elapsed)

    if not bundle.get("duration_s") and total:
        bundle["duration_s"] = int(total)
    bundle["transcript"] = segs
    bundle["transcript_source"] = "whisper"
    bundle["whisper"] = {"model": model_name, "device": device, "seconds": round(elapsed),
                         "language": tinfo.language, "prompt": prompt, "low_confidence_segments": low}
    bundle.setdefault("comments", [])
    bundle.setdefault("chapters", [])
    fetch.write(out_dir, bundle)
    print(f"whisper: {len(segs)} segments in {fetch.mmss(elapsed)} on {device} with {model_name}; "
          f"{low} marked (?) as low confidence. Audio deleted.")


COMMANDS = {"check": cmd_check, "run": cmd_run}

if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        sys.exit(__doc__)
    COMMANDS[sys.argv[1]](sys.argv[2:])
