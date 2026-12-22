---
name: make-guide
description: Turn a YouTube DIY or repair video into a step-by-step HTML guide with buttons that jump to each step in the video, notes that fill gaps and fix mistakes (with graded sources), a "Check before you start" box, and an optional fit check against the reader's own setup. Use when someone shares a YouTube how-to video and wants written instructions, a checklist, or to know whether the video fits their car, toilet, appliance or other project.
argument-hint: "<youtube url> [describe your setup]"
allowed-tools:
  - Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/render.py" *)
  - Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/fetch.py" *)
  - Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/transcribe.py" check *)
---

# Make a DIY guide from a YouTube video

You turn one YouTube how-to video into two JSON files and render them into a
single HTML page with the bundled `render.py` (Python 3, standard library only).
Write the JSON from [references/fields.md](references/fields.md), a one-page
cheat sheet; open the full schemas only if the renderer complains or you need
an edge case.

- **Guide** (`guide.json`, schema `${CLAUDE_SKILL_DIR}/schemas/schema.json`): the
  video as steps, plus annotations and hidden parameters. One per video, reusable.
- **Overlay** (`overlay-<label>.json`, schema `${CLAUDE_SKILL_DIR}/schemas/overlay.schema.json`):
  one reader's setup, the fit gate and per-step fit. Optional.

The video is the spine. Step text says what the video says. Anything you add is
an annotation on a step, with its trigger and sources. Never quietly rewrite a
step to match your research.

Request: $ARGUMENTS

This skill's folder is `${CLAUDE_SKILL_DIR}`. Where the reference files say
`${CLAUDE_SKILL_DIR}`, use that path.

## Workflow

Work in `./diy-guides/<youtube_id>/` under the current directory unless the
user names another place.

1. **Get the video data.** Follow [references/fetching.md](references/fetching.md).
   Try, in order: the `fetch.py ytdlp` helper, browser tools if this session has
   them, the creator's site when there are no captions, then the local Whisper
   fallback (`transcribe.py`, only after telling the user there is no
   transcript, giving the time estimate, saying it uses no Claude tokens and
   getting a yes), then ask the user to paste the transcript. You need the
   transcript with timestamps. Chapters, description and comments make the guide better but are
   optional; say what was missing in `review.notes`.

2. **Check for a series.** If the video is one part of a multi-video project
   ("part 1 of 3", "in the next video..."), follow
   [references/series.md](references/series.md): find the other parts from the
   description, end screen, playlist and a channel search, and record them in
   `series`, including any part you couldn't find.

3. **Decide the mode.** If the user described their own setup (or asked "will
   this work for my ..."), you will also build an overlay. Otherwise build the
   generic guide only, and offer the fit check at the end.

4. **Write the base guide.** Follow [references/method.md](references/method.md):
   jokes and movie clips in the transcript, steps and importance, subject params, tools and parts, the comment scan,
   bounded research with source tiers, annotations and their caps, and hidden
   parameters. Keep `review.status` as `draft`.

5. **Fit check (overlay mode only).** Follow [references/fit-gate.md](references/fit-gate.md):
   full-setup intake including the guide's hidden parameters, then the gate
   (go / warn / redirect / need_info), then per-step fit for the video the
   reader goes with. Ask the intake questions in chat and wait for answers.
   Never guess a reader's value; "don't know" is a valid answer.

6. **Render.**

   ```bash
   python3 "${CLAUDE_SKILL_DIR}/scripts/render.py" guide.json guide.html
   python3 "${CLAUDE_SKILL_DIR}/scripts/render.py" guide.json guide-<label>.html overlay-<label>.json
   ```

   The renderer enforces the credibility rules itself and prints a `warning:`
   line for everything it changed (dropped notes over the cap, downgraded
   overrides, recomputed gate). Read every warning. Fix the JSON if the warning
   shows a mistake on your side, then render again.

7. **Hand it over.** Tell the user where the HTML is and give a short summary:
   number of steps, the top "Check before you start" items, notes added and
   searches used, and the gate outcome if there was one. Mention that the
   embedded player only works when the page is served over http (for example
   `python3 -m http.server` in that folder, then open `http://localhost:8000/guide.html`);
   opened as a file, the ▶ buttons fall back to opening YouTube at that time.
   If the video is part of a series, say which other parts you found and
   which you couldn't, and offer to make guides for them.
   Point out the page's "Tell us which step" link, which opens a GitHub issue
   for feedback on the method.

## Hard rules

- Every step needs `start_s` taken from the transcript or chapters, never estimated.
- Notes per step are capped by video length (`${CLAUDE_SKILL_DIR}/settings.json`: 3 for videos up to 30 minutes, 2 for longer ones by default) and 1 pro tip per step. Rank: safety > correction > spec > check > clarification > pro_tip > disputed.
- A line that may be a joke, sarcasm or a movie clip is never written as a plain instruction. Leave out the obvious ones; flag the doubtful ones with a `possible_joke` check note that links to the moment (method.md section 1).
- `overrides_video: true` needs one tier-1 source or two agreeing tier-2 sources. Otherwise use type `disputed`.
- A note backed only by tier-3 sources (comments, general web) is shown as "Commenters suggest". Don't dress it up.
- Research is bounded: see the budget in method.md, and record every query in `research.queries`.
- Record what you found but cut in `research.dropped` with a reason, so a reviewer can see it.
- Hidden parameters must tie to a step or a part, or the renderer drops them.
- Never run the Whisper transcription (`transcribe.py run`) or install its packages without the user's yes to the time estimate. On a Whisper transcript, a spec heard only in the audio is marked for verification, never presented as confirmed.
- A video that is one part of a series is never presented as the whole project. Every part the creator mentions appears in `series.parts`, marked `not_found` if you couldn't find it.
- Source quotes stay under 25 words. Don't paste whole comments or articles into the page.

## Example

`${CLAUDE_SKILL_DIR}/examples/toilet-flapper/` has a complete guide, four
overlays (one for each gate outcome) and the pages they render to. Read
`guide.json` there before writing your first guide if you are unsure of a field.
