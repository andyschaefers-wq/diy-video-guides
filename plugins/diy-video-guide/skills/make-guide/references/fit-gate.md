# Fit check for the reader's own setup

Output: `overlay-<label>.json`, matching `schemas/overlay.schema.json`. The base
guide is never changed for one reader; everything reader-specific goes in the
overlay.

## 1. Intake: ask for the whole setup

Ask in chat, as one message. Use the wording in `overlay.schema.json`
`x-intake.prompt`, then list:

1. The required and recommended fields from `x-intake.templates.<kind>`, with
   the field hints as the question text. If there is no template for this kind,
   write 4 to 8 fields the same way: what identifies the exact thing (brand,
   model, year, size, type) plus the symptom or goal.
2. The guide's `hidden_params` questions, introduced with
   `x-intake.hidden_param_intro`, each with its options and "don't know".
3. The confirm line: "This describes my whole setup, including the parts that
   match the video."

Ask for the full setup, not just what differs from the video. A partial list
steers the search for a better video in the wrong direction. If the user
already described part of it, prefill what they said and ask only for the rest.

Record `prompt_shown`, `required_params`, `provided` ("don't know" counts as
provided), `missing`, `complete`, `reader_confirmed_full_setup`, `hidden_asked`
and `unresolved_hidden` (blocking hidden params answered "don't know").

Reader answers go in `target.params` with `from: "reader"`. Never fill a
reader value from your own guess.

## 2. Differences

Compare `target.params` with `subject.params`. For each differing param add a
`target.differences` entry with `impact` (`none`, `some_steps`, `major`,
`guide_not_applicable`), a one-line `summary`, and `hard_stop: true` when this
difference alone makes the video the wrong one (different valve type, engine,
drivetrain; a step that becomes unsafe).

Research budget for differences: about 1 search per differing param that
matters (not per step), recorded in the guide's `research.fit_searches_used`.
Prefer the manufacturer's docs for the reader's model.

## 3. Per-step fit

For every step, add `step_fit.<id>`:

- `same`: do it as shown.
- `modified`: do it differently; `changes` says what to do instead, as an instruction.
- `skip`: not needed for this setup.
- `extra_step`: a step the reader needs that the video doesn't have
  (`start_s` points at the closest moment in the video).
- `unknown`: a difference might matter but you couldn't confirm it.

Add `because` (the param keys), `confidence` and `sources` where they apply.

## 4. The gate

Score = sum(weight x credit) / sum(weight), with weights critical 3, normal 2,
minor 1, and credit same 1, modified 0.5, unknown 0.5, skip 0, extra_step 0.

Outcome, checked in this order:

1. `need_info` if intake is incomplete, or any blocking hidden param is
   "don't know". The page then shows how to check. Do not redirect on partial
   information.
2. `redirect` if any difference is a hard stop, or the score is below 0.5.
3. `warn` if the score is 0.5 to under 0.8.
4. `go` at 0.8 and up.

Write a one or two sentence `gate.message` in plain words: what carries over
and what doesn't. Set `stage` to `prescreen` (judged from transcript and
params only) or `researched`. The renderer recomputes score and outcome from
the data and warns if yours differ; trust its numbers.

## 5. Redirect: offer up to 2 better videos

Only for `redirect`. Search YouTube for the reader's full setup (brand, model,
the part or valve type, the job), using every intake detail, including the ones
that match the current video. Pre-screen candidates cheaply from title,
description and chapters only; don't fetch their transcripts or comments yet.
Add at most 2 to `gate.candidates` with `est_score`, a one-sentence `reason`,
and `screened_from`.

Then ask the reader which to go with, or whether to proceed with this video
anyway (`proceed_anyway: true`, best effort). Build a full guide only for the
video they pick, starting again from the fetching step.

## 6. Render

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/render.py" guide.json guide-<label>.html overlay-<label>.json
```

The overlay's `guide_video_id` must equal the guide's `video.youtube_id`.
