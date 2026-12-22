# Writing the base guide

Output: `guide.json`, matching `schemas/schema.json` (version `0.4`).

## 1. Steps

- One step per distinct action the viewer has to do. Use the creator's chapters
  as boundaries when they exist; split a chapter that holds two real actions.
  Usually 5 to 12 steps.
- `id`: `s1`, `s2`, ... in order. `start_s`: the moment the action starts in
  the transcript (back up 1 to 2 seconds so the jump lands before the words).
  `end_s` where it ends.
- `title`: an imperative, under 8 words ("Shut off the water").
- `text`: the instruction in plain words, written from what the video says and
  shows. Keep the creator's specifics (sizes, settings, order). Don't add
  research here.
- `transcript_quote`: a short verbatim line that backs the step.
- `importance`: `critical` if the job fails, breaks something or is unsafe when
  this step is wrong for the reader; `minor` for cosmetic or optional steps;
  otherwise `normal`. These weights drive the fit score (3 / 2 / 1).

## 2. Subject, project, tools, parts

- `subject.kind`: a short noun (`toilet`, `vehicle`, `water_heater`, `deck`).
  Reuse the keys in `overlay.schema.json` `x-intake.templates` when the kind
  matches, so overlays line up.
- `subject.params`: what the video works on, as `kind.attribute` keys
  (`toilet.flush_valve_size`, `vehicle.engine`). Set `from` honestly:
  `video_said`, `video_shown`, `description`, or `inferred` (shown with a ?).
  Use `"not stated"` rather than guessing.
- `project`: title (the job, not the video title), a two-sentence summary,
  difficulty, time estimate, tools and parts. An item's `from` is `video` or
  the id of the annotation that added it.

## 3. Comment scan (the trigger)

Comments decide where research goes; they are not sources of truth by
themselves. `fetch.py` has already filtered them: `video.json` holds the top
few (scored by likes, keywords and creator replies), with `similar` counting
the near-duplicates folded into each one. Read those and group them by claim.
Open `comments_all.json` only to check a specific claim. A claim
becomes a research trigger when one of these holds:

- 2 or more independent commenters raise it, or
- one comment has many likes relative to the others (roughly the top 5%), or
- the creator replied agreeing, or
- it describes an expensive or unsafe failure (flooding, electrical, structural,
  a stripped or broken part), even from one person.

Also note comments like "bought the wrong size", "didn't fit my ...", "mine has
a ... instead" for hidden parameters (section 6).

## 4. Bounded research

Other triggers besides comments: a spec the video leaves out (torque, size,
setting), a safety check the video skips, a known gotcha for this job, or the
product's own instructions.

- **Budget:** about 1 search per step for the whole video, never more than 2
  on any one step, and stop early when the triggers run out. Record
  `research.search_budget`, `searches_used` and every query in `queries`.
- Search for the most authoritative source first: the manufacturer's
  instructions or spec sheet, then codes and standards.
- Don't research claims that have no step to attach to. Log them in
  `research.dropped` with reason `no_step`.

**Source tiers** (each source gets one):

| Tier | What | Examples |
| - | - | - |
| 1 | Manufacturer docs, spec sheets, service manuals, codes and standards | Korky install sheet, factory service manual, NEC, IRC |
| 2 | Trade publications, utilities and agencies, established pro forums and retailers' technical pages | Family Handyman, city water department, This Old House |
| 3 | General web, blogs, comment consensus, Reddit | Commenters on this video |

## 5. Annotations

Each annotation attaches to one step and has: `id` (`a1`...), `type`, `claim`
(one or two sentences, written as an instruction or fact), `why_it_matters`,
`confidence`, `trigger` (kind plus comment counts and likes if from comments),
`sources` (tier, label, url, short quote), and optionally `applies_to` to limit
it to setups with certain param values.

Types, in the order the renderer ranks them:

- `safety`: something that can hurt the reader or cause serious damage.
- `correction`: the video is wrong. Needs `overrides_video: true`, which
  needs one tier-1 source or two agreeing tier-2 sources. Without that, use
  `disputed`.
- `spec`: a number or part the video leaves out.
- `check`: a test to confirm before or after the step.
- `clarification`: the video is vague or unsure; say what it means.
- `pro_tip`: makes it easier or better. At most 1 per step.
- `disputed`: credible disagreement without enough evidence to override.

At most the per-step cap in `settings.json` (`notes_per_step`, which depends on video length; the renderer enforces it). If more qualify, keep the highest ranked and log the rest
in `research.dropped` with reason `over_cap`. Drop low-impact trivia
(`low_impact`) rather than filling the cap.

### Whisper transcripts: verify what was only heard

When `video.transcript_source` is `whisper` (the audio was transcribed locally
because the video has no captions), speech recognition may have misheard
numbers and part names. Treat a spec heard only in the audio as unconfirmed:

- Cross-check every size, torque, part number and setting against the
  description, the creator's site and what the video shows. When something
  else confirms it, set the param's `from` to `description` or `video_shown`
  (items too), and the page shows it plainly.
- When nothing confirms it, leave `from` as `video_said` / `video` and the page
  marks it **verify**. For a number in a step's text, add a `check`
  annotation with `trigger.kind: "audio_transcript"` saying what was heard and
  how to confirm it (on the part, the packaging, the manual), with the
  transcript as a tier-3 source (label like "Whisper transcript at 4:12").
  The renderer warns about steps with numbers but no such note.
- Segments marked `(?)` in `transcript.txt` were low confidence. Don't quote
  them as `transcript_quote`, and don't base a step's specifics on them alone.
- These checks count toward the per-step note cap. If the cap is tight, a
  verify check on a critical number outranks a pro tip or clarification.

## 6. Hidden parameters ("Check before you start")

These are the things that vary between setups, change what the reader buys or
does, and that the reader wouldn't think to mention. This list is often the
most valuable part of the page, so look for them deliberately:

- **Sized parts** the video uses (flapper 2" vs 3", filter thread size, bolt
  pattern): each size is a question.
- **Comments with wrong-part or doesn't-fit stories.**
- **Manufacturer variant lists** found during research (model years, trims,
  "fits all except ...").
- **Known gotchas** for this kind of job (left-hand threads, a hidden clip).

For each, fill: `param` (same key style as subject params), `label`, `question`
(plain words, answerable by looking), `options`, `video_value`, `how_to_check`
(how to find out without guessing), `if_wrong`, `cost_of_mistake` (1 annoyance,
2 wrong part or return trip, 3 guide doesn't apply, damage or safety),
`how_common` (1 rare, 2 sometimes, 3 often), `blocking` (true when "don't know"
should stop the reader until they check), `ties_to` (at least one step id or
part name, or it is dropped), `found_by`, and `sources`.

The page shows the top 3 by cost x how common and collapses the rest. Aim for
3 to 6 items; don't pad.

## 7. Research log and review

- `research.comments_scanned`, `dropped` (claim + reason) and, for overlays,
  `fit_searches_used`.
- `review.status: "draft"` and a `notes` line saying how the data was
  gathered and what was missing (for example, "No comments available; transcript pasted by user"
  or "No captions; transcript auto-transcribed from audio with Whisper small.en").
