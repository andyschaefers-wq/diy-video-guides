# DIY video guides

A Claude Code plugin that turns a YouTube DIY or repair video into a written,
step-by-step guide you can work from. Your own Claude does the work, on your
own plan.

What you get is one HTML page with:

- **Steps that follow the video**, each with a ▶ button that jumps to that
  moment in the video.
- **Notes that fill the gaps**: missing specs, checks, safety warnings and
  corrections. Each note says what triggered it (comments, a missing spec, a
  known gotcha) and where it came from, graded by source tier. Research is
  capped per video so it stays focused.
- **"Check before you start"**: the details that often differ from the video
  and that most people don't think to check (like the flapper size), with how
  to check each one and what goes wrong if you don't.
- **Jokes and movie clips kept out of the steps.** Claude only reads the
  transcript, where a movie line or a sarcastic "crank it as tight as it'll go"
  looks like real advice. Obvious ones are left out and listed at the bottom of
  the page. Doubtful ones get a note with a button to that moment, so you can
  watch and judge.
- **Series links** when the video is one part of a multi-video project: the
  other parts, found from the description, end screen, playlist or a channel
  search, and a clear flag for any part that couldn't be found.
- **An optional fit check** against your own setup. It says go, warn, "need
  more info", or "this is the wrong video", and in that last case suggests up
  to two videos that fit better.

## Install

You need [Claude Code](https://claude.com/claude-code) and Python 3.

In Claude Code, run:

```
/plugin marketplace add andyschaefers-wq/diy-video-guides
/plugin install diy-video-guide@diy-video-guides
```

Or from your terminal:

```bash
claude plugin marketplace add andyschaefers-wq/diy-video-guides
claude plugin install diy-video-guide@diy-video-guides
```

To get updates later: `/plugin marketplace update diy-video-guides`.

**Optional but recommended:** install [yt-dlp](https://github.com/yt-dlp/yt-dlp)
(`pip install yt-dlp`, `brew install yt-dlp` or `winget install yt-dlp`).
With it, Claude pulls the transcript, chapters and top comments by itself.
Without it, Claude uses browser tools if you have them, or asks you to paste
the transcript from YouTube's "Show transcript" panel.

### Optional: Whisper, for videos with no transcript

Some videos have no captions at all. For those, the plugin can transcribe the
audio on your own computer with [faster-whisper](https://github.com/SYSTRAN/faster-whisper),
an open-source speech recognizer. It's the last automatic step, after YouTube
captions, the creator's website and the browser transcript panel, and before
asking you to paste something.

```bash
pip install yt-dlp faster-whisper
```

That's all it needs (no ffmpeg). The first run also downloads a speech model
once: about 0.5 GB on a normal CPU, or 1.6 GB for a faster, more accurate one
when you have an NVIDIA GPU with CUDA set up. Apple Silicon Macs use the CPU.

How it behaves:

- **It always asks first.** Claude tells you the video has no transcript,
  estimates how long transcribing will take from the video's length and
  whether you have a GPU, and waits for your OK. A guide from a captioned
  video takes a few minutes; Whisper can add several more (roughly 3 to 9
  minutes for a 20-minute video on a laptop CPU, a minute or two with a GPU).
  After your first run, the estimate uses your computer's measured speed.
- **It uses no Claude tokens.** Transcribing runs locally; Claude just waits.
- **Audio only.** It downloads the audio track, never the video, and deletes
  it afterwards.
- **It's primed with the video's own words.** Terms from the title, chapters
  and description (brand names, part numbers, sizes) are given to Whisper so
  it spells them right more often.
- **The page says so.** A guide built this way is labeled "auto-transcribed
  from audio", and any spec heard only in the audio (not confirmed by the
  description or what the video shows) is marked **verify**, with a note on
  how to check it.

You can run the estimate yourself: `python3 plugins/diy-video-guide/skills/make-guide/scripts/transcribe.py check <folder> --duration <seconds>`.
The models and speed assumptions are in `settings.json` under `whisper`.

## Use

Ask in plain words, or call the skill directly:

```
/diy-video-guide:make-guide https://www.youtube.com/watch?v=SGdDLHbP-l0
```

```
Make me a guide from https://youtu.be/SGdDLHbP-l0. My toilet is a Kohler Wellworth, about 10 years old.
```

If you describe your setup, Claude asks a few intake questions (your whole
setup, not just what differs from the video, plus the "Check before you
start" items) and adds the fit check.

Files land in `./diy-guides/<video id>/`: `guide.json`, `guide.html`, and for
a fit check `overlay-<label>.json` and `guide-<label>.html`.

The embedded video player needs the page served over http. Opened straight
from disk, the ▶ buttons open YouTube at the right time instead. To get the
player:

```bash
cd diy-guides/<video id>
python3 -m http.server
# then open http://localhost:8000/guide.html
```

## Tuning the limits

The limits that control how much Claude reads and writes are in one file,
[`plugins/diy-video-guide/skills/make-guide/settings.json`](plugins/diy-video-guide/skills/make-guide/settings.json).
Change a number there and the next guide uses it; no code changes needed.

| Setting | Default | What it does |
| - | - | - |
| `comments.fetch_max` | 400 | Comments fetched from YouTube (yt-dlp route). |
| `comments.keep_top` | 40 | Comments Claude actually reads after local filtering. Raise it if guides miss things commenters raised; lower it to save tokens. |
| `comments.keywords` | wrong, broke, torque... | Words that push a comment up the list. Add words for your kind of project. |
| `comments.keyword_weight`, `likes_weight`, `creator_reply_bonus` | 1.5, 1.0, 2.0 | How much keywords, likes (counted on a log scale) and a reply from the creator count in the score. |
| `comments.duplicate_overlap` | 0.6 | How alike two comments must be (share of words) to be folded into one with a count. |
| `comments.max_chars` | 400 | Long comments are cut to this length. |
| `notes_per_step` | 3 up to 30 min, then 2 | Notes allowed on each step, by video length. Add rows to make more tiers; `null` means "any length". |
| `pro_tips_per_step` | 1 | Pro tips allowed on each step. |
| `whisper.model_cpu`, `model_gpu` | small.en, large-v3-turbo | Whisper model used without and with an NVIDIA GPU. |
| `whisper.speed_cpu`, `speed_gpu` | 2.5 to 8, 10 to 40 | Range of "minutes of video per minute of work" used for the time estimate until your own speed is measured. |
| `whisper.low_confidence_logprob` | -1.0 | Segments Whisper is less sure of than this are marked `(?)` in the transcript and not used for quotes. |
| `series.search_results` | 20 | Videos read from the creator's channel search when looking for the other parts of a series (yt-dlp route). |
| `series.max_detail_checks` | 6 | Candidate videos whose description is read to confirm "part 2 of 3". |

Every comment fetched is still saved in `comments_all.json` next to the guide,
so nothing is lost by filtering. If you change a default, please say why in the
pull request or issue so we can learn from it.

## Example

[`examples/toilet-flapper/`](plugins/diy-video-guide/skills/make-guide/examples/toilet-flapper/)
is a full guide for a toilet flapper video, with four reader setups, one for
each fit-check outcome. Download any `.html` file there and open it in a
browser.

## Feedback

This is a project for fellow tinkerers, and it gets better with your
corrections.

- Every page has a **"Tell us which step"** link that opens a GitHub issue
  with the video and page filled in.
- Or [open an issue](https://github.com/andyschaefers-wq/diy-video-guides/issues/new/choose)
  to report a wrong step or suggest a change to the method.
- Pull requests to the skill are welcome. The method lives in plain Markdown,
  so you don't need to code to suggest a change.

## How it's built

```
.claude-plugin/marketplace.json     makes this repo installable as a marketplace
plugins/diy-video-guide/
  .claude-plugin/plugin.json
  skills/make-guide/
    SKILL.md                        the workflow Claude follows
    references/fetching.md          getting transcript, chapters, comments (with fallbacks)
    references/method.md            steps, research caps, source tiers, notes, hidden parameters
    references/fit-gate.md          intake, fit score, go/warn/redirect/need_info, candidates
    schemas/schema.json             base guide format (v0.4)
    schemas/overlay.schema.json     one reader's setup and fit check (v0.4)
    scripts/render.py               JSON to HTML, standard library only
    scripts/fetch.py                yt-dlp or pasted transcript to a common format
    scripts/transcribe.py           optional local Whisper transcript when no captions exist
    examples/toilet-flapper/        sample guide, overlays and rendered pages
```

Claude writes the JSON; `render.py` turns it into the page and enforces the
rules itself (at most 3 notes and 1 pro tip per step, an override of the video
needs one manufacturer-grade or two trade-grade sources, comment-only notes
are labeled "Commenters suggest", and the fit score is recomputed from the
data). So the page can't claim more than its sources support, whichever model
wrote the JSON.

You can run the renderer on its own:

```bash
python3 plugins/diy-video-guide/skills/make-guide/scripts/render.py guide.json out.html [overlay.json]
```

## License

MIT
